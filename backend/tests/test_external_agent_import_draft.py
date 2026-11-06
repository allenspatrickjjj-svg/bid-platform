"""TASK-E（三）Import as Draft 真实语义验收测试 —— 不 mock RBAC。

逐项证明用户指令原文要求的验收点：

> import-draft 必须创建持久化 Draft 记录（不是仅修改 result 状态），
> 返回可检索的 draft_id，建立 task/result/bid/context/draft 关联，
> 保存引用追溯，标记 AI_GENERATED/EXTERNAL_AGENT_GENERATED/HUMAN_REVIEW_REQUIRED，
> 无 Gate B 禁止，幂等，跨租户隔离，不写正式 Proposal/ACTIVE Knowledge Asset。

复用 test_external_agent_identity_bridge 的 bind_and_grant 真实身份链 fixture
（User → LegacyUserMembership 显式绑定 → TenantUser → Role/Permission），
核心测试一律走真实 RBAC 判定与真实身份桥解析。
"""
import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from models import (
    BizProject, ExternalExecutionAttempt, KnowledgeDocument, Solution,
    SolutionContent, Tenant,
)
from models_agent_collaboration import (
    BidContextPackage,
    ExternalAgentDraft,
    ExternalAgentResult,
    ExternalAgentTask,
)
from external_agent_gateway import ExternalAgentGateway
from routers.external_dispatch import claim
from external_agent_execution_bridge import (
    dispatch_collaboration_task, stage_callback_result,
)
from human_principal import make_human_principal

from tests.test_external_agent_identity_bridge import (
    AGENT_PERMS,
    _auth,
    _ctx,
    bind_and_grant,
    client,  # noqa: F401  （pytest fixture 复用）
    db,      # noqa: F401  （pytest fixture 复用）
)


# ----------------------------------------------------------------------
# 构造辅助：ACCEPTED 任务 + Gate B 已接受结果（真实 hash 状态）
# ----------------------------------------------------------------------

def _real_hash(content: str) -> str:
    """与 Gateway._result_hash 一致的 sha256（normalized_content）。"""
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def _seed_accepted_task(db, tenant_id, requester_id, bid_id=None,
                        normalized_content="AI 生成的草稿正文",
                        reviewed_result_hash=None,
                        accepted=True, task_status="ACCEPTED",
                        citations=None, proposed_sections=None):
    """经真实 dispatch/callback/Gate B 建立可导入的执行来源链。"""
    project = BizProject(tenant_id=tenant_id, name="Import draft isolation")
    db.add(project)
    db.flush()
    if bid_id is not None:
        project.id = bid_id
        db.flush()
    cp = BidContextPackage(
        tenant_id=tenant_id, bid_id=project.id, is_external=True,
        sensitive_level="internal", created_by=requester_id,
        content_hash=f"cp-hash-{uuid.uuid4().hex[:8]}",
    )
    db.add(cp)
    db.flush()
    task = ExternalAgentTask(
        tenant_id=tenant_id, bid_id=project.id,
        context_package_id=cp.context_package_id,
        provider="workbuddy", capability="bid_strategy",
        task_instruction="生成投标策略", requested_sections=["技术方案"],
        status="QUEUED", human_gate_a_approved=True,
        correlation_id=f"corr-{uuid.uuid4().hex[:10]}",
        idempotency_key=f"idem-{uuid.uuid4().hex[:10]}",
        requested_by=requester_id,
    )
    db.add(task)
    db.flush()
    execution = dispatch_collaboration_task(db, task)
    _, principal = make_human_principal(
        db, db.get(Tenant, tenant_id),
        f"import-executor-{uuid.uuid4().hex[:8]}", grant=False)
    attempt = db.get(ExternalExecutionAttempt, execution["attempt_id"])
    claim(execution["dispatch_id"], {
        "tenant_id": tenant_id, "executor": "WorkBuddy"}, db)
    payload = {
        "proposed_sections": proposed_sections or {
            "技术方案": "离线测试的完整投标技术方案正文"},
        "citations": citations or [],
    }
    staged = stage_callback_result(
        db, tenant_id, attempt.id, payload, executor="WorkBuddy",
        principal_id=principal.id)
    assert staged["success"] is True, staged
    result = db.query(ExternalAgentResult).filter_by(
        result_id=staged["result_id"]).one()
    result.normalized_content = normalized_content
    if accepted:
        reviewer, _, _ = bind_and_grant(db, "manager", ["bid.agent.review"])
        ExternalAgentGateway(db, _ctx(db, reviewer, tenant_id)).review_task_result(
            task.task_id, approved=True)
    result.reviewed_by = requester_id if accepted else None
    result.accepted = accepted
    result.reviewed_result_hash = reviewed_result_hash
    if accepted and reviewed_result_hash is None:
        result.reviewed_result_hash = _real_hash(result.normalized_content)
    task.status = task_status
    db.commit()
    return cp, task, result


def _import_url(task_id):
    return f"/api/bid-agents/tasks/{task_id}/result/import-draft"


# ----------------------------------------------------------------------
# 1. 核心：import 创建持久化 Draft 记录（非仅修改 result 状态）
# ----------------------------------------------------------------------

class TestImportCreatesPersistentDraft:
    def test_import_persists_draft_row_and_result_unchanged(self, client, db):
        """import 后 external_agent_drafts 存在新行；result 不被改写为「已导入」标记。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id)
        assert db.query(ExternalAgentDraft).count() == 0

        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        assert resp.status_code == 200, resp.text

        # 1) 持久化 Draft 行真实存在（不是仅改 result 状态）
        drafts = db.query(ExternalAgentDraft).all()
        assert len(drafts) == 1
        draft = drafts[0]
        assert draft.draft_id == resp.json()["draft_id"]
        assert draft.status == "DRAFT"

        # 2) result 本身不被改写（accepted 状态保留，内容未被替换/清空）
        db.refresh(result)
        assert result.accepted is True
        assert result.normalized_content == "AI 生成的草稿正文"

    def test_import_returns_retrievable_draft_id(self, client, db):
        """返回的 draft_id 可经 get_draft 检索（真实持久化，非一次性幻影）。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id)
        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        draft_id = resp.json()["draft_id"]

        # 通过 Gateway.get_draft 服务层检索（bid.agent.read 授权）
        gateway = ExternalAgentGateway(db, _ctx(db, user, tenant_id))
        got = gateway.get_draft(draft_id)
        assert got["draft_id"] == draft_id
        assert got["task_id"] == task.task_id
        assert got["result_id"] == result.result_id
        assert got["status"] == "DRAFT"
        assert got["imported_by"] == user.id
        assert got["imported_at"] is not None


# ----------------------------------------------------------------------
# 2. 关联：task / result / bid / context / draft 全链关联
# ----------------------------------------------------------------------

class TestDraftAssociations:
    def test_draft_links_task_result_bid_context(self, client, db):
        """Draft 行建立 task/result/bid/context_package 全链外键关联。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id, bid_id=777)
        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers,
                           json={"chapter_id": 9})
        assert resp.status_code == 200, resp.text

        draft = db.query(ExternalAgentDraft).filter_by(
            draft_id=resp.json()["draft_id"]).first()
        assert draft.task_id == task.task_id
        assert draft.result_id == result.result_id
        assert draft.bid_id == 777
        assert draft.context_package_id == cp.context_package_id
        assert draft.chapter_id == 9
        assert draft.tenant_id == tenant_id
        assert draft.imported_by == user.id
        assert draft.idempotency_key == f"import-draft-{task.task_id}-{result.result_id}"


# ----------------------------------------------------------------------
# 3. 引用追溯 citation_trace
# ----------------------------------------------------------------------

class TestCitationTrace:
    def test_citation_trace_contains_full_provenance(self, client, db):
        """citation_trace 保存 task/result/bid/context/provider/citations/reviewed_result_hash。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        citations = [{"source": "kb-7", "quote": "企业资质 X"}, {"source": "kb-8", "quote": "案例 Y"}]
        cp, task, result = _seed_accepted_task(
            db, tenant_id, user.id, bid_id=555, citations=citations)
        expected_hash = _real_hash(result.normalized_content)
        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        draft = db.query(ExternalAgentDraft).filter_by(
            draft_id=resp.json()["draft_id"]).first()

        trace = json.loads(draft.citation_trace)
        assert trace["source"] == "external_agent_result"
        assert trace["task_id"] == task.task_id
        assert trace["result_id"] == result.result_id
        assert trace["bid_id"] == 555
        assert trace["context_package_id"] == cp.context_package_id
        assert trace["provider"] == "workbuddy"
        assert trace["citations"] == citations
        assert trace["reviewed_result_hash"] == expected_hash


# ----------------------------------------------------------------------
# 4. 生成标记：AI_GENERATED / EXTERNAL_AGENT_GENERATED / HUMAN_REVIEW_REQUIRED
# ----------------------------------------------------------------------

class TestGenerationFlags:
    def test_three_required_flags_present(self, client, db):
        """Draft 强制携带三个生成标记（AI 生成红线）。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id)
        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        body = resp.json()
        flags = body["generation_flags"]
        assert "AI_GENERATED" in flags
        assert "EXTERNAL_AGENT_GENERATED" in flags
        assert "HUMAN_REVIEW_REQUIRED" in flags
        # 持久化行同样携带
        draft = db.query(ExternalAgentDraft).filter_by(draft_id=body["draft_id"]).first()
        assert set(["AI_GENERATED", "EXTERNAL_AGENT_GENERATED",
                    "HUMAN_REVIEW_REQUIRED"]).issubset(set(draft.generation_flags))


# ----------------------------------------------------------------------
# 5. 无 Gate B 禁止导入
# ----------------------------------------------------------------------

class TestGateBRequired:
    def test_import_rejected_when_task_not_accepted(self, client, db):
        """任务非 ACCEPTED（如仍 WAITING_RESULT_REVIEW）→ 400，禁止导入。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(
            db, tenant_id, user.id, task_status="WAITING_RESULT_REVIEW",
            accepted=None, reviewed_result_hash=None)
        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        assert resp.status_code == 400
        assert db.query(ExternalAgentDraft).count() == 0

    def test_import_rejected_when_result_not_accepted(self, client, db):
        """任务 ACCEPTED 但 result 未经 Gate B 接受（accepted=None）→ 403。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(
            db, tenant_id, user.id, accepted=None, reviewed_result_hash=None)
        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        assert resp.status_code == 403
        assert "Gate B" in resp.json()["detail"]
        assert db.query(ExternalAgentDraft).count() == 0

    def test_import_rejected_when_no_permission(self, client, db):
        """无 bid.agent.import_draft 权限 → 403（真实 RBAC，不 mock）。"""
        creator, _, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        # manager 只授予 read，不授予 import_draft
        bind_and_grant(db, "manager", ["bid.agent.read"])
        cp, task, result = _seed_accepted_task(db, tenant_id, creator.id)
        headers = _auth(client, "manager")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        assert resp.status_code == 403
        assert db.query(ExternalAgentDraft).count() == 0


# ----------------------------------------------------------------------
# 6. Gate B 失效检测（评审后内容被篡改 → 409 + 审核失效）
# ----------------------------------------------------------------------

class TestGateBInvalidation:
    def test_import_rejected_when_result_changed_after_review(self, client, db):
        """评审后 normalized_content 变化（hash 不匹配）→ 409 + Gate B 状态重置。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        # seed 时 reviewed_result_hash = 原始内容的真实 hash（Gate B 初审通过）
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id)
        assert result.reviewed_result_hash == _real_hash("AI 生成的草稿正文")
        # 篡改内容：当前 hash ≠ reviewed_result_hash
        result.normalized_content = "篡改后的内容"
        db.commit()

        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        assert resp.status_code == 409

        # 审核失效：accepted/reviewed_by/reviewed_at/reviewed_result_hash 全部重置
        db.expire_all()
        persisted_result = db.query(ExternalAgentResult).filter_by(
            result_id=result.result_id).one()
        assert persisted_result.accepted is False
        assert persisted_result.reviewed_by is None
        assert persisted_result.reviewed_at is None
        assert persisted_result.reviewed_result_hash is None
        # 任务回退到 WAITING_RESULT_REVIEW，强制重新评审
        persisted_task = db.query(ExternalAgentTask).filter_by(
            task_id=task.task_id).one()
        assert persisted_task.status == "WAITING_RESULT_REVIEW"
        # 未创建任何 Draft
        assert db.query(ExternalAgentDraft).count() == 0


# ----------------------------------------------------------------------
# 7. 幂等：重复导入返回同一 Draft，不重复创建
# ----------------------------------------------------------------------

class TestIdempotency:
    def test_second_import_returns_same_draft(self, client, db):
        """同 (task_id, result_id) 二次 import 返回同一 draft_id，DB 仍只有 1 行。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id)
        headers = _auth(client, "admin")

        resp1 = client.post(_import_url(task.task_id), headers=headers, json={})
        resp2 = client.post(_import_url(task.task_id), headers=headers, json={})
        assert resp1.status_code == 200 and resp2.status_code == 200
        body1, body2 = resp1.json(), resp2.json()
        assert body1["draft_id"] == body2["draft_id"]
        assert body2["status"] == "imported_as_draft"
        # 数据库中仍然只有一条 Draft（幂等不重复创建）
        assert db.query(ExternalAgentDraft).filter_by(task_id=task.task_id).count() == 1


# ----------------------------------------------------------------------
# 8. 跨租户隔离
# ----------------------------------------------------------------------

class TestCrossTenantIsolation:
    def test_cross_tenant_import_denied_404(self, client, db):
        """跨租户 task_id → 404（租户隔离 fail closed），且不创建 Draft。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id)
        # 把任务篡改到另一个租户
        task.tenant_id = tenant_id + 999
        db.commit()
        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        assert resp.status_code == 404
        assert db.query(ExternalAgentDraft).count() == 0

    def test_cross_tenant_draft_read_denied(self, client, db):
        """跨租户 draft_id 经 get_draft 检索 → 404（服务层租户隔离）。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id)
        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        draft_id = resp.json()["draft_id"]
        # 篡改 draft 租户归属
        draft = db.query(ExternalAgentDraft).filter_by(draft_id=draft_id).first()
        draft.tenant_id = tenant_id + 999
        db.commit()
        gateway = ExternalAgentGateway(db, _ctx(db, user, tenant_id))
        with pytest.raises(Exception) as exc:
            gateway.get_draft(draft_id)
        assert getattr(exc.value, "status_code", None) == 404


# ----------------------------------------------------------------------
# 9. 不写正式 Proposal / ACTIVE Knowledge Asset
# ----------------------------------------------------------------------

class TestNoFormalProposalOrKnowledgeAsset:
    def test_import_does_not_create_solution_or_active_knowledge(self, client, db):
        """import 只写 external_agent_drafts；绝不写 solutions/solution_contents
        （正式 Proposal）或 knowledge_documents ACTIVE 资产。"""
        user, tu, tenant_id = bind_and_grant(db, "admin", AGENT_PERMS)
        cp, task, result = _seed_accepted_task(db, tenant_id, user.id)

        solutions_before = db.query(Solution).count()
        contents_before = db.query(SolutionContent).count()
        kb_docs_before = db.query(KnowledgeDocument).count()

        headers = _auth(client, "admin")
        resp = client.post(_import_url(task.task_id), headers=headers, json={})
        assert resp.status_code == 200, resp.text

        # 正式 Proposal（Solution/SolutionContent）零增长
        assert db.query(Solution).count() == solutions_before
        assert db.query(SolutionContent).count() == contents_before
        # Knowledge Asset 零增长（尤其不会出现 ACTIVE 资产）
        assert db.query(KnowledgeDocument).count() == kb_docs_before
        active_kb = db.query(KnowledgeDocument).filter(
            KnowledgeDocument.status == "active",
            KnowledgeDocument.tenant_id == tenant_id,
        ).count()
        assert active_kb == 0

        # 唯一新增：external_agent_drafts 的 DRAFT 行
        draft = db.query(ExternalAgentDraft).filter_by(
            draft_id=resp.json()["draft_id"]).first()
        assert draft is not None
        assert draft.status == "DRAFT"  # 草稿态，须人工复核后才可另行沉淀
