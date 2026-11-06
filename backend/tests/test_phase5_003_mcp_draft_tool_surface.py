"""Phase5-003 — MCP 投标方案编制工具面专项测试（MCP-01 ~ MCP-24）。

任务定位（TASK-AI-BID-PHASE5-003 / MCP-DRAFT-TOOL-SURFACE-001）：
- 在冻结基线上为投标方案编制工作流建立**受治理 MCP 工具入口**：
  授权客户端经既有 MCP 执行路径（mcp_transport → mcp_tools.dispatch）调用
  Phase5-002 ``ProposalGenerationOrchestrator``（唯一编排权威）并查询真实状态。
- **零新增业务权威**：不新建第二套 Context/Draft/Execution/Workflow/Proposal
  authority；Context 复用 Phase5-001 BusinessAIContextBuilder；内部生成经
  business_ai_launcher（AI Gateway 唯一入口）；Human Gate 不绕过
  （创建/生成 draft ≠ APPROVED，工具面不含 approve/review/assemble）。

测试纪律（对应任务书 §8）：
- **不 mock 授权路径 / tenant resolution**：一律真实身份桥（显式
  LegacyUserMembership.tenant_user_id 绑定）+ 真实 rbac.has_permission；
  禁 assert True / skip / xfail / mock 绕过 Human Gate / 伪造 Provider 成功。
- 唯一被替换的外部边界是 ``business_ai_launcher.launch_business_ai``
  （签名对齐 stub，与 Phase5-002 测试同范式）与 ``ai.service.get_service``
  （模拟 Provider 不可用）；两者均为**诚实失败**语义，不伪造成功。
- fixture 允许标准 db.add/db.commit 造数（同既有隔离范式）；被测代码的
  写路径（状态机/审计/租户绑定）才是被断言对象。
"""
from __future__ import annotations

import inspect
import uuid

import pytest

from tests.test_external_agent_identity_bridge import (  # noqa: F401
    _auth, bind_and_grant, client, db,
)
import business_ai_context as ctx_mod
import business_ai_launcher as launcher_mod
import mcp_tools as mcp
import mcp_transport as mcp_t
import proposal_generation_orchestrator as orch_mod
import rbac as rbac_service
import tenant as tenant_service
import task_package as tp_service
from auth import hash_password
from models import (
    AIJob, AuditLog, ExternalDispatch, ExternalExecutionAttempt,
    LegacyUserMembership, Membership, Organization, Solution, SolutionContent,
    TenantUser, Tender, User,
)
from models_proposal_generation import (
    ProposalGenerationPlan, ProposalSectionTask,
    STATUS_FAILED, STATUS_READY, STATUS_WAITING_HUMAN_REVIEW,
)
from mcp_tools import MCPAuthContext, MCPAuthError, MCPError, MCPTools

PG_PERMS = [
    "bid.proposal_generation.read",
    "bid.proposal_generation.create",
    "bid.proposal_generation.execute",
    "bid.proposal_generation.review",
    "bid.proposal_generation.assemble",
    "bid.proposal_generation.quality",
    "bid.proposal_generation.admin",
]

DRAFT_TOOLS = [
    "create_proposal_draft_plan",
    "generate_proposal_draft_sections",
    "execute_proposal_draft_section",
    "get_proposal_draft_plan",
    "get_proposal_draft_section",
    "get_proposal_draft_status",
]

# MCP-18：指令留痕标记（不含 ContextBuilder 违禁 token，可安全通过指令边界）
INSTRUCTION_MARKER = "MCP18-directive-trace-marker-7f3a9c"


# ----------------------------------------------------------------------
# 辅助（造数 / 身份链 / 探针）
# ----------------------------------------------------------------------

def _pg_user(db, username="admin", perms=PG_PERMS):
    """租户 1 已绑定 + 已授权 principal（真实身份桥 + 真实 RBAC）。"""
    return bind_and_grant(db, username, perms)


def _mcp_tools(db, tenant_id, user_id, *, task_id=None, bid_id=None):
    if task_id is None:
        if bid_id is None:
            tender = db.query(Tender).filter_by(tenant_id=tenant_id).first()
            bid_id = tender.id if tender is not None else _mk_solution(
                db, tenant_id).tender_id
        package = tp_service.create_task_package(
            db, tenant_id, objective="offline proposal draft",
            allowed_context={"proposal_draft": {"bid_id": bid_id}})
        task_id = package.task_id
    return MCPTools(db, MCPAuthContext(
        tenant_id=tenant_id, user_id=user_id, task_id=task_id))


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


def _ok_launcher(*args, **kw):
    """签名对齐 launch_business_ai(db, tenant_id, principal_id, *, ...) 的 stub。

    Provider 不可用时仅验证 orchestration 契约，不伪造 Provider 成功语义
    （与 Phase5-002 test_phase5_002_draft_orchestrator 同范式）。
    """
    return {"execution_id": "internal:1", "idempotent": False,
            "manifest_digest": "d"}


def _patch_launcher(monkeypatch, fn):
    """替换 launcher 边界（_draft_orchestrator 方法内 lazy import → 调用时取最新属性）。"""
    monkeypatch.setattr(launcher_mod, "launch_business_ai", fn)


def _spy(monkeypatch, module, attr):
    """call-through 探针：记录调用参数并交还真实实现（非 mock 替换）。"""
    calls = []
    original = getattr(module, attr)

    def wrapper(*a, **kw):
        calls.append({"args": a, "kwargs": kw})
        return original(*a, **kw)

    monkeypatch.setattr(module, attr, wrapper)
    return calls


class _UnavailableService:
    """Provider 不可用桩：is_available=False；任何 generate 调用即失败（禁真实外呼）。"""

    def is_available(self, capability):
        return False

    def generate(self, *a, **kw):
        raise AssertionError("Provider 不可用时不得发起真实生成调用")


def _bind_principal(db, tenant_id, perms):
    """在指定租户构造完整身份链（User → Membership → TenantUser → 显式桥绑定 + RBAC）。

    与 identity_binding 服务同一构造语义（显式绑定，绝不按名/数字猜测），
    用于跨租户场景：tenant 2 的 principal 请求 tenant 1 资源必须 fail closed。
    """
    rbac_service.ensure_system_rbac(db)
    uname = f"u_{uuid.uuid4().hex[:8]}"
    user = User(username=uname, name=uname, role="member",
                password_hash=hash_password("123456"))
    db.add(user)
    db.flush()
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant_id))
    db.flush()
    tu = TenantUser(tenant_id=tenant_id, username=f"{uname}#t{tenant_id}",
                    name=uname, password_hash=hash_password("123456"),
                    status="active")
    db.add(tu)
    db.flush()
    membership = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == user.id,
        LegacyUserMembership.tenant_id == tenant_id).first()
    membership.tenant_user_id = tu.id
    membership.bridge_bound_at = "2026-01-01 00:00"
    membership.bridge_bound_by = user.id
    db.flush()
    if perms:
        org = db.query(Organization).filter(
            Organization.tenant_id == tenant_id).first()
        if org is None:
            org = Organization(tenant_id=tenant_id, code=f"org-{tenant_id}",
                               name=f"组织{tenant_id}")
            db.add(org)
            db.flush()
        role_code = f"r-{uuid.uuid4().hex[:8]}"
        role = rbac_service.create_role(db, tenant_id, role_code, "操作员")
        for perm in perms:
            rbac_service.assign_permission_to_role(db, role.id, perm)
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=tu.id, role_code=role_code))
    db.commit()
    return user, tu, tenant_id


def _new_tenant(db):
    t = tenant_service.create_tenant(db, f"t-{uuid.uuid4().hex[:8]}",
                                     f"租户{uuid.uuid4().hex[:6]}")
    db.commit()
    return t


def _mcp_tools_source():
    return inspect.getsource(mcp)


def _draft_denied_rows(db):
    return db.query(AuditLog).filter(
        AuditLog.action.like("mcp.proposal_draft.%")).all()


def _plan_row(db, plan_id):
    return db.query(ProposalGenerationPlan).filter(
        ProposalGenerationPlan.plan_id == plan_id).first()


def _setup_ready_plan(db, tools, tenant_id):
    """经 MCP 工具创建计划并展开章节，返回 (plan_id, 首个 internal 章节)。"""
    sol = _mk_solution(db, tenant_id)
    plan = tools.create_proposal_draft_plan(
        bid_id=sol.tender_id, solution_id=sol.id,
        source_document_refs=[{"source_type": "bid_tender",
                               "source_id": sol.tender_id}])
    plan_id = plan["plan_id"]
    tools.generate_proposal_draft_sections(plan_id)
    st = db.query(ProposalSectionTask).filter(
        ProposalSectionTask.plan_id == plan_id,
        ProposalSectionTask.execution_mode == "internal").first()
    return plan_id, st


# =====================================================================
# MCP-01 工具注册（TOOLS / TOOL_PERMISSIONS / 方法 / tools/list）
# =====================================================================

class TestMCP01Registration:

    def test_registered_in_all_layers(self):
        for name in DRAFT_TOOLS:
            assert name in mcp_t.TOOLS, name
            assert name in mcp.TOOL_PERMISSIONS, name
            assert callable(getattr(MCPTools, name, None)), name

    def test_tools_list_exposes_draft_tools(self, db):
        srv = mcp_t.McpServer(db, auth_provider=lambda cred: (1, 1, None))
        resp = srv.handle_request({"jsonrpc": "2.0", "id": 1,
                                   "method": "tools/list"})
        names = {t["name"] for t in resp["result"]["tools"]}
        for name in DRAFT_TOOLS:
            assert name in names
        # 追加式注册不破坏既有条目（零回归）
        for legacy in ("get_task_package", "claim_dispatch",
                       "deposit_dispatch_knowledge"):
            assert legacy in names

    def test_permissions_map_to_registered_codes(self):
        """权限码必须已登记于 rbac 目录（无新增权限点 → 无 migration）。"""
        from rbac import SYSTEM_PERMISSIONS
        for name in DRAFT_TOOLS:
            assert mcp.TOOL_PERMISSIONS[name] in SYSTEM_PERMISSIONS


# =====================================================================
# MCP-02 合法调用（完整 happy path）
# =====================================================================

class TestMCP02LegitimateCall:

    def test_full_flow_create_generate_execute(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        user, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)

        plan = tools.create_proposal_draft_plan(
            bid_id=sol.tender_id, solution_id=sol.id,
            knowledge_asset_refs=[{"asset_type": "BidCase", "asset_id": 1}])
        assert plan["success"] is True
        plan_id = plan["plan_id"]
        row = _plan_row(db, plan_id)
        assert row.tenant_id == tid
        assert row.created_by == user.id  # NOT NULL 经显式桥绑定满足
        assert row.status == "PENDING"

        gen = tools.generate_proposal_draft_sections(plan_id)
        assert gen["success"] is True
        assert len(gen["created"]) == 8
        assert gen["plan_status"] == STATUS_READY

        got = tools.get_proposal_draft_plan(plan_id)
        assert got["plan_id"] == plan_id
        assert len(got["sections"]) == 8

        st = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id,
            ProposalSectionTask.execution_mode == "internal").first()
        sec = tools.get_proposal_draft_section(st.section_task_id)
        assert sec["section_task_id"] == st.section_task_id
        assert sec["status"] == STATUS_READY

        out = tools.execute_proposal_draft_section(
            st.section_task_id, instruction="生成技术方案章节正文")
        assert out["success"] is True
        assert out["status"] == STATUS_WAITING_HUMAN_REVIEW
        assert out["result_hash"] and len(out["result_hash"]) == 64

        status = tools.get_proposal_draft_status(plan_id)
        assert status["aggregate"] == "IN_PROGRESS"
        assert status["sections"] == 8


# =====================================================================
# MCP-03 参数校验（畸形输入 fail closed，绝不静默成功）
# =====================================================================

class TestMCP03ParameterValidation:

    def test_missing_required_param_fails_closed(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        with pytest.raises(MCPError):
            tools.create_proposal_draft_plan()  # 缺 bid_id
        assert db.query(ProposalGenerationPlan).count() == 0

    def test_client_supplied_tenant_param_never_honored(self, client, db,
                                                        monkeypatch):
        """调用参数中的 tenant_id 不是授权来源：未知参数 → TypeError 拒绝。"""
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)
        with pytest.raises(TypeError):
            tools.create_proposal_draft_plan(bid_id=sol.tender_id,
                                             tenant_id=999)
        rows = db.query(ProposalGenerationPlan).all()
        assert all(r.tenant_id == tid for r in rows)
        assert db.query(ProposalGenerationPlan).filter(
            ProposalGenerationPlan.tenant_id == 999).count() == 0

    def test_malformed_section_plan_fails_closed(self, client, db, monkeypatch):
        """畸形 section_plan 在入口即 fail closed（禁静默建任务）。"""
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)
        with pytest.raises(MCPError):
            tools.create_proposal_draft_plan(bid_id=sol.tender_id,
                                             section_plan="not-a-list")
        assert db.query(ProposalSectionTask).count() == 0
        assert db.query(ProposalGenerationPlan).count() == 0
        denied = _draft_denied_rows(db)
        assert any("param_invalid" in (a.detail or "") for a in denied)


# =====================================================================
# MCP-04 服务端 tenant 绑定
# =====================================================================

class TestMCP04ServerTenantBinding:

    def test_plan_bound_to_server_tenant(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)
        plan = tools.create_proposal_draft_plan(bid_id=sol.tender_id,
                                                solution_id=sol.id)
        row = _plan_row(db, plan["plan_id"])
        assert row.tenant_id == tid
        # 章节任务同样落服务端租户
        tools.generate_proposal_draft_sections(plan["plan_id"])
        for st in db.query(ProposalSectionTask).all():
            assert st.tenant_id == tid


# =====================================================================
# MCP-05 伪造身份（forged）
# =====================================================================

class TestMCP05ForgedIdentity:

    def test_principal_from_other_tenant_rejected(self, client, db):
        """tenant 1 授权上下文 + tenant 2 的 principal → 拒绝（纵深防御）。

        实证：has_permission 按 TenantUser 主键 + 授权租户查询，跨租户
        principal 的权限集为空 → RBAC 层即拒（_draft_principal 的租户
        一致性校验为更内层防御，双保险均 fail closed）。
        """
        _, tu1, tid1 = _pg_user(db)
        t2 = _new_tenant(db)
        _, tu2, tid2 = _bind_principal(db, t2.id, PG_PERMS)
        with pytest.raises(MCPAuthError):
            _mcp_tools(db, tid1, tu2.id)  # 服务端 tenant=1，principal 属 2
        # 他租户 principal 无法以任何形式读取本租户数据
        assert db.query(ProposalGenerationPlan).filter(
            ProposalGenerationPlan.tenant_id == tid2).count() == 0

    def test_transport_client_declared_tenant_ignored(self, client, db,
                                                      monkeypatch):
        """transport 层客户端自声明 tenant_id 不改变服务端身份。"""
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        sol = _mk_solution(db, tid)
        srv = mcp_t.McpServer(db, auth_provider=lambda cred: (
            tid, tu.id, "server-task-not-authorized"))
        resp = srv.handle_request({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "create_proposal_draft_plan",
                       "arguments": {"bid_id": sol.tender_id,
                                     "solution_id": sol.id,
                                     "tenant_id": 999},
                       "_meta": {"credential": {"tenant_id": "999"}}}})
        # 额外 tenant 参数 → TypeError → INTERNAL_ERROR（绝不按伪造租户落库）
        assert "error" in resp
        assert db.query(ProposalGenerationPlan).filter(
            ProposalGenerationPlan.tenant_id == 999).count() == 0


def _capture(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001  仅测试辅助取错误文案
        return exc
    raise AssertionError("expected failure")


# =====================================================================
# MCP-06 跨租户隔离
# =====================================================================

class TestMCP06CrossTenant:

    def test_other_tenant_principal_cannot_read_plan(self, client, db,
                                                    monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu1, tid1 = _pg_user(db)
        sol = _mk_solution(db, tid1)
        plan_id, _st = _setup_ready_plan(db, _mcp_tools(db, tid1, tu1.id), tid1)
        t2 = _new_tenant(db)
        _, tu2, tid2 = _bind_principal(db, t2.id, PG_PERMS)
        tools_b = _mcp_tools(db, tid2, tu2.id)
        with pytest.raises(MCPError):
            tools_b.get_proposal_draft_plan(plan_id)
        with pytest.raises(MCPError):
            tools_b.get_proposal_draft_status(plan_id)

    def test_other_tenant_principal_cannot_execute_section(self, client, db,
                                                           monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu1, tid1 = _pg_user(db)
        plan_id, st = _setup_ready_plan(db, _mcp_tools(db, tid1, tu1.id), tid1)
        t2 = _new_tenant(db)
        _, tu2, tid2 = _bind_principal(db, t2.id, PG_PERMS)
        with pytest.raises(MCPError):
            _mcp_tools(db, tid2, tu2.id).execute_proposal_draft_section(
                st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_READY  # 未被跨租户推进


# =====================================================================
# MCP-07 RBAC 缺失
# =====================================================================

class TestMCP07RbacMissing:

    def test_no_permission_denied_and_audited(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu1, tid1 = _pg_user(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid1)
        plan_id, _st = _setup_ready_plan(db, _mcp_tools(db, tid1, tu1.id), tid1)
        # 同租户另一 principal：已绑定但无任何 proposal 权限
        _, tu_np, tid_np = _pg_user(db, "member", perms=[])
        tools_np = _mcp_tools(db, tid_np, tu_np.id)
        with pytest.raises(MCPAuthError):
            tools_np.get_proposal_draft_plan(plan_id)
        with pytest.raises(MCPAuthError):
            tools_np.create_proposal_draft_plan(bid_id=sol.tender_id)
        denied = _draft_denied_rows(db)
        assert any("rbac_denied" in (a.detail or "") for a in denied)

    def test_execute_permission_independent_from_create(self, client, db,
                                                       monkeypatch):
        """read/create 权限不蕴含 execute（最小权限，禁隐式放行）。"""
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu1, tid1 = _pg_user(db, "admin", PG_PERMS)
        plan_id, st = _setup_ready_plan(db, _mcp_tools(db, tid1, tu1.id), tid1)
        _, tu_ro, tid_ro = _pg_user(
            db, "manager", perms=["bid.proposal_generation.read",
                                  "bid.proposal_generation.create"])
        with pytest.raises(MCPAuthError):
            _mcp_tools(db, tid_ro, tu_ro.id).execute_proposal_draft_section(
                st.section_task_id)


# =====================================================================
# MCP-08 未认证
# =====================================================================

class TestMCP08Unauthenticated:

    def test_missing_tenant_context_rejected(self, client, db):
        with pytest.raises(MCPAuthError):
            MCPTools(db, MCPAuthContext(tenant_id=None, user_id=None))

    def test_missing_principal_rejected(self, client, db):
        """缺失身份主体不退化匿名授权。"""
        _, _, tid = _pg_user(db)
        with pytest.raises(MCPAuthError):
            MCPTools(db, MCPAuthContext(tenant_id=tid, user_id=None))

    def test_transport_unauthenticated(self, client, db):
        srv = mcp_t.McpServer(db, auth_provider=lambda cred: None)
        resp = srv.handle_request({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "get_proposal_draft_plan",
                       "arguments": {"plan_id": 1}}})
        assert resp["error"]["code"] == -32001

    def test_unbound_principal_fails_closed(self, client, db):
        """有 RBAC 权限但无显式 legacy 桥绑定 → fail closed（不建 Membership）。"""
        t = _new_tenant(db)
        _user, tu, tid = _bind_principal(db, t.id, PG_PERMS)
        m = db.query(LegacyUserMembership).filter(
            LegacyUserMembership.tenant_user_id == tu.id).first()
        m.tenant_user_id = None
        db.commit()
        with pytest.raises(MCPAuthError):
            _mcp_tools(db, tid, tu.id)
        # 未静默补建桥绑定
        assert db.query(LegacyUserMembership).filter(
            LegacyUserMembership.tenant_user_id == tu.id).count() == 0


# =====================================================================
# MCP-09 资源不存在
# =====================================================================

class TestMCP09ResourceNotFound:

    def test_missing_plan_and_section(self, client, db):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        with pytest.raises(MCPError):
            tools.get_proposal_draft_plan(999999)
        with pytest.raises(MCPError):
            tools.get_proposal_draft_section(999999)
        with pytest.raises(MCPError):
            tools.get_proposal_draft_status(999999)


# =====================================================================
# MCP-10 Orchestrator 复用（唯一编排权威）
# =====================================================================

class TestMCP10OrchestratorReuse:

    def test_mcp_tool_delegates_to_phase5_002_orchestrator(
            self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)
        calls = _spy(monkeypatch, orch_mod.ProposalGenerationOrchestrator,
                     "create_plan")
        out = tools.create_proposal_draft_plan(bid_id=sol.tender_id,
                                               solution_id=sol.id)
        assert len(calls) == 1
        assert calls[0]["kwargs"]["bid_id"] == sol.tender_id
        assert out["plan_id"] and out["success"] is True

    def test_no_duplicate_orchestration_write_in_mcp_layer(self):
        src = _mcp_tools_source()
        assert "ProposalGenerationOrchestrator" in src  # 复用既有编排器
        assert "class ProposalGenerationOrchestrator" not in src  # 不重定义
        assert "db.add(ProposalGenerationPlan)" not in src  # 不直写编排表
        assert "db.add(ProposalSectionTask)" not in src


# =====================================================================
# MCP-11 ContextBuilder 复用（Phase5-001 冻结 Context Authority）
# =====================================================================

class TestMCP11ContextBuilderReuse:

    def test_real_launcher_reuses_frozen_context_builder(
            self, client, db, monkeypatch):
        """真实 launcher 路径：Context Manifest 必须由 Phase5-001
        BusinessAIContextBuilder 服务端重算（探针 call-through 取证）。"""
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        plan_id, st = _setup_ready_plan(db, tools, tid)
        monkeypatch.setattr(launcher_mod, "get_service",
                            lambda: _UnavailableService())
        manifest_calls = _spy(monkeypatch, ctx_mod, "build_context_manifest")
        with pytest.raises(MCPError):
            tools.execute_proposal_draft_section(
                st.section_task_id, instruction="生成技术方案章节正文")
        assert manifest_calls, "必须复用 BusinessAIContextBuilder（禁第二套）"
        assert manifest_calls[0]["args"][2] == "solution.generate_section"
        # 服务端授权上下文决定租户（非客户端参数）
        assert manifest_calls[0]["args"][1] == tid

    def test_mcp_layer_does_not_build_second_context(self):
        src = _mcp_tools_source()
        assert "business_ai_context" not in src
        assert "build_context_manifest" not in src
        assert "manifest_digest" not in src


# =====================================================================
# MCP-12 Gateway-only（Provider 唯一经 AI Gateway）
# =====================================================================

class TestMCP12GatewayOnly:

    def test_internal_execution_goes_through_real_launcher(
            self, client, db, monkeypatch):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        _plan_id, st = _setup_ready_plan(db, tools, tid)
        monkeypatch.setattr(launcher_mod, "get_service",
                            lambda: _UnavailableService())
        launcher_calls = _spy(monkeypatch, launcher_mod,
                              "launch_business_ai")
        with pytest.raises(MCPError):
            tools.execute_proposal_draft_section(st.section_task_id)
        assert launcher_calls, "内部生成必须经 business_ai_launcher"
        kw = launcher_calls[0]["kwargs"]
        assert kw["task_type"] == "solution.generate_section"
        assert kw["execution_mode"] == "PLATFORM_AI"
        # 租户/principal 来自服务端授权上下文（非客户端参数）
        assert launcher_calls[0]["args"][1] == tid

    def test_no_provider_sdk_or_key_access_in_mcp_layer(self):
        src = _mcp_tools_source()
        for banned in ("openai", "anthropic", "volcengine", "ark.cn-beijing",
                       "from ai.", "API_KEY", "api_key", "get_service"):
            assert banned not in src, banned


# =====================================================================
# MCP-13 Provider 不可用（诚实失败，不伪造成功）
# =====================================================================

class TestMCP13ProviderUnavailable:

    def test_unavailable_provider_marks_failed_and_propagates(
            self, client, db, monkeypatch):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        _plan_id, st = _setup_ready_plan(db, tools, tid)

        def _unavailable(*a, **kw):
            raise launcher_mod.AIUnavailableError(
                "PLATFORM_AI capability 'module_rewrite' 当前不可用"
                "（未配置 / 无路由 / 无密钥）")

        _patch_launcher(monkeypatch, _unavailable)
        with pytest.raises(MCPError) as ei:
            tools.execute_proposal_draft_section(st.section_task_id)
        assert "不可用" in str(ei.value)  # 真实错误语义保留
        db.refresh(st)
        assert st.status == STATUS_FAILED
        denied = _draft_denied_rows(db)
        assert any("external_path_failed" in (a.detail or "")
                   for a in denied)

    def test_no_fake_success_on_provider_failure(self, client, db,
                                                 monkeypatch):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        _plan_id, st = _setup_ready_plan(db, tools, tid)

        def _boom(*a, **kw):
            raise RuntimeError("provider exploded")

        _patch_launcher(monkeypatch, _boom)
        with pytest.raises(MCPError):
            tools.execute_proposal_draft_section(st.section_task_id)
        db.refresh(st)
        assert st.status == STATUS_FAILED
        assert st.result_hash is None  # 无结果锚定 → 不可能被当作成功


# =====================================================================
# MCP-14 幂等
# =====================================================================

class TestMCP14Idempotency:

    def test_create_plan_idempotent(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)
        first = tools.create_proposal_draft_plan(bid_id=sol.tender_id,
                                                 solution_id=sol.id)
        second = tools.create_proposal_draft_plan(bid_id=sol.tender_id,
                                                  solution_id=sol.id)
        assert first["idempotent"] is False
        assert second["idempotent"] is True
        assert second["plan_id"] == first["plan_id"]
        assert db.query(ProposalGenerationPlan).count() == 1

    def test_generate_sections_idempotent(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        plan_id, _st = _setup_ready_plan(db, tools, tid)
        again = tools.generate_proposal_draft_sections(plan_id)
        assert again["created"] == []
        assert len(again["existing"]) == 8
        assert db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).count() == 8


# =====================================================================
# MCP-15 状态查询（真实状态，非副本）
# =====================================================================

class TestMCP15StatusQuery:

    def test_status_reflects_real_section_states(self, client, db,
                                                 monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        plan_id, st = _setup_ready_plan(db, tools, tid)
        out = tools.execute_proposal_draft_section(st.section_task_id)
        assert out["status"] == STATUS_WAITING_HUMAN_REVIEW
        # 查询反映真实落库状态（含 reviewed/validation 字段）
        sec = tools.get_proposal_draft_section(st.section_task_id)
        assert sec["status"] == STATUS_WAITING_HUMAN_REVIEW
        assert sec["result_hash"] == out["result_hash"]
        agg = tools.get_proposal_draft_status(plan_id)
        assert agg["status_counts"][STATUS_WAITING_HUMAN_REVIEW] == 1
        assert agg["aggregate"] == "IN_PROGRESS"  # 未静默标记整体成功

    def test_partial_failure_not_silenced(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        plan_id, st = _setup_ready_plan(db, tools, tid)
        tools.execute_proposal_draft_section(st.section_task_id)
        # 直接把另一章节置为 FAILED（模拟部分失败），聚合必须如实反映
        other = db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id,
            ProposalSectionTask.section_task_id != st.section_task_id).first()
        other.status = STATUS_FAILED
        db.commit()
        agg = tools.get_proposal_draft_status(plan_id)
        assert agg["failed"] == 1
        assert agg["aggregate"] == "PARTIAL_FAILURE"


# =====================================================================
# MCP-16 越权查询
# =====================================================================

class TestMCP16UnauthorizedQuery:

    def test_cross_tenant_section_query_denied(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu1, tid1 = _pg_user(db)
        plan_id, st = _setup_ready_plan(db, _mcp_tools(db, tid1, tu1.id), tid1)
        t2 = _new_tenant(db)
        _, tu2, tid2 = _bind_principal(db, t2.id, PG_PERMS)
        with pytest.raises(MCPError):
            _mcp_tools(db, tid2, tu2.id).get_proposal_draft_section(
                st.section_task_id)
        denied = _draft_denied_rows(db)
        assert any("not_found" in (a.detail or "") for a in denied)

    def test_error_does_not_leak_cross_tenant_data(self, client, db,
                                                   monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu1, tid1 = _pg_user(db)
        plan_id, _st = _setup_ready_plan(db, _mcp_tools(db, tid1, tu1.id), tid1)
        t2 = _new_tenant(db)
        _, tu2, tid2 = _bind_principal(db, t2.id, PG_PERMS)
        exc = _capture(lambda: _mcp_tools(
            db, tid2, tu2.id).get_proposal_draft_plan(plan_id))
        text = str(exc)
        # 错误不回显他租户资源内容（仅否认存在性）
        for field in ("section_plan", "citation_trace", "knowledge_asset_refs",
                      "source_document_refs", "content_hash"):
            assert field not in text


# =====================================================================
# MCP-17 审计（拒绝必留痕）
# =====================================================================

class TestMCP17Audit:

    def test_denial_paths_audited_with_stable_codes(self, client, db,
                                                    monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu1, tid1 = _pg_user(db, "admin", PG_PERMS)
        sol = _mk_solution(db, tid1)
        tools_ok = _mcp_tools(db, tid1, tu1.id)
        plan_id, _st = _setup_ready_plan(db, tools_ok, tid1)
        # 同租户另一 principal：已绑定但无任何 proposal 权限
        _, tu_np, tid_np = _pg_user(db, "member", perms=[])
        tools_np = _mcp_tools(db, tid_np, tu_np.id)
        _capture(lambda: tools_np.get_proposal_draft_plan(plan_id))
        _capture(lambda: tools_np.create_proposal_draft_plan(bid_id=sol.tender_id))
        # 已授权 plan 之后的资源不存在，才进入编排器 not-found 路径。
        from models_proposal_generation import ProposalGenerationPlan
        db.query(ProposalGenerationPlan).filter_by(plan_id=plan_id).delete()
        db.commit()
        _capture(lambda: tools_ok.get_proposal_draft_status(plan_id))
        rows = _draft_denied_rows(db)
        codes = {a.detail for a in rows if a.detail}
        assert any("rbac_denied" in c for c in codes)
        assert any("not_found" in c for c in codes)
        for a in rows:
            assert a.action.startswith("mcp.proposal_draft.")
            assert a.tenant_id in (tid1, tid_np)

    def test_success_path_audited_by_orchestrator(self, client, db,
                                                  monkeypatch):
        """成功语义由编排器既有审计负责（不重复、不替代）。"""
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)
        tools.create_proposal_draft_plan(bid_id=sol.tender_id,
                                         solution_id=sol.id)
        created = db.query(AuditLog).filter(
            AuditLog.action == "proposal_generation.plan_created").all()
        assert len(created) == 1
        assert created[0].tenant_id == tid


# =====================================================================
# MCP-18 敏感信息不进审计
# =====================================================================

class TestMCP18NoSensitiveInAudit:

    def test_instruction_never_in_audit_or_error(self, client, db,
                                                 monkeypatch):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        _plan_id, st = _setup_ready_plan(db, tools, tid)

        def _unavailable(*a, **kw):
            raise launcher_mod.AIUnavailableError("capability unavailable")

        _patch_launcher(monkeypatch, _unavailable)
        exc = _capture(lambda: tools.execute_proposal_draft_section(
            st.section_task_id, instruction=INSTRUCTION_MARKER))
        assert INSTRUCTION_MARKER not in str(exc)
        for a in db.query(AuditLog).all():
            assert INSTRUCTION_MARKER not in (a.detail or "")

    def test_denial_audit_contains_only_stable_codes(self, client, db):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)
        plan = tools.create_proposal_draft_plan(
            bid_id=sol.tender_id, solution_id=sol.id)
        plan_id = plan["plan_id"]
        db.query(ProposalGenerationPlan).filter_by(plan_id=plan_id).delete()
        db.commit()
        _capture(lambda: tools.get_proposal_draft_plan(plan_id))
        rows = _draft_denied_rows(db)
        assert rows
        import json as _json
        detail = _json.loads(rows[0].detail)
        assert set(detail) <= {"tool", "reason_code", "denied", "executor"}
        assert detail["reason_code"] == "not_found"


# =====================================================================
# MCP-19 无自动审批（Human Gate 不绕过）
# =====================================================================

class TestMCP19NoAutoApproval:

    def test_execute_stops_at_human_review(self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        _plan_id, st = _setup_ready_plan(db, tools, tid)
        out = tools.execute_proposal_draft_section(st.section_task_id)
        assert out["status"] == STATUS_WAITING_HUMAN_REVIEW
        db.refresh(st)
        assert st.status == STATUS_WAITING_HUMAN_REVIEW
        assert st.status not in ("ACCEPTED", "ASSEMBLED")
        assert st.reviewed_by is None  # 未经人工

    def test_tool_surface_has_no_approve_or_assemble(self):
        for name in DRAFT_TOOLS:
            for token in ("approve", "reject", "review", "assemble",
                          "apply", "final"):
                assert token not in name, (name, token)
        src = _mcp_tools_source()
        for token in ("approve_proposal", "reject_proposal",
                      "assemble_proposal", "apply_proposal"):
            assert token not in src


# =====================================================================
# MCP-20 无自动应用（不写最终投标文件）
# =====================================================================

class TestMCP20NoAutoApplication:

    def test_no_solution_content_written_by_mcp_tools(self, client, db,
                                                      monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        _plan_id, st = _setup_ready_plan(db, tools, tid)
        tools.execute_proposal_draft_section(st.section_task_id)
        db.refresh(st)
        assert st.solution_content_id is None  # 人工接受后才写正式正文
        assert db.query(SolutionContent).count() == 0

    def test_mcp_layer_does_not_write_solution_service(self):
        src = _mcp_tools_source()
        assert "write_content" not in src
        assert "solution_content_id =" not in src


# =====================================================================
# MCP-21 无第二 execution/workflow authority
# =====================================================================

class TestMCP21NoSecondAuthority:

    def test_no_execution_authority_created_by_draft_tools(
            self, client, db, monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        plan_id, st = _setup_ready_plan(db, tools, tid)
        tools.execute_proposal_draft_section(st.section_task_id)
        assert db.query(AIJob).count() == 0
        assert db.query(ExternalDispatch).count() == 0
        assert db.query(ExternalExecutionAttempt).count() == 0
        assert db.query(ProposalGenerationPlan).count() == 1
        assert db.query(ProposalSectionTask).filter(
            ProposalSectionTask.plan_id == plan_id).count() == 8

    def test_no_second_state_machine_in_mcp_layer(self):
        import re
        src = _mcp_tools_source()
        for token in ("ALLOWED_TRANSITIONS", "assert_transition",
                      "WorkflowExecution"):
            assert token not in src, token
        assert re.search(r"class\s+\w*Orchestrator", src) is None


# =====================================================================
# MCP-22 错误传播 fail-closed
# =====================================================================

class TestMCP22ErrorPropagation:

    def test_unknown_tool_rejected(self, client, db):
        _, tu, tid = _pg_user(db)
        with pytest.raises(MCPError):
            mcp.dispatch(db, MCPAuthContext(
                tenant_id=tid, user_id=tu.id, task_id="unscoped"),
                "not_a_tool")

    def test_internal_error_mapped_and_audited(self, client, db, monkeypatch):
        """非编排器异常 → MCPError（禁把拒绝转成功、禁裸抛）。"""
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)

        def _boom(self, **kw):
            raise RuntimeError("unexpected infrastructure failure")

        monkeypatch.setattr(orch_mod.ProposalGenerationOrchestrator,
                            "create_plan", _boom)
        with pytest.raises(MCPError):
            tools.create_proposal_draft_plan(bid_id=1)
        denied = _draft_denied_rows(db)
        assert any("internal_error" in (a.detail or "") for a in denied)

    def test_no_success_dict_on_failure(self, client, db):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        out = _capture(lambda: tools.get_proposal_draft_status(777))
        assert isinstance(out, Exception)


# =====================================================================
# MCP-23 创建失败
# =====================================================================

class TestMCP23CreateFailure:

    def test_invalid_strategy_rejected_without_plan(self, client, db,
                                                    monkeypatch):
        _patch_launcher(monkeypatch, _ok_launcher)
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        sol = _mk_solution(db, tid)
        with pytest.raises(MCPError):
            tools.create_proposal_draft_plan(bid_id=sol.tender_id,
                                             generation_strategy="bogus")
        assert db.query(ProposalGenerationPlan).count() == 0
        denied = _draft_denied_rows(db)
        assert any("orchestrator_rejected" in (a.detail or "")
                   for a in denied)

    def test_generate_on_missing_plan_fails(self, client, db):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        with pytest.raises(MCPError):
            tools.generate_proposal_draft_sections(31337)


# =====================================================================
# MCP-24 查询失败
# =====================================================================

class TestMCP24QueryFailure:

    def test_query_failures_fail_closed(self, client, db):
        _, tu, tid = _pg_user(db)
        tools = _mcp_tools(db, tid, tu.id)
        for call in (lambda: tools.get_proposal_draft_plan(1),
                     lambda: tools.get_proposal_draft_section(1),
                     lambda: tools.get_proposal_draft_status(1)):
            with pytest.raises(MCPError):
                call()
