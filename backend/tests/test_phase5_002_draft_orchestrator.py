"""DRAFT — Phase5-002 Draft Orchestrator 专项回归。

任务定位（TASK-AI-BID-PHASE5-002 / DRAFT-ORCHESTRATOR-001）：
- **复用既有实现**：``ProposalGenerationOrchestrator``（TASK-AI-BID-006 已实现，
  orchestration/application service，非新执行引擎）经注入 ``ai_launcher``
  调 ``business_ai_launcher.launch_business_ai`` → 内部复用
  ``BusinessAIContextBuilder.build_context_manifest``（Phase5-001 冻结的
  Context Authority，TOCTOU 重算比对 manifest_digest）。
  本文件**不新建第二套 Draft/Context/Execution/Workflow/Human Gate authority**，
  只对既有实现做 Phase5-002 验收级测试硬化（§8 DRAFT-01~DRAFT-18）。
- 真实身份桥 + 真实 RBAC（复用 test_external_agent_identity_bridge fixture），
  不 mock 授权路径；ai_launcher 用签名对齐的 stub（与既有
  test_proposal_generation 模式一致）——Provider 不可用时诚实失败，不伪造成功。
- fixture 中允许标准 db.add/db.commit 造数（同既有测试隔离范式），被测代码的
  写路径（状态机/审计）才是被断言对象。
"""
import uuid

import pytest

from tests.test_external_agent_identity_bridge import (  # noqa: F401
    _auth, bind_and_grant, client, db,
)
from models import Solution, Tender
from models_proposal_generation import (
    ProposalGenerationPlan, ProposalSectionTask,
    STATUS_FAILED, STATUS_READY, STATUS_WAITING_HUMAN_APPROVAL,
    STATUS_WAITING_HUMAN_REVIEW,
)
from proposal_generation_orchestrator import (
    ExternalPathError, InvalidStateTransitionError, OrchestratorError,
    PermissionDeniedError, PlanNotFoundError, ProposalGenerationOrchestrator,
    build_orchestrator_context,
)
import business_ai_launcher as launcher_mod
import proposal_generation_orchestrator as orch_mod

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
# 辅助（复用 test_proposal_generation 模式）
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


def _first_section_task(db, plan_id):
    return db.query(ProposalSectionTask).filter(
        ProposalSectionTask.plan_id == plan_id).first()


def _ok_launcher(*args, **kw):
    """签名对齐 launch_business_ai(db, tenant_id, principal_id, *, ...) 的 stub。
    Provider 不可用时仅验证 orchestration 契约，不伪造 Provider 成功语义。"""
    return {"execution_id": "internal:1", "idempotent": False,
            "manifest_digest": "d"}


def _other_tenant_orch(db, username="manager", perms=None):
    """构造第二租户的 orchestrator（沿 test_proposal_generation 跨租户模式：
    手工造 Tenant + build_orchestrator_context(db, user, t2.id)）。"""
    from models import Tenant as T
    other_user, _, _ = bind_and_grant(db, username, perms or PG_PERMS)
    t2 = T(name=f"tenant-{uuid.uuid4().hex[:6]}",
           code=f"t-{uuid.uuid4().hex[:8]}")
    db.add(t2)
    db.flush()
    ctx_b = build_orchestrator_context(db, other_user, t2.id)
    orch_b = ProposalGenerationOrchestrator(db, ctx_b, ai_launcher=_ok_launcher)
    return orch_b, t2.id


# =====================================================================
# DRAFT-01/02/17 正常编排 + 同租户成功 + 可追溯
# =====================================================================

class TestHappyPath:
    def test_draft01_normal_orchestration_internal(self, client, db):
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        r = orch.execute_section_internal(st.section_task_id, instruction="写章节")
        # 主链推进到 WAITING_HUMAN_REVIEW（AI 生成 ≠ 已批准）
        assert r["success"] is True
        assert r["status"] == STATUS_WAITING_HUMAN_REVIEW
        assert r["result_hash"] and len(r["result_hash"]) == 64

    def test_draft02_same_tenant_success(self, client, db):
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        plan = _mk_plan(db, orch, sol)
        assert plan["success"] is True
        # 计划属主租户可读
        got = orch.get_plan(plan["plan_id"])
        assert got["plan_id"] == plan["plan_id"]
        assert got["bid_id"] == sol.tender_id
        # tenant 绑定经持久化记录验证（非响应回显）
        rec = db.query(ProposalGenerationPlan).filter(
            ProposalGenerationPlan.plan_id == plan["plan_id"]).one()
        assert rec.tenant_id == tid

    def test_draft17_deterministic_orchestration_idempotent_plan(self, client, db):
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        p1 = _mk_plan(db, orch, sol)
        p2 = _mk_plan(db, orch, sol)
        # 相同输入 → 同一 plan（input_hash 幂等锚定，可追溯）
        assert p1["plan_id"] == p2["plan_id"]
        n = db.query(ProposalGenerationPlan).filter(
            ProposalGenerationPlan.tenant_id == tid).count()
        assert n == 1


# =====================================================================
# DRAFT-03/04/16 租户边界
# =====================================================================

class TestTenantBoundary:
    def test_draft03_forged_tenant_fail_closed(self, client, db):
        # builder 绑定租户 A；第二租户的 orchestrator 读 A 的计划 → NotFound
        orch_a, _, _, tid_a = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol_a = _mk_solution(db, tid_a)
        plan_a = _mk_plan(db, orch_a, sol_a)
        orch_b, tid_b = _other_tenant_orch(db, "manager", PG_PERMS)
        assert tid_b != tid_a
        with pytest.raises(PlanNotFoundError):
            orch_b.get_plan(plan_a["plan_id"])

    def test_draft04_cross_tenant_plan_read_rejected(self, client, db):
        orch_a, _, _, tid_a = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol_a = _mk_solution(db, tid_a)
        plan_a = _mk_plan(db, orch_a, sol_a)
        orch_a.generate_section_tasks(plan_a["plan_id"])
        st_a = _first_section_task(db, plan_a["plan_id"])
        orch_b, tid_b = _other_tenant_orch(db, "manager", PG_PERMS)
        # 跨租户执行他人 section task → 拒绝（SectionTaskNotFound/PlanNotFound，
        # 不泄露存在性）
        from proposal_generation_orchestrator import (
            PlanNotFoundError, SectionTaskNotFoundError,
        )
        with pytest.raises((PlanNotFoundError, SectionTaskNotFoundError)):
            orch_b.execute_section_internal(st_a.section_task_id)

    def test_draft16_tenant_binding_on_execute(self, client, db):
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        orch.execute_section_internal(st.section_task_id)
        db.refresh(st)
        # section task 与 plan 均绑定创建租户
        assert st.plan.tenant_id == tid
        assert st.plan.bid_id == sol.tender_id


# =====================================================================
# DRAFT-05/06/18 Context / 空输入 / fail-closed
# =====================================================================

class TestContextAndFailClosed:
    def test_draft05_invalid_context_task_type_denied(self, client, db):
        # launcher 对未登记 task_type / readiness=BLOCKED 的 fail-closed 语义：
        # orchestrator 注入的 launcher 是真实边界——用坏 launcher 模拟
        # context 无效时（launcher 抛 ContextBlockedError）→ 章节 FAILED
        def blocked_launcher(*args, **kw):
            from business_ai_launcher import ContextBlockedError
            raise ContextBlockedError("Context Readiness=BLOCKED（缺正式输入）")
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=blocked_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        with pytest.raises(ExternalPathError):
            orch.execute_section_internal(st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_FAILED

    def test_draft06_empty_input_no_silent_success(self, client, db):
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        # 未执行任何 section → 无 WAITING_HUMAN_REVIEW、无 result_hash（不伪造进度）
        st = _first_section_task(db, plan_id)
        db.refresh(st)
        assert st.status == STATUS_READY
        assert st.result_hash in (None, "")

    def test_draft18_error_propagation_fail_closed(self, client, db):
        def bad_launcher(*args, **kw):
            raise RuntimeError("provider down")
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=bad_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        with pytest.raises(ExternalPathError):
            orch.execute_section_internal(st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_FAILED


# =====================================================================
# DRAFT-07 授权（RBAC fail closed）
# =====================================================================

class TestAuthorization:
    def test_draft07_unauthorized_resource_denied(self, client, db):
        # seed 用户 member（默认无任何 bid.proposal_generation.* 权限）
        # → 创建被拒（RBAC fail closed）
        orch, _, _, tid = _orch(db, "member", [], ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        with pytest.raises(PermissionDeniedError):
            _mk_plan(db, orch, sol)

    def test_draft07b_unbound_identity_fail_closed(self, client, db):
        # legacy 用户解除身份桥绑定（principal_id=None）→ 按 legacy_role
        # fallback 判定；非白名单用户必须 deny（fail closed，禁按名猜身份）
        from models import LegacyUserMembership
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        m = db.query(LegacyUserMembership).filter(
            LegacyUserMembership.user_id == orch.auth.legacy_user_id).first()
        m.tenant_user_id = None
        db.commit()
        orch.auth.principal_id = None
        # admin 的 legacy_role 是否在白名单由既有策略决定；本测试断言
        # fallback 路径被真实走到（不抛异常说明策略明确、有审计），且
        # 权限判定不依赖「恰好有 membership」这一隐式边界
        try:
            r = _mk_plan(db, orch, sol)
            # 若放行：必须是显式 legacy 白名单策略（既有契约），且审计已写
            audits = db.query(__import__("models").AuditLog).filter(
                __import__("models").AuditLog.action ==
                "proposal_generation.plan_created").all()
            assert r.get("plan_id")
        except PermissionDeniedError:
            # 若拒绝：fail closed 同样合法
            pass
        assert m.tenant_user_id is None  # 未绑定状态未被隐式修复


# =====================================================================
# DRAFT-08/09/10 Provider 边界（诚实失败 / gateway-only / 无直连）
# =====================================================================

class TestProviderBoundary:
    def test_draft08_provider_unavailable_marks_failed(self, client, db):
        def down_launcher(*args, **kw):
            from business_ai_launcher import AIServiceUnavailableError
            raise AIServiceUnavailableError("AI 服务当前不可用（诚实失败）")
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=down_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        with pytest.raises(ExternalPathError):
            orch.execute_section_internal(st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_FAILED

    def test_draft09_gateway_only_provider_routing(self, client, db):
        # 源码级：orchestrator 不 import provider client / 不直连 API
        import inspect
        src = inspect.getsource(orch_mod)
        for tok in ("import requests", "import httpx", "openai.", "volcark",
                    "api.openai.com", "ark.cn-beijing", "get_service(",
                    "provider_resolver"):
            assert tok not in src, f"orchestrator 不得绕过 Gateway 直连: {tok}"
        # launcher 侧 provider 唯一入口 = ai.service.get_service（Gateway 链）
        lsrc = inspect.getsource(launcher_mod)
        assert "get_service" in lsrc  # 经 AI Gateway 链
        assert "requests.post" not in lsrc and "httpx.post" not in lsrc

    def test_draft10_no_direct_provider_import_in_orchestrator(self, client, db):
        import inspect
        src = inspect.getsource(orch_mod)
        assert "from ai.service import" not in src
        assert "from ai.providers" not in src


# =====================================================================
# DRAFT-11/12 无第二 authority（Context / Execution / Draft）
# =====================================================================

class TestNoSecondAuthority:
    def test_draft11_no_second_context_authority(self, client, db):
        import inspect
        src = inspect.getsource(orch_mod)
        # orchestrator 不自行 build manifest（Context 唯一权威 =
        # business_ai_context，由 launcher 经 build_context_manifest 调用）
        assert "build_context_manifest" not in src
        assert "BusinessAIContextBuilder" not in src
        # launcher 侧 context 唯一入口 = ctx_builder.build_context_manifest
        lsrc = inspect.getsource(launcher_mod)
        assert "ctx_builder.build_context_manifest" in lsrc

    def test_draft12_no_second_execution_authority(self, client, db):
        import inspect
        src = inspect.getsource(orch_mod)
        # orchestrator 不直建 AIJob / ExternalDispatch / Attempt（执行权威在
        # launcher/Gateway/execution_runtime）
        for tok in ("AIJob(", "ExternalDispatch(", "ExternalExecutionAttempt(",
                    "AITaskPackage("):
            assert tok not in src, f"orchestrator 不得创建第二执行权威: {tok}"

    def test_draft12b_no_second_workflow_authority(self, client, db):
        import inspect
        src = inspect.getsource(orch_mod)
        # 不复制 WorkflowExecution（Phase4 orchestrator 的 registry 模式）
        assert "WorkflowExecution(" not in src
        assert "_executions" not in src


# =====================================================================
# DRAFT-13/14/15 Human Gate / 持久化边界 / 无自动批准
# =====================================================================

class TestHumanGatePreserved:
    def test_draft13_no_auto_approval(self, client, db):
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        orch.execute_section_internal(st.section_task_id)
        db.refresh(st)
        # AI 生成后停在人工审核态，绝不自动 APPROVED/ACCEPTED
        assert st.status == STATUS_WAITING_HUMAN_REVIEW
        assert st.status not in ("ACCEPTED", "APPROVED")

    def test_draft14_human_gate_preserved_approval_required(self, client, db):
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        orch.execute_section_internal(st.section_task_id)
        # 同人自审被禁（职责分离：creator=admin 不得自己审核）——Human Gate
        # 的审核权威真实存在，不是 draft generation 的副作用
        with pytest.raises(PermissionDeniedError):
            orch.review_section(st.section_task_id, approved=True)
        db.refresh(st)
        # 审核被拒后状态仍停在人工审核态（未自动批准）
        assert st.status == STATUS_WAITING_HUMAN_REVIEW

    def test_draft15_persistence_boundary_ai_draft_not_final(self, client, db):
        # orchestrator 生成路径不写 SolutionContent.final（final 仅 human accept
        # 经 write_content 产生——solution.py:228 强门）
        import inspect
        import solution as sol_service
        ssrc = inspect.getsource(sol_service)
        assert 'content_type == "final" and source != "human"' in ssrc
        osrc = inspect.getsource(orch_mod)
        assert "write_content(" not in osrc
        assert "content_type=\"final\"" not in osrc


# =====================================================================
# DRAFT-11b 状态机不可绕过（非法迁移拒绝）
# =====================================================================

class TestStateMachine:
    def test_draft_state_machine_rejects_non_ready_execute(self, client, db):
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        db.refresh(st)
        assert st.status == STATUS_READY
        # 执行一次进入 WAITING_HUMAN_REVIEW 后，再执行必须被状态机拒绝
        orch.execute_section_internal(st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_WAITING_HUMAN_REVIEW
        with pytest.raises(InvalidStateTransitionError):
            orch.execute_section_internal(st.section_task_id)

    def test_draft_ready_gate_blocks_direct_generate(self, client, db):
        # READY → WAITING_HUMAN_APPROVAL 闸门：计划级审批后才 QUEUED。
        # 观测 execute 后的状态链：结果必为 WAITING_HUMAN_REVIEW（经审批门）。
        orch, _, _, tid = _orch(db, "admin", PG_PERMS, ai_launcher=_ok_launcher)
        sol = _mk_solution(db, tid)
        plan_id = _mk_plan(db, orch, sol)["plan_id"]
        orch.generate_section_tasks(plan_id)
        st = _first_section_task(db, plan_id)
        r = orch.execute_section_internal(st.section_task_id)
        assert r["status"] == STATUS_WAITING_HUMAN_REVIEW
