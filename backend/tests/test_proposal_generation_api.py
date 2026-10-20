"""TASK-AI-BID-006 — Proposal Generation API 集成测试（#451 后端门禁）。

通过真实 HTTP（TestClient）端到端驱动 /api/proposal-generation 路由，
复用 test_external_agent_identity_bridge 的 fixture（真实身份桥 + 真实 RBAC）。
不访问真实 Provider / 公网：
- 外部路径用 _StubGateway（不真实外发，仅验证编排经 Gateway 流转）；
- 内部路径用真实 business_ai_launcher（无任何 AI 密钥 → AIUnavailableError 诚实失败，
  验证 API 不伪造成功、如实返回 502 并把章节置为 FAILED）。

覆盖：计划创建/幂等/详情/列表、展开章节、聚合状态、上下文（招标要求+评分项）、
租户隔离（404）、RBAC（403）、内部执行诚实失败（502+FAILED）、外部路径经 Gateway
（不绕过 Gate A）、章节审核（职责分离）、质量门禁（复用 review 权威 + auto_approved=False）、
组装（不写 final）、草稿预览（只读 + 版本历史）。
"""
import uuid

import pytest

from tests.test_external_agent_identity_bridge import (  # noqa: F401
    _auth, bind_and_grant, client, db,
)
from models import BizScoreItem, Requirement, ScoreCard, Solution, Tender
from models_agent_collaboration import ExternalAgentTask, ExternalAgentResult
from models_proposal_generation import (
    SECTION_TYPES, ProposalSectionTask, STATUS_FAILED, STATUS_QUEUED,
    STATUS_TIMED_OUT, STATUS_WAITING_HUMAN_REVIEW,
)

BASE = "/api/proposal-generation"

PG_PERMS = [
    "bid.proposal_generation.read",
    "bid.proposal_generation.create",
    "bid.proposal_generation.execute",
    "bid.proposal_generation.review",
    "bid.proposal_generation.assemble",
    "bid.proposal_generation.quality",
]


# ----------------------------------------------------------------------
# 辅助
# ----------------------------------------------------------------------

def _mk_tender_solution(db, tenant_id):
    tender = Tender(tenant_id=tenant_id, title=f"招标-{uuid.uuid4().hex[:6]}")
    db.add(tender)
    db.flush()
    sol = Solution(tenant_id=tenant_id, tender_id=tender.id, name="方案")
    db.add(sol)
    db.commit()
    return tender, sol


def _mk_plan_via_api(client, headers, tender, sol, strategy="mixed"):
    r = client.post(f"{BASE}/plans", headers=headers, json={
        "bid_id": tender.id, "generation_strategy": strategy,
        "solution_id": sol.id,
        "knowledge_asset_refs": [{"asset_type": "BidCase", "asset_id": 1}],
        "source_document_refs": [{"source_type": "bid_tender", "source_id": tender.id}],
    })
    assert r.status_code == 200, r.text
    return r.json()


def _gen_sections(client, headers, plan_id):
    r = client.post(f"{BASE}/plans/{plan_id}/generate-sections", headers=headers, json={})
    assert r.status_code == 200, r.text
    return r.json()


def _first_section(client, headers, plan_id):
    r = client.get(f"{BASE}/plans/{plan_id}", headers=headers)
    assert r.status_code == 200, r.text
    secs = r.json()["sections"]
    assert secs, "no sections generated"
    return secs[0]


# ----------------------------------------------------------------------
# 1. 计划生命周期（创建/幂等/详情/列表/展开/聚合）
# ----------------------------------------------------------------------

class TestPlanLifecycle:
    def test_create_and_get_plan(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol)
        assert plan["success"] and plan["plan_id"] > 0
        assert plan["idempotent"] is False
        detail = client.get(f"{BASE}/plans/{plan['plan_id']}", headers=headers)
        assert detail.status_code == 200
        body = detail.json()
        assert body["bid_id"] == tender.id and body["solution_id"] == sol.id
        assert body["status"] == "PENDING"

    def test_create_plan_idempotent(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        p1 = _mk_plan_via_api(client, headers, tender, sol)
        p2 = _mk_plan_via_api(client, headers, tender, sol)
        assert p1["plan_id"] == p2["plan_id"]
        assert p2["idempotent"] is True

    def test_list_plans(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol)
        r = client.get(f"{BASE}/plans", headers=headers)
        assert r.status_code == 200
        ids = [p["plan_id"] for p in r.json()]
        assert plan["plan_id"] in ids

    def test_generate_sections_eight_types(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol, strategy="internal")
        gen = _gen_sections(client, headers, plan["plan_id"])
        assert len(gen["created"]) == 8
        detail = client.get(f"{BASE}/plans/{plan['plan_id']}", headers=headers).json()
        types = {s["section_type"] for s in detail["sections"]}
        assert types == set(SECTION_TYPES)

    def test_aggregate_status(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol, strategy="internal")
        _gen_sections(client, headers, plan["plan_id"])
        r = client.get(f"{BASE}/plans/{plan['plan_id']}/status", headers=headers)
        assert r.status_code == 200
        assert r.json()["sections"] == 8


# ----------------------------------------------------------------------
# 2. 上下文（招标要求 + 评分项，只读）
# ----------------------------------------------------------------------

class TestPlanContext:
    def test_context_returns_requirements_and_score_items(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        req = Requirement(tenant_id=tid, tender_id=tender.id, name="资质要求", category="qualification")
        card = ScoreCard(tenant_id=tid, tender_id=tender.id, name="评分卡", total_score=100.0)
        db.add_all([req, card])
        db.flush()
        item = BizScoreItem(tenant_id=tid, score_card_id=card.id, name="技术分", weight=0.6, max_score=60.0)
        db.add(item)
        db.commit()
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol)
        r = client.get(f"{BASE}/plans/{plan['plan_id']}/context", headers=headers)
        assert r.status_code == 200
        body = r.json()
        assert body["tender"]["id"] == tender.id
        assert any(x["name"] == "资质要求" for x in body["requirements"])
        assert any(x["name"] == "技术分" for x in body["score_items"])


# ----------------------------------------------------------------------
# 3. 租户隔离 + RBAC（fail closed）
# ----------------------------------------------------------------------

class TestTenantIsolationAndRBAC:
    def test_cross_tenant_plan_read_404(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers_admin = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers_admin, tender, sol)
        # 篡改计划租户归属 → admin 读取 → 404（不泄露存在性）
        from models_proposal_generation import ProposalGenerationPlan
        p = db.query(ProposalGenerationPlan).get(plan["plan_id"])
        p.tenant_id = tid + 999
        db.commit()
        r = client.get(f"{BASE}/plans/{plan['plan_id']}", headers=headers_admin)
        assert r.status_code == 404

    def test_create_without_permission_403(self, client, db):
        _, _, tid = bind_and_grant(db, "member", [])  # 无任何 proposal_generation 权限
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "member")
        r = client.post(f"{BASE}/plans", headers=headers, json={
            "bid_id": tender.id, "generation_strategy": "internal", "solution_id": sol.id,
        })
        assert r.status_code == 403

    def test_review_requires_review_permission_403(self, client, db):
        # admin 只有 create+read+execute（无 review）
        _, _, tid = bind_and_grant(db, "admin", [
            "bid.proposal_generation.create",
            "bid.proposal_generation.read",
            "bid.proposal_generation.execute",
        ])
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol, strategy="internal")
        _gen_sections(client, headers, plan["plan_id"])
        st = _first_section(client, headers, plan["plan_id"])
        # 直接推进到待审核态（绕过执行，专注审核权限边界）
        task = db.query(ProposalSectionTask).get(st["section_task_id"])
        task.status = STATUS_WAITING_HUMAN_REVIEW
        task.result_hash = None
        db.commit()
        r = client.post(f"{BASE}/section-tasks/{st['section_task_id']}/review",
                        headers=headers, json={"approved": True})
        assert r.status_code == 403


# ----------------------------------------------------------------------
# 4. 内部执行路径（真实 launcher，无密钥 → 诚实失败，不伪造成功）
# ----------------------------------------------------------------------

class TestInternalExecute:
    def test_internal_execute_honest_failure_marks_failed(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol, strategy="internal")
        _gen_sections(client, headers, plan["plan_id"])
        st = _first_section(client, headers, plan["plan_id"])
        # 真实 launcher：测试环境 AI 不可用（无密钥 / 密钥被 provider 拒绝）
        # → 诚实 502 + 章节 FAILED。断言精确到失败原因：必须是「AI 不可用」类
        # 诚实失败，而非调用签名/装配错误（签名错误曾被 in (500,502) 宽断言
        # 掩盖，真实 18080 联调暴露后收紧）。
        r = client.post(f"{BASE}/section-tasks/{st['section_task_id']}/execute-internal",
                        headers=headers, json={"instruction": "写章节"})
        assert r.status_code == 502, r.text
        assert any(k in r.text for k in
                   ("不可用", "未配置", "密钥", "credentials", "provider")), r.text
        detail = client.get(f"{BASE}/section-tasks/{st['section_task_id']}", headers=headers)
        assert detail.json()["status"] == STATUS_FAILED


# ----------------------------------------------------------------------
# 5. 外部路径经 Gateway（不绕过 Gate A）
# ----------------------------------------------------------------------

class TestExternalPath:
    def test_external_execute_via_gateway_and_gate_a_not_bypassed(self, client, db, monkeypatch):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol, strategy="external")
        _gen_sections(client, headers, plan["plan_id"])
        st = _first_section(client, headers, plan["plan_id"])

        # Stub Gateway：记录 submit、构造 TASK-005 task（不真实外发）
        import routers.proposal_generation as pg_router

        class _StubGateway:
            def __init__(self, db2, tid2):
                self.db = db2
                self.tenant_id = tid2
                self.submitted = []

            def submit_agent_task(self, bid_id, analysis_result, capability,
                                  task_instruction, requested_sections, idempotency_key=None):
                t = ExternalAgentTask(
                    tenant_id=self.tenant_id, bid_id=bid_id, context_package_id=1,
                    provider="workbuddy", capability=capability,
                    task_instruction=task_instruction,
                    requested_sections=requested_sections,
                    status="WAITING_HUMAN_APPROVAL",
                    correlation_id=f"corr-{uuid.uuid4().hex[:8]}", requested_by=1)
                self.db.add(t)
                self.db.flush()
                self.submitted.append(t.task_id)
                return {"success": True, "task_id": t.task_id, "status": t.status}

            def import_result_as_draft(self, task_id):
                from models_agent_collaboration import ExternalAgentDraft
                d = ExternalAgentDraft(
                    tenant_id=self.tenant_id, task_id=task_id, result_id=1, bid_id=1,
                    context_package_id=1, content="外部草稿", citation_trace="{}",
                    generation_flags=["AI_GENERATED"], status="DRAFT",
                    idempotency_key=f"import-draft-{task_id}-1", imported_by=1)
                self.db.add(d)
                self.db.flush()
                return {"success": True, "draft_id": d.draft_id}

        holder = {}

        def factory():
            gw = _StubGateway(db, tid)
            holder["gw"] = gw
            return gw

        # 经编排器注入 factory（测试期替换外部执行依赖，不绕过编排器/授权/状态机）
        monkeypatch.setattr(
            pg_router, "_orchestrator",
            lambda db2, tenant_id2, user2: __import__(
                "proposal_generation_orchestrator", fromlist=["x"]).ProposalGenerationOrchestrator(
                    db2,
                    __import__("proposal_generation_orchestrator", fromlist=["x"]).build_orchestrator_context(
                        db2, user2, tenant_id2),
                    external_gateway_factory=factory))

        r = client.post(f"{BASE}/section-tasks/{st['section_task_id']}/execute-external",
                        headers=headers, json={"instruction": "生成章节"})
        assert r.status_code == 200, r.text
        assert r.json()["agent_task_id"] in holder["gw"].submitted

        # Gate A 未批 → advance 不前进（保持 QUEUED，不静默成功）
        adv = client.post(f"{BASE}/section-tasks/{st['section_task_id']}/advance-external",
                          headers=headers, json={})
        assert adv.status_code == 200
        detail = client.get(f"{BASE}/section-tasks/{st['section_task_id']}", headers=headers)
        assert detail.json()["status"] == STATUS_QUEUED


# ----------------------------------------------------------------------
# 6. 章节审核（职责分离：第三方接受）
# ----------------------------------------------------------------------

class TestSectionReview:
    def test_third_party_accept_via_api(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers_admin = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers_admin, tender, sol, strategy="internal")
        _gen_sections(client, headers_admin, plan["plan_id"])
        st = _first_section(client, headers_admin, plan["plan_id"])
        task = db.query(ProposalSectionTask).get(st["section_task_id"])
        task.status = STATUS_WAITING_HUMAN_REVIEW
        task.result_hash = None
        db.commit()
        # manager（第三方，非计划创建者）审核 → 接受
        bind_and_grant(db, "manager", PG_PERMS)
        headers_mgr = _auth(client, "manager")
        r = client.post(f"{BASE}/section-tasks/{st['section_task_id']}/review",
                        headers=headers_mgr, json={"approved": True, "notes": "通过"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "ACCEPTED"


# ----------------------------------------------------------------------
# 7. 质量门禁（复用 review 权威 + auto_approved=False）
# ----------------------------------------------------------------------

class TestQualityGate:
    def test_quality_gate_blocks_missing_and_never_auto_approves(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol, strategy="internal")
        _gen_sections(client, headers, plan["plan_id"])
        r = client.get(f"{BASE}/plans/{plan['plan_id']}/quality", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["auto_approved"] is False
        assert len(body["missing_sections"]) == 8
        assert any(b["kind"] == "missing_sections" for b in body["blocking_findings"])
        # 复用 review 权威
        assert body["overall_existing_quality_result"].get("review_id")


# ----------------------------------------------------------------------
# 9. 输入变化失效检测（staleness）
# ----------------------------------------------------------------------

class TestStaleness:
    def test_input_change_marks_stale(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol)

        # 相同输入 → 不失效
        same = client.post(
            f"{BASE}/plans/{plan['plan_id']}/staleness", headers=headers, json={
                "knowledge_asset_refs": [{"asset_type": "BidCase", "asset_id": 1}],
                "source_document_refs": [{"source_type": "bid_tender", "source_id": tender.id}],
            })
        assert same.status_code == 200, same.text
        assert same.json()["stale"] is False

        # 输入变化 → 失效（既有生成/审批结果失效，如实报告）
        changed = client.post(
            f"{BASE}/plans/{plan['plan_id']}/staleness", headers=headers, json={
                "knowledge_asset_refs": [{"asset_type": "BidCase", "asset_id": 999}],
                "source_document_refs": [{"source_type": "bid_tender", "source_id": tender.id}],
            })
        assert changed.status_code == 200, changed.text
        body = changed.json()
        assert body["stale"] is True
        assert body["current_hash"] != body["plan_hash"]


# ----------------------------------------------------------------------
# 8. 组装（不写 final）+ 草稿预览（只读 + 版本历史）
# ----------------------------------------------------------------------

class TestAssembleAndPreview:
    def test_assemble_no_final_and_preview_readonly(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol, strategy="internal")
        _gen_sections(client, headers, plan["plan_id"])
        # 组装（无 ACCEPTED → 全部缺失，但绝不写 final）
        r = client.post(f"{BASE}/plans/{plan['plan_id']}/assemble", headers=headers, json={})
        assert r.status_code == 200, r.text
        assert r.json()["human_review_required"] is True
        from models import SolutionContent
        finals = db.query(SolutionContent).filter(
            SolutionContent.tenant_id == tid,
            SolutionContent.content_type == "final").count()
        assert finals == 0
        # 草稿预览（只读，含版本历史键）
        prev = client.get(f"{BASE}/plans/{plan['plan_id']}/draft-preview", headers=headers)
        assert prev.status_code == 200
        body = prev.json()
        assert "version_history" in body and "current_version" in body


# ----------------------------------------------------------------------
# 10. 超时（TIMED_OUT）如实反映 + 重试恢复
# ----------------------------------------------------------------------

class TestTimeoutAndRetry:
    def test_agent_timed_out_reflects_section_timed_out_and_retry(self, client, db):
        _, _, tid = bind_and_grant(db, "admin", PG_PERMS)
        tender, sol = _mk_tender_solution(db, tid)
        headers = _auth(client, "admin")
        plan = _mk_plan_via_api(client, headers, tender, sol, strategy="external")
        _gen_sections(client, headers, plan["plan_id"])
        st = _first_section(client, headers, plan["plan_id"])
        assert st["execution_mode"] == "external"

        # 直接构造 TASK-005 task 并关联（advance 路径只读取该权威状态）
        task = db.query(ProposalSectionTask).get(st["section_task_id"])
        agent = ExternalAgentTask(
            tenant_id=tid, bid_id=tender.id, context_package_id=1,
            provider="workbuddy", capability="solution_design",
            task_instruction="t", requested_sections=[st["section_type"]],
            status="WAITING_HUMAN_APPROVAL",
            correlation_id=f"corr-{uuid.uuid4().hex[:8]}", requested_by=1)
        db.add(agent)
        db.flush()
        task.agent_task_id = agent.task_id
        # 直接推进到 QUEUED（聚焦 advance 的 TIMED_OUT 语义，与既有测试
        # 直接置 WAITING_HUMAN_REVIEW 同法）
        task.status = STATUS_QUEUED
        db.commit()

        # Agent 超时 → advance 如实推进 QUEUED→GENERATING→TIMED_OUT
        agent.status = "TIMED_OUT"
        db.commit()
        adv = client.post(f"{BASE}/section-tasks/{st['section_task_id']}/advance-external",
                          headers=headers, json={})
        assert adv.status_code == 200, adv.text
        assert adv.json()["success"] is False
        detail = client.get(f"{BASE}/section-tasks/{st['section_task_id']}", headers=headers)
        assert detail.json()["status"] == STATUS_TIMED_OUT

        # TIMED_OUT 可重试 → 回到 QUEUED 恢复
        rt = client.post(f"{BASE}/section-tasks/{st['section_task_id']}/retry",
                         headers=headers, json={})
        assert rt.status_code == 200, rt.text
        detail = client.get(f"{BASE}/section-tasks/{st['section_task_id']}", headers=headers)
        assert detail.json()["status"] == STATUS_QUEUED
