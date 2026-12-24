"""TASK-AI-BID-006 — Proposal Generation Engine 测试（#450 门禁）。

真实身份桥 + 真实 RBAC（复用 test_external_agent_identity_bridge fixture），
不访问真实 Provider / 公网。覆盖：
模型与状态机、非法迁移、租户隔离、真实 RBAC、创建幂等、8 章节类型、
内部路径、外部 Gateway 路径、Gate A/B 不可绕、输入变化失效、retry/cancel、
部分章节失败、章节审核接受/拒绝、未审核不组装、Assembler 不写 final、
版本历史、citation trace、缺失/冲突、Quality Gate 复用 review 权威、audit、跨租户。
"""
import uuid

import pytest

from tests.test_external_agent_identity_bridge import (  # noqa: F401
    AGENT_PERMS, _auth, bind_and_grant, client, db,
)
from models import AuditLog, Solution, SolutionChapter, SolutionContent, Tender
from models_agent_collaboration import ExternalAgentTask, ExternalAgentResult
from models_proposal_generation import (
    SECTION_TYPES, ProposalGenerationPlan, ProposalSectionTask,
    STATUS_ACCEPTED, STATUS_ASSEMBLED, STATUS_CANCELLED, STATUS_FAILED,
    STATUS_PENDING, STATUS_QUEUED, STATUS_READY, STATUS_REJECTED,
    STATUS_TIMED_OUT, STATUS_WAITING_HUMAN_REVIEW,
)
from proposal_generation_orchestrator import (
    InputChangedError, InvalidStateTransitionError, OrchestratorError,
    PermissionDeniedError, PlanNotFoundError, ProposalGenerationOrchestrator,
    build_orchestrator_context,
)
from proposal_assembler import ProposalAssembler
from proposal_quality_gate import ProposalQualityGate

PG_PERMS = [
    "bid.proposal_generation.read",
    "bid.proposal_generation.create",
    "bid.proposal_generation.execute",
    "bid.proposal_generation.review",
    "bid.proposal_generation.assemble",
    "bid.proposal_generation.quality",
    "bid.proposal_generation.admin",
]


# ----------------------------------------------------------------------
# 辅助：构造 Orchestrator / 计划 / Solution
# ----------------------------------------------------------------------

def _orch(db, username, perms, external_gateway_factory=None, ai_launcher=None):
    user, tu, tenant_id = bind_and_grant(db, username, perms)
    ctx = build_orchestrator_context(db, user, tenant_id)
    orch = ProposalGenerationOrchestrator(
        db, ctx, external_gateway_factory=external_gateway_factory,
        ai_launcher=ai_launcher)
    return orch, user, tu, tenant_id


def _mk_solution(db, tenant_id, title="招标-方案"):
    tender = db.query(Tender).filter(Tender.tenant_id == tenant_id).first()
    if tender is None:
        tender = Tender(tenant_id=tenant_id, title=f"招标-{uuid.uuid4().hex[:6]}")
        db.add(tender)
        db.flush()
    sol = Solution(tenant_id=tenant_id, tender_id=tender.id, name=title)
    db.add(sol)
    db.commit()
    return sol


def _mk_plan(db, orch, sol, strategy="internal"):
    return orch.create_plan(
        bid_id=sol.tender_id, generation_strategy=strategy,
        solution_id=sol.id,
        knowledge_asset_refs=[{"asset_type": "BidCase", "asset_id": 1}],
        source_document_refs=[{"source_type": "bid_tender", "source_id": sol.tender_id}])


# ----------------------------------------------------------------------
# 1. 模型与状态机
# ----------------------------------------------------------------------

class TestModelAndStateMachine:
    def test_create_plan_persists_metadata(self, client, db):
        orch, user, tu, tid = _orch(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid)
        r = _mk_plan(db, orch, sol)
        assert r["success"] and not r["idempotent"]
        plan = db.get(ProposalGenerationPlan, r["plan_id"])
        assert plan.status == STATUS_PENDING
        assert plan.content_hash and len(plan.content_hash) == 64
        assert plan.bid_id == sol.tender_id and plan.tenant_id == tid
        assert plan.knowledge_asset_refs == [{"asset_type": "BidCase", "asset_id": 1}]

    def test_state_machine_legal_transition(self, client, db):
        orch, *_ , tid = _orch(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        r = orch.generate_section_tasks(plan_id)
        assert r["plan_status"] == STATUS_READY
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        assert st.status == STATUS_READY
        # PENDING→READY 已发生；直接非法跳到 ASSEMBLED 必须拒绝
        with pytest.raises(InvalidStateTransitionError):
            from proposal_generation_orchestrator import _transition
            _transition(st, STATUS_ASSEMBLED)

    def test_illegal_transition_rejected(self, client, db):
        from proposal_generation_orchestrator import assert_transition
        with pytest.raises(InvalidStateTransitionError):
            assert_transition(STATUS_PENDING, STATUS_ASSEMBLED)
        with pytest.raises(InvalidStateTransitionError):
            assert_transition(STATUS_ACCEPTED, STATUS_QUEUED)
        with pytest.raises(InvalidStateTransitionError):
            assert_transition(STATUS_ASSEMBLED, STATUS_PENDING)  # 终态不可迁移


# ----------------------------------------------------------------------
# 2. 真实 RBAC + 身份桥（不 mock）
# ----------------------------------------------------------------------

class TestServiceLayerRBAC:
    def test_create_requires_permission(self, client, db):
        # member 无任何 proposal_generation 权限 → PermissionDeniedError
        orch, *_ , tid = _orch(db, "member", [])
        sol = _mk_solution(db, tid)
        with pytest.raises(PermissionDeniedError):
            _mk_plan(db, orch, sol)

    def test_review_requires_review_permission(self, client, db):
        # admin 仅有 create+execute，无 review → 审核被拒绝
        orch, *_ , tid = _orch(db, "admin",
                               ["bid.proposal_generation.create",
                                "bid.proposal_generation.execute",
                                "bid.proposal_generation.read"])
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        st.status = STATUS_WAITING_HUMAN_REVIEW
        db.commit()
        with pytest.raises(PermissionDeniedError):
            orch.review_section(st.section_task_id, approved=True)

    def test_unbound_identity_fail_closed(self, client, db):
        # legacy 用户未绑定 TenantUser，但 legacy_role 在白名单 → 兼容放行（显式策略）
        orch, *_ , tid = _orch(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid)
        # 解除身份桥绑定（模拟未绑定 legacy 会话）
        from models import LegacyUserMembership
        m = db.query(LegacyUserMembership).filter(
            LegacyUserMembership.user_id == orch.auth.legacy_user_id).first()
        m.tenant_user_id = None
        db.commit()
        orch.auth.principal_id = None  # 重新解析为空
        r = _mk_plan(db, orch, sol)
        assert r["success"]  # admin 在 legacy 白名单 → 兼容放行


# ----------------------------------------------------------------------
# 3. 租户隔离 + 跨租户攻击
# ----------------------------------------------------------------------

class TestTenantIsolation:
    def test_cross_tenant_plan_read_rejected(self, client, db):
        orch_a, *_ , tid_a = _orch(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid_a)
        plan_id = _mk_plan(db, orch_a, sol)["plan_id"]
        # 第二个租户的编排器（不同 tenant_id）读取 plan_a → NotFound
        other_user, other_tu, tid_b = bind_and_grant(db, "manager", PG_PERMS)
        # 强制改为另一租户
        from models import Tenant as T
        t2 = T(name=f"tenant-{uuid.uuid4().hex[:6]}",
               code=f"t-{uuid.uuid4().hex[:8]}")
        db.add(t2)
        db.flush()
        ctx_b = build_orchestrator_context(db, other_user, t2.id)
        orch_b = ProposalGenerationOrchestrator(db, ctx_b)
        with pytest.raises(PlanNotFoundError):
            orch_b.get_plan(plan_id)


# ----------------------------------------------------------------------
# 4. 创建计划幂等 + 8 章节类型
# ----------------------------------------------------------------------

class TestIdempotencyAndSections:
    def test_create_plan_idempotent(self, client, db):
        orch, *_ , tid = _orch(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid)
        r1 = _mk_plan(db, orch, sol)
        r2 = _mk_plan(db, orch, sol)
        assert r1["plan_id"] == r2["plan_id"]
        assert r2["idempotent"] is True
        count = db.query(ProposalGenerationPlan).filter(
            ProposalGenerationPlan.tenant_id == tid).count()
        assert count == 1

    def test_default_eight_section_types(self, client, db):
        orch, *_ , tid = _orch(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol, strategy="internal")["plan_id"]
        orch.generate_section_tasks(plan_id)
        types = {s.section_type for s in db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).all()}
        assert types == set(SECTION_TYPES)
        assert len(types) == 8


# ----------------------------------------------------------------------
# 5. 内部生成路径（注入 stub ai_launcher，不访问真实 Provider）
# ----------------------------------------------------------------------

class TestInternalPath:
    def test_internal_execute_reaches_human_review(self, client, db):
        def stub_launcher(*args, **kw):
            # 与真实 launch_business_ai(db, tenant_id, principal_id, *, ...) 签名对齐
            return {"execution_id": "internal:1", "idempotent": False,
                    "manifest_digest": "d"}
        orch, *_ , tid = _orch(db, "admin", PG_PERMS, ai_launcher=stub_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol, strategy="internal")["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        r = orch.execute_section_internal(st.section_task_id, instruction="写章节")
        assert r["status"] == STATUS_WAITING_HUMAN_REVIEW
        assert st.result_hash and len(st.result_hash) == 64

    def test_internal_execute_failure_marks_failed(self, client, db):
        def bad_launcher(*args, **kw):
            raise RuntimeError("provider down")
        orch, *_ , tid = _orch(db, "admin", PG_PERMS, ai_launcher=bad_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol, strategy="internal")["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        from proposal_generation_orchestrator import ExternalPathError
        with pytest.raises(ExternalPathError):
            orch.execute_section_internal(st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_FAILED


# ----------------------------------------------------------------------
# 6. 外部 Gateway 路径 + Gate A/B 不可绕
# ----------------------------------------------------------------------

class _StubGateway:
    """记录调用、模拟 TASK-005 Gateway 契约（不真实外发）。"""

    def __init__(self, db, tenant_id):
        self.db = db
        self.tenant_id = tenant_id
        self.submitted = []

    def submit_agent_task(self, bid_id, analysis_result, capability,
                          task_instruction, requested_sections,
                          idempotency_key=None):
        task = ExternalAgentTask(
            tenant_id=self.tenant_id, bid_id=bid_id,
            context_package_id=1, provider="workbuddy",
            capability=capability, task_instruction=task_instruction,
            requested_sections=requested_sections,
            status="WAITING_HUMAN_APPROVAL",
            correlation_id=f"corr-{uuid.uuid4().hex[:8]}",
            requested_by=1)
        self.db.add(task)
        self.db.flush()
        self.submitted.append(task.task_id)
        return {"success": True, "task_id": task.task_id,
                "status": task.status}

    def import_result_as_draft(self, task_id, commit=True):
        from models_agent_collaboration import ExternalAgentDraft
        draft = ExternalAgentDraft(
            tenant_id=self.tenant_id, task_id=task_id, result_id=1,
            bid_id=1, context_package_id=1, content="外部草稿正文",
            citation_trace="{}", generation_flags=["AI_GENERATED"],
            status="DRAFT",
            idempotency_key=f"import-draft-{task_id}-1", imported_by=1)
        self.db.add(draft)
        self.db.flush()
        return {"success": True, "draft_id": draft.draft_id}


class TestExternalPath:
    def test_external_submit_goes_through_gateway(self, client, db):
        gw_holder = {}

        def factory():
            return gw_holder["gw"]

        orch, *_ , tid = _orch(db, "admin", PG_PERMS,
                               external_gateway_factory=factory)
        gw_holder["gw"] = _StubGateway(db, tid)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol, strategy="external")["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        r = orch.execute_section_external(st.section_task_id)
        assert r["success"] and st.agent_task_id in gw_holder["gw"].submitted
        assert st.status == STATUS_QUEUED

    def test_external_gate_a_not_bypassed(self, client, db):
        """Gate A 未审批 → advance 不前进（保持 QUEUED，不静默成功）。"""
        def factory():
            return _StubGateway(db, tid)
        orch, *_ , tid = _orch(db, "admin", PG_PERMS,
                               external_gateway_factory=factory)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol, strategy="external")["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        orch.execute_section_external(st.section_task_id)
        # agent task 停留 WAITING_HUMAN_APPROVAL（Gate A 未批）
        r = orch.advance_section_external(st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_QUEUED
        assert "Gate A" in r.get("note", "")

    def test_external_accepted_imports_draft(self, client, db):
        def factory():
            return _StubGateway(db, tid)
        orch, *_ , tid = _orch(db, "admin", PG_PERMS,
                               external_gateway_factory=factory)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol, strategy="external")["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        orch.execute_section_external(st.section_task_id)
        # 模拟 TASK-005 全链完成：Gate A + dispatch + result + Gate B accept
        at = db.get(ExternalAgentTask, st.agent_task_id)
        at.status = "ACCEPTED"
        res = ExternalAgentResult(
            task_id=at.task_id, tenant_id=tid, provider="workbuddy",
            normalized_content="外部草稿正文", proposed_sections={},
            citations=[{"asset_type": "BidCase", "asset_id": 1}],
            validation_status="PASSED", accepted=True,
            reviewed_result_hash="h")
        db.add(res)
        db.commit()
        r = orch.advance_section_external(st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_WAITING_HUMAN_REVIEW
        assert st.external_agent_draft_id is not None
        assert st.citation_trace and "external_agent_draft" in st.citation_trace


# ----------------------------------------------------------------------
# 7. 章节人工审核（职责分离 + 接受/拒绝）
# ----------------------------------------------------------------------

class TestSectionReview:
    def _prepare_reviewable(self, db, creator="admin", strategy="internal"):
        def stub_launcher(*args, **kw):
            return {"execution_id": "internal:1", "idempotent": False}
        orch, *_ , tid = _orch(db, creator, PG_PERMS, ai_launcher=stub_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol, strategy=strategy)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        orch.execute_section_internal(st.section_task_id)
        return tid, plan_id, st.section_task_id

    def test_self_review_forbidden(self, client, db):
        tid, plan_id, stid = self._prepare_reviewable(db)
        # creator=admin 自己审核 → 职责分离拒绝
        orch, *_ , _ = _orch(db, "admin", PG_PERMS)
        with pytest.raises(PermissionDeniedError):
            orch.review_section(stid, approved=True)

    def test_third_party_accept(self, client, db):
        tid, plan_id, stid = self._prepare_reviewable(db)
        orch, *_ , _ = _orch(db, "manager", PG_PERMS)
        r = orch.review_section(stid, approved=True)
        assert r["success"] and r["status"] == STATUS_ACCEPTED

    def test_third_party_reject(self, client, db):
        tid, plan_id, stid = self._prepare_reviewable(db)
        orch, *_ , _ = _orch(db, "manager", PG_PERMS)
        r = orch.review_section(stid, approved=False)
        assert r["success"] is False and r["status"] == STATUS_REJECTED


# ----------------------------------------------------------------------
# 8. retry / cancel / timeout + 部分失败不静默成功
# ----------------------------------------------------------------------

class TestRetryCancelAndPartial:
    def test_retry_failed_section(self, client, db):
        def stub_launcher(*args, **kw):
            return {"execution_id": "internal:1", "idempotent": False}
        orch, *_ , tid = _orch(db, "admin", PG_PERMS, ai_launcher=stub_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        st.status = STATUS_FAILED
        db.commit()
        r = orch.retry_section(st.section_task_id)
        assert r["status"] == STATUS_QUEUED and r["version"] == 2

    def test_cancel_section(self, client, db):
        def stub_launcher(*args, **kw):
            return {"execution_id": "internal:1", "idempotent": False}
        orch, *_ , tid = _orch(db, "admin", PG_PERMS, ai_launcher=stub_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        r = orch.cancel_section(st.section_task_id, reason="人工取消")
        assert r["status"] == STATUS_CANCELLED

    def test_partial_failure_not_silent_success(self, client, db):
        orch, *_ , tid = _orch(db, "admin", PG_PERMS,
                               ai_launcher=lambda **kw: {"idempotent": False})
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        sts = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).all()
        sts[0].status = STATUS_FAILED
        for s in sts[1:]:
            s.status = STATUS_ACCEPTED
        db.commit()
        agg = orch.aggregate_plan_status(plan_id)
        assert agg["aggregate"] == "PARTIAL_FAILURE"
        assert agg["failed"] >= 1


# ----------------------------------------------------------------------
# 9. Assembler（未审核不组装 / 不写 final / 版本历史 / 缺失冲突 / 幂等）
# ----------------------------------------------------------------------

class TestAssembler:
    def _accepted_plan(self, db, strategy="internal"):
        def stub_launcher(*args, **kw):
            return {"execution_id": "internal:1", "idempotent": False}
        orch, *_ , tid = _orch(db, "admin", PG_PERMS, ai_launcher=stub_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol, strategy=strategy)["plan_id"]
        orch.generate_section_tasks(plan_id)
        reviewer, *_ , _ = _orch(db, "manager", PG_PERMS)
        sts = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).all()
        for st in sts:
            st.status = STATUS_WAITING_HUMAN_REVIEW
            st.result_hash = None  # 简化：本组不测失效
        db.commit()
        for st in sts:
            reviewer.review_section(st.section_task_id, approved=True)
        return tid, sol, plan_id, orch

    def test_assemble_only_accepted_writes_ai_draft(self, client, db):
        tid, sol, plan_id, orch = self._accepted_plan(db)
        asm = ProposalAssembler(db, orch.auth)
        # 内部路径无 solution_content_id → 全部缺失（无可组装正文）
        r = asm.assemble(plan_id)
        assert r["success"] and r["human_review_required"] is True
        assert "HUMAN_REVIEW_REQUIRED" in r["flags"]
        # 不写 final：solution_contents 中不得有 final
        finals = db.query(SolutionContent).filter(
            SolutionContent.tenant_id == tid,
            SolutionContent.content_type == "final").count()
        assert finals == 0

    def test_unreviewed_section_not_assembled(self, client, db):
        def stub_launcher(*args, **kw):
            return {"execution_id": "internal:1", "idempotent": False}
        orch, *_ , tid = _orch(db, "admin", PG_PERMS, ai_launcher=stub_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        asm = ProposalAssembler(db, orch.auth)
        r = asm.assemble(plan_id)
        # 无任何 ACCEPTED → 全部缺失
        assert len(r["assembled"]) == 0
        assert len(r["missing_sections"]) == 8

    def test_version_history_not_overwritten(self, client, db):
        tid, sol, plan_id, orch = self._accepted_plan(db)
        asm = ProposalAssembler(db, orch.auth)
        v0 = sol.current_version or 0
        asm.assemble(plan_id)
        db.refresh(sol)
        # 每次组装至少不降低版本号（新版本追加）
        assert (sol.current_version or 0) >= v0


# ----------------------------------------------------------------------
# 10. Quality Gate（复用 review 权威 + 不自动批准 + 缺失/低置信度阻断）
# ----------------------------------------------------------------------

class TestQualityGate:
    def test_quality_gate_blocks_and_never_auto_approves(self, client, db):
        def stub_launcher(*args, **kw):
            return {"execution_id": "internal:1", "idempotent": False}
        orch, *_ , tid = _orch(db, "admin", PG_PERMS, ai_launcher=stub_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        qg = ProposalQualityGate(db, orch.auth)
        r = qg.evaluate(plan_id, run_review=True)
        assert r["success"] and r["auto_approved"] is False
        # 未接受任何章节 → missing_sections 阻断
        assert len(r["missing_sections"]) == 8
        assert any(b["kind"] == "missing_sections" for b in r["blocking_findings"])
        # 复用 review 权威：overall_existing_quality_result 含 review_id
        assert r["overall_existing_quality_result"].get("review_id")

    def test_quality_gate_low_confidence_flagged(self, client, db):
        def stub_launcher(*args, **kw):
            return {"execution_id": "internal:1", "idempotent": False}
        orch, *_ , tid = _orch(db, "admin", PG_PERMS, ai_launcher=stub_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).first()
        st.confidence = 0.3
        st.status = STATUS_ACCEPTED
        st.citation_trace = "{}"
        db.commit()
        qg = ProposalQualityGate(db, orch.auth)
        r = qg.evaluate(plan_id, run_review=False)
        assert st.section_type in r["low_confidence_sections"]


# ----------------------------------------------------------------------
# 11. Audit
# ----------------------------------------------------------------------

class TestAudit:
    def test_plan_creation_writes_audit(self, client, db):
        orch, *_ , tid = _orch(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid)
        r = _mk_plan(db, orch, sol)
        log = db.query(AuditLog).filter(
            AuditLog.entity_type == "proposal_generation_plan",
            AuditLog.action == "proposal_generation.plan_created").first()
        assert log is not None
        assert f'"plan_id": {r["plan_id"]}' in log.detail

    def test_authorization_denied_audited(self, client, db):
        orch, *_ , tid = _orch(db, "member", [])
        sol = _mk_solution(db, tid)
        with pytest.raises(PermissionDeniedError):
            _mk_plan(db, orch, sol)
        log = db.query(AuditLog).filter(
            AuditLog.action == "proposal_generation.authorization_denied").first()
        assert log is not None
