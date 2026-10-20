"""TASK-AI-BID-005 E2E Acceptance (16 steps) —— TASK-E（四）恢复真实强度。

Full workflow: create context package → create task → self-approval denied →
Gate A approve → context change invalidation → re-approve+dispatch → fake MCP
result → validation → Gate B self-review denied → Gate B review → result change
invalidation → re-review → import as Draft → draft flags → cross-tenant denials
→ audit records.

【真实强度恢复（TASK-E 缺口四）】
- 绝不 mock ``has_permission`` / ``principal_id`` / ``_enforce_permission``；
  权限判定走真实身份桥（bind_and_grant 显式绑定）+ 真实 RBAC；
- Gate A context hash 失效：真实篡改 content_hash → dispatch 409 + 审批失效回退；
- Gate B result hash 失效：真实篡改 normalized_content → import 409 + 审核失效重置；
- import 验证持久化 ExternalAgentDraft（draft_id 可检索 + flags），而非仅 HTTP 200；
- audit 验证 audit_logs 表真实事件内容，而非占位断言。

Fake MCP Connector 允许（网络层），但 RBAC 绝不 mock。
"""
import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from models import AuditLog, KnowledgeDocument, Solution, SolutionContent
from models_agent_collaboration import (
    BidContextPackage,
    ExternalAgentDraft,
    ExternalAgentResult,
    ExternalAgentTask,
)

from tests.test_external_agent_identity_bridge import (
    AGENT_PERMS,
    _auth,
    bind_and_grant,
    client,  # noqa: F401  （pytest fixture：内存库 + seed + get_db 覆盖）
    db,      # noqa: F401  （pytest fixture）
)


# ----------------------------------------------------------------------
# 真实身份链 fixture（不 mock RBAC）
# admin = 创建者/派发者（全权限）；manager = Gate A/B 审批人（全权限）。
# 两者显式绑定 TenantUser + 授予全部 bid.agent.* 权限，职责分离靠不同主体。
# ----------------------------------------------------------------------

@pytest.fixture
def principals(db):
    """真实身份桥：admin(creator) + manager(approver)，均授予全部 agent 权限。"""
    admin, admin_tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
    manager, manager_tu, _ = bind_and_grant(db, "manager", AGENT_PERMS)
    return {
        "admin": admin, "manager": manager,
        "admin_tu": admin_tu, "manager_tu": manager_tu,
        "tenant_id": tenant_id,
    }


@pytest.fixture
def admin_headers(client, principals):
    return _auth(client, "admin")


@pytest.fixture
def approver_headers(client, principals):
    return _auth(client, "manager")


def _create_context_package(c, headers, bid_id=1001, capability="bid_analysis"):
    r = c.post(
        "/api/bid-agents/context-packages",
        headers=headers,
        json={
            "bid_id": bid_id,
            "capability": capability,
            "provider": "fake_provider",
            "task_instruction": "Analyze this bid document",
            "requested_sections": ["technical", "pricing"],
            "metadata": {"test": True},
            "request_id": f"ctx-{uuid.uuid4().hex[:12]}",
        },
    )
    assert r.status_code == 200, r.text
    result = r.json()
    return {"id": result["context_package_id"], "task_id": result["task_id"], **result}


def _create_agent_task(c, headers, context_package_id, task_input=None):
    if task_input is None:
        task_input = {"instruction": "Execute analysis", "sections": ["technical"]}
    r = c.post(
        "/api/bid-agents/tasks",
        headers=headers,
        json={
            "context_package_id": context_package_id,
            "task_input": task_input,
            "request_id": f"task-{uuid.uuid4().hex[:12]}",
        },
    )
    assert r.status_code == 200, r.text
    result = r.json()
    return {"id": result.get("task_id", result.get("id")), **result}


def _mk_result(db, task, tenant_id, normalized_content, validation_status="PASSED",
               citations=None):
    r = ExternalAgentResult(
        task_id=task.task_id, tenant_id=tenant_id, provider="fake_provider",
        raw_response_ref="RAW", normalized_content=normalized_content,
        proposed_sections={"technical": "正文"},
        citations=citations if citations is not None else [{"source": "kb-1", "quote": "q"}],
        validation_findings=json.dumps([{"level": "info", "message": "Validated"}]),
        validation_status=validation_status,
    )
    db.add(r)
    db.commit()
    return r


def _to_review_state(db, task_obj):
    """把任务推进到 WAITING_RESULT_REVIEW 并 commit。"""
    task_obj.status = "WAITING_RESULT_REVIEW"
    db.commit()


class TestExternalAgentE2EAcceptance:
    """16-step end-to-end acceptance for TASK-AI-BID-005（真实身份链 + 真实 RBAC）。"""

    def test_step_1_create_context_package(self, client, db, principals, admin_headers):
        """Step 1: 创建 Context Package（真实 RBAC create 权限）。"""
        result = _create_context_package(client, admin_headers)
        assert result["id"] > 0
        pkg = db.query(BidContextPackage).filter_by(context_package_id=result["id"]).first()
        assert pkg is not None
        assert pkg.bid_id == 1001
        assert pkg.content_hash
        assert len(pkg.content_hash) == 64

    def test_step_2_create_agent_task(self, client, db, principals, admin_headers):
        """Step 2: 创建 Agent Task（Gate A 前置状态）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        assert task["id"] > 0
        assert task["status"] == "WAITING_HUMAN_APPROVAL"
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        assert task_obj is not None
        assert task_obj.human_gate_a_approved is False
        assert task_obj.status == "WAITING_HUMAN_APPROVAL"
        assert task_obj.requested_by == principals["admin"].id

    def test_step_3_self_approval_denied(self, client, db, principals, admin_headers):
        """Step 3: 创建者不能自批准（职责分离，真实 RBAC 下仍 403）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        r = client.post(
            f"/api/bid-agents/tasks/{task['id']}/approve",
            headers=admin_headers,
            json={"notes": "Attempting self-approval"},
        )
        assert r.status_code == 403
        assert "Self-approval forbidden" in r.json()["detail"]

    def test_step_4_gate_a_approve_by_other(self, client, db, principals, admin_headers, approver_headers):
        """Step 4: 其他主体（manager）批准通过 Gate A。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        r = client.post(
            f"/api/bid-agents/tasks/{task['id']}/approve",
            headers=approver_headers,
            json={"notes": "Approved for dispatch"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "APPROVED_FOR_DISPATCH"
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        assert task_obj.human_gate_a_approved is True
        pkg_obj = db.query(BidContextPackage).filter_by(context_package_id=pkg["id"]).first()
        assert task_obj.approved_context_hash == pkg_obj.content_hash

    def test_step_5_context_change_invalidates_approval(self, client, db, principals, admin_headers, approver_headers):
        """Step 5: 上下文变更使批准失效 —— 真实篡改 content_hash，dispatch 必须 409
        且审批状态真实回退（Gate A hash 失效的真实验证，不再只是占位）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        ar = client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                         headers=approver_headers, json={"notes": "Approved"})
        assert ar.status_code == 200
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        # 以被操作 task 真实关联的 context package 为权威（_create_context_package
        # 会附带建一个 task，故 task['id'] 关联的 cp 是新建的那个）。
        pkg_obj = db.query(BidContextPackage).filter_by(
            context_package_id=task_obj.context_package_id).first()
        assert task_obj.approved_context_hash == pkg_obj.content_hash

        # 真实篡改该 task 关联的 Context Package 内容 hash（审批后内容变化）
        pkg_obj.content_hash = hashlib.sha256(b"TAMPERED-CONTEXT").hexdigest()
        db.commit()

        # dispatch 必须检测到审批失效 → 409
        r = client.post(f"/api/bid-agents/tasks/{task['id']}/dispatch",
                        headers=admin_headers, json={"request_id": "d-x"})
        assert r.status_code == 409, r.text

        # 审批状态真实回退：回到 WAITING_HUMAN_APPROVAL，Gate A 标记全部清除
        db.refresh(task_obj)
        assert task_obj.status == "WAITING_HUMAN_APPROVAL"
        assert task_obj.human_gate_a_approved is False
        assert task_obj.human_gate_a_approved_at is None
        assert task_obj.human_gate_a_approved_by is None
        assert task_obj.approved_context_hash is None

    def test_step_6_reapprove_and_dispatch(self, client, db, principals, admin_headers, approver_headers):
        """Step 6: 重新批准并 dispatch（QUEUED + started_at）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                    headers=approver_headers, json={"notes": "OK"})
        r = client.post(
            f"/api/bid-agents/tasks/{task['id']}/dispatch",
            headers=admin_headers,
            json={"request_id": f"disp-{uuid.uuid4().hex[:12]}"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "QUEUED"
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        assert task_obj.started_at is not None

    def test_step_7_fake_mcp_result_received(self, client, db, principals, admin_headers, approver_headers):
        """Step 7: 接收 fake MCP 结果（Fake Connector 允许，仅网络层）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                    headers=approver_headers, json={"notes": "OK"})
        client.post(f"/api/bid-agents/tasks/{task['id']}/dispatch",
                    headers=admin_headers, json={"request_id": "d1"})
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        fake_result = _mk_result(db, task_obj, task_obj.tenant_id,
                                 "Normalized fake result", validation_status="PENDING")
        assert fake_result.result_id > 0
        assert fake_result.validation_status == "PENDING"
        assert fake_result.accepted is None

    def test_step_8_result_validation(self, client, db, principals, admin_headers):
        """Step 8: 结果验证 findings 可检索。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        _to_review_state(db, task_obj)
        result = ExternalAgentResult(
            task_id=task["id"], tenant_id=task_obj.tenant_id, provider="fake_provider",
            raw_response_ref="Test content", normalized_content="Normalized",
            validation_findings=json.dumps([
                {"level": "warning", "message": "Section X incomplete"},
                {"level": "info", "message": "Citation format OK"},
            ]),
            validation_status="PENDING",
        )
        db.add(result)
        db.commit()
        r = client.get(f"/api/bid-agents/tasks/{result.task_id}/result", headers=admin_headers)
        assert r.status_code == 200
        findings = json.loads(r.json()["validation_findings"])
        assert len(findings) == 2

    def test_step_9_gate_b_self_review_denied(self, client, db, principals, admin_headers):
        """Step 9: Gate B 自审被拒绝（职责分离，真实 RBAC 下仍 403）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        _to_review_state(db, task_obj)
        result = _mk_result(db, task_obj, task_obj.tenant_id, "Y")
        r = client.post(
            f"/api/bid-agents/tasks/{result.task_id}/result/review",
            headers=admin_headers,
            json={"approved": True, "notes": "Self-review attempt"},
        )
        assert r.status_code == 403
        assert "Self-review forbidden" in r.json()["detail"]

    def test_step_10_gate_b_review_by_other(self, client, db, principals, admin_headers, approver_headers):
        """Step 10: 其他主体完成 Gate B 评审 → ACCEPTED + reviewed_result_hash 记录。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                    headers=approver_headers, json={"notes": "OK"})
        client.post(f"/api/bid-agents/tasks/{task['id']}/dispatch",
                    headers=admin_headers, json={"request_id": "d1"})
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        _to_review_state(db, task_obj)
        result = _mk_result(db, task_obj, task_obj.tenant_id, "Y")
        r = client.post(
            f"/api/bid-agents/tasks/{result.task_id}/result/review",
            headers=approver_headers,
            json={"approved": True, "notes": "Content verified"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "ACCEPTED"
        result_obj = db.query(ExternalAgentResult).filter_by(result_id=result.result_id).first()
        assert result_obj.reviewed_by is not None
        assert result_obj.accepted is True
        # Gate B 真实记录评审时结果 hash
        assert result_obj.reviewed_result_hash == hashlib.sha256("Y".encode()).hexdigest()

    def test_step_11_result_change_invalidates_review(self, client, db, principals, admin_headers, approver_headers):
        """Step 11: 结果变更使评审失效 —— 真实篡改 normalized_content，import 必须 409
        且 Gate B 状态真实重置（不再只是 status in (400,409) 的弱断言）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                    headers=approver_headers, json={"notes": "OK"})
        client.post(f"/api/bid-agents/tasks/{task['id']}/dispatch",
                    headers=admin_headers, json={"request_id": "d1"})
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        _to_review_state(db, task_obj)
        result = _mk_result(db, task_obj, task_obj.tenant_id, "Y")
        client.post(f"/api/bid-agents/tasks/{result.task_id}/result/review",
                    headers=approver_headers, json={"approved": True, "notes": "OK"})
        result_obj = db.query(ExternalAgentResult).filter_by(result_id=result.result_id).first()
        original_hash = result_obj.reviewed_result_hash
        assert original_hash == hashlib.sha256("Y".encode()).hexdigest()

        # 真实篡改结果内容
        result_obj.normalized_content = "TAMPERED"
        db.commit()
        assert hashlib.sha256("TAMPERED".encode()).hexdigest() != original_hash

        # import 必须检测到 Gate B 失效 → 409
        r = client.post(
            f"/api/bid-agents/tasks/{result.task_id}/result/import-draft",
            headers=admin_headers,
            json={"chapter_id": 2001},
        )
        assert r.status_code == 409, r.text

        # Gate B 状态真实重置 + 任务回退 + 不创建 Draft
        db.refresh(result_obj)
        assert result_obj.accepted is False
        assert result_obj.reviewed_by is None
        assert result_obj.reviewed_at is None
        assert result_obj.reviewed_result_hash is None
        db.refresh(task_obj)
        assert task_obj.status == "WAITING_RESULT_REVIEW"
        assert db.query(ExternalAgentDraft).filter_by(task_id=task["id"]).count() == 0

    def test_step_12_re_review_after_change(self, client, db, principals, admin_headers, approver_headers):
        """Step 12: 变更失效后重新评审（走真实失效路径，而非手工清状态）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                    headers=approver_headers, json={"notes": "OK"})
        client.post(f"/api/bid-agents/tasks/{task['id']}/dispatch",
                    headers=admin_headers, json={"request_id": "d1"})
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        _to_review_state(db, task_obj)
        result = _mk_result(db, task_obj, task_obj.tenant_id, "V1")
        client.post(f"/api/bid-agents/tasks/{result.task_id}/result/review",
                    headers=approver_headers, json={"approved": True, "notes": "V1 OK"})

        # 真实篡改 → import 触发真实失效（重置 + 回退）
        result_obj = db.query(ExternalAgentResult).filter_by(result_id=result.result_id).first()
        result_obj.normalized_content = "V2"
        db.commit()
        ir = client.post(f"/api/bid-agents/tasks/{result.task_id}/result/import-draft",
                         headers=admin_headers, json={})
        assert ir.status_code == 409  # 真实失效路径已重置 reviewed_result_hash

        # 现在任务已回 WAITING_RESULT_REVIEW 且 hash 已清，可对新内容重新评审
        db.refresh(task_obj)
        assert task_obj.status == "WAITING_RESULT_REVIEW"
        r = client.post(
            f"/api/bid-agents/tasks/{result.task_id}/result/review",
            headers=approver_headers,
            json={"approved": True, "notes": "V2 verified"},
        )
        assert r.status_code == 200, r.text
        db.refresh(result_obj)
        assert result_obj.reviewed_result_hash == hashlib.sha256("V2".encode()).hexdigest()

    def test_step_13_import_as_draft(self, client, db, principals, admin_headers, approver_headers):
        """Step 13: 导入为草稿 —— 验证持久化 ExternalAgentDraft（draft_id 可检索 +
        全链关联 + citation_trace），而非仅 HTTP 200。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                    headers=approver_headers, json={"notes": "OK"})
        client.post(f"/api/bid-agents/tasks/{task['id']}/dispatch",
                    headers=admin_headers, json={"request_id": "d1"})
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        _to_review_state(db, task_obj)
        result = _mk_result(db, task_obj, task_obj.tenant_id, "Final content")
        client.post(f"/api/bid-agents/tasks/{result.task_id}/result/review",
                    headers=approver_headers, json={"approved": True, "notes": "OK"})
        r = client.post(
            f"/api/bid-agents/tasks/{result.task_id}/result/import-draft",
            headers=admin_headers,
            json={"chapter_id": 3001},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "imported_as_draft"
        assert body["success"] is True
        assert body["draft_id"] > 0

        # 真实持久化：draft_id 可检索，且全链关联正确（以 task_obj 真实关联为权威）
        draft = db.query(ExternalAgentDraft).filter_by(draft_id=body["draft_id"]).first()
        assert draft is not None
        assert draft.task_id == task["id"]
        assert draft.result_id == result.result_id
        assert draft.bid_id == 1001
        assert draft.context_package_id == task_obj.context_package_id
        assert draft.chapter_id == 3001
        assert draft.status == "DRAFT"
        assert draft.imported_by == principals["admin"].id
        # citation_trace 真实内容
        trace = json.loads(draft.citation_trace)
        assert trace["task_id"] == task["id"]
        assert trace["result_id"] == result.result_id
        assert trace["bid_id"] == 1001
        assert trace["context_package_id"] == task_obj.context_package_id

    def test_step_14_draft_flags_ai_generated(self, client, db, principals, admin_headers, approver_headers):
        """Step 14: 草稿真实携带 AI_GENERATED/EXTERNAL_AGENT_GENERATED/
        HUMAN_REVIEW_REQUIRED（查询持久化 Draft 断言，不再是占位注释）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                    headers=approver_headers, json={"notes": "OK"})
        client.post(f"/api/bid-agents/tasks/{task['id']}/dispatch",
                    headers=admin_headers, json={"request_id": "d1"})
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        _to_review_state(db, task_obj)
        result = _mk_result(db, task_obj, task_obj.tenant_id, "Draft content")
        client.post(f"/api/bid-agents/tasks/{result.task_id}/result/review",
                    headers=approver_headers, json={"approved": True, "notes": "OK"})
        import_resp = client.post(
            f"/api/bid-agents/tasks/{result.task_id}/result/import-draft",
            headers=admin_headers,
            json={"chapter_id": 4001},
        )
        assert import_resp.status_code == 200
        flags = import_resp.json()["generation_flags"]
        assert "AI_GENERATED" in flags
        assert "EXTERNAL_AGENT_GENERATED" in flags
        assert "HUMAN_REVIEW_REQUIRED" in flags
        # 持久化 Draft 行同样携带三标记
        draft = db.query(ExternalAgentDraft).filter_by(
            draft_id=import_resp.json()["draft_id"]).first()
        assert set(["AI_GENERATED", "EXTERNAL_AGENT_GENERATED",
                    "HUMAN_REVIEW_REQUIRED"]).issubset(set(draft.generation_flags))
        # 且不写正式 Proposal / ACTIVE Knowledge Asset
        assert db.query(Solution).count() == 0
        assert db.query(SolutionContent).count() == 0
        active_kb = db.query(KnowledgeDocument).filter(
            KnowledgeDocument.status == "active",
            KnowledgeDocument.tenant_id == principals["tenant_id"],
        ).count()
        assert active_kb == 0

    def test_step_15_cross_tenant_denied(self, client, db, principals, admin_headers):
        """Step 15: 跨租户拒绝（真实租户隔离 404）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        task_obj.tenant_id = task_obj.tenant_id + 999
        db.commit()
        r = client.get(f"/api/bid-agents/tasks/{task['id']}", headers=admin_headers)
        assert r.status_code == 404

    def test_step_16_audit_records_present(self, client, db, principals, admin_headers, approver_headers):
        """Step 16: 关键操作在 audit_logs 表存在真实事件内容（不再占位断言时间戳）。"""
        pkg = _create_context_package(client, admin_headers)
        task = _create_agent_task(client, admin_headers, pkg["id"])
        client.post(f"/api/bid-agents/tasks/{task['id']}/approve",
                    headers=approver_headers, json={"notes": "Approved"})
        client.post(f"/api/bid-agents/tasks/{task['id']}/dispatch",
                    headers=admin_headers, json={"request_id": "d1"})
        task_obj = db.query(ExternalAgentTask).filter_by(task_id=task["id"]).first()
        _to_review_state(db, task_obj)
        result = _mk_result(db, task_obj, task_obj.tenant_id, "Audit content")
        client.post(f"/api/bid-agents/tasks/{result.task_id}/result/review",
                    headers=approver_headers, json={"approved": True, "notes": "OK"})
        client.post(f"/api/bid-agents/tasks/{result.task_id}/result/import-draft",
                    headers=admin_headers, json={"chapter_id": 5001})

        # 真实审计事件：查询 audit_logs 表断言 action + 关键字段
        audits = db.query(AuditLog).filter(
            AuditLog.tenant_id == principals["tenant_id"],
        ).all()
        actions = {a.action for a in audits}
        assert "external_agent.task_submit" in actions
        assert "external_agent.task_approved_gate_a" in actions
        assert "external_agent.task_dispatched" in actions
        assert "external_agent.result_reviewed" in actions
        assert "external_agent.result_imported_as_draft" in actions

        # 关键事件内容真实（含 task_id / actor / correlation_id）。注意每次
        # context-package 调用都会附带建一个 task，故定位本用例实际操作的 task_id。
        submit = next(a for a in audits
                      if a.action == "external_agent.task_submit"
                      and json.loads(a.detail)["task_id"] == task["id"])
        detail = json.loads(submit.detail)
        assert detail["task_id"] == task["id"]
        assert "correlation_id" in detail
        imported = next(a for a in audits
                        if a.action == "external_agent.result_imported_as_draft"
                        and json.loads(a.detail)["task_id"] == task["id"])
        idetail = json.loads(imported.detail)
        assert idetail["task_id"] == task["id"]
        assert idetail["draft_id"] > 0
        assert set(["AI_GENERATED", "EXTERNAL_AGENT_GENERATED",
                    "HUMAN_REVIEW_REQUIRED"]).issubset(set(idetail["generation_flags"]))
