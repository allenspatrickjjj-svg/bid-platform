"""TASK-V1.4.0-WAVE2-IMPLEMENT-W2-A07 — Runtime Final Gate Validation.

W2-A07 = RG-03 运行时总门禁验收。本文件在【不修改任何 WAVE1 封版代码、
不修改 W2-A06 修复逻辑】前提下，对整个运行时链路做 FINAL GATE 级组装与验证：

  1. End-to-End Execution Chain（User → Control Plane → MCP → Context →
     Execution → Gateway/Provider → Human Gate → Audit）
  2. Failure Scenarios（provider unavailable / timeout / retry exhausted /
     human reject / lease expired / duplicate submit / fallback）
  3. Security Gate（Tenant Isolation / RBAC fail closed / Secret masking /
     Audit integrity / Human Apply boundary）
  4. Production Readiness（runtime health matrix / idempotency / retry governance）

【范围纪律】
- 纯新增测试；零生产代码改动（WAVE1 封版 + W2-A06 修复逻辑均保持不动）。
- 全部使用既有的 in-memory SQLite + 真实 MCPTools / routers.external_dispatch /
  ai_infra / ai.provider_resolver / ai.gateway_executor。
- 无 skip / xfail / 占位断言；所有结论来自真实调用链与真实落库状态。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_svc
import tender as tender_svc
import solution as solution_svc
import job as job_svc
import task_package as tp_svc
import result_pipeline
from human_principal import make_human_principal, grant_review_permission
from routers import external_dispatch as api
from mcp_tools import (
    MCPTools, MCPAuthContext, MCPScopeError, WORKBUDDY_EXECUTOR,
    TOOL_PERMISSIONS,
)
from models import (
    ExternalDispatch,
    ExternalExecutionAttempt,
    AuditLog,
    ResultReview,
    KnowledgeDocument,
    Tenant,
    TenantUser,
    AITaskPackage,
    User,
)

# ---- AI 网关 / Provider 解析 / 执行器边界 ----
from ai_infra import (
    AIGateway,
    AIInfraRequest,
    build_default_registry,
    ModelRegistry,
    ModelRouter,
    TokenAccounting,
    GatewayError,
)
from ai_infra.context import AIExecutionContext as InfraContext, ExecutionContextError
from ai_infra.router import RoutingError
from ai_infra.providers import MockProvider
from ai.provider_resolver import ProviderResolver, ResolvedProvider, ResolverChannel
from ai.gateway_executor import (
    GatewayProviderExecutor,
    ExecutionMode,
    AIExecutionContext as GWContext,
)
from ai.errors import (
    ProviderUnavailableError,
    ProviderTimeoutError,
    AdapterUnavailableError,
    InvalidAIRequestError,
    AIExecutionError,
)
from ai.entities import AdapterType
from ai.adapters.secrets import EnvSecretResolver
from ai.errors import SecretResolutionError
from execution_runtime.retry import RetryPolicy


# =====================================================================
# 共享 fixture / 工厂（自包含，不跨文件依赖）
# =====================================================================

@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    session = sessionmaker(bind=eng)()
    yield session
    session.close()
    eng.dispose()


def _make_chain(db, code="a7"):
    ten = tenant_svc.create_tenant(db, code, f"Tenant {code}")
    bid = tender_svc.create_tender(db, ten.id, f"Tender {code}")
    sol = solution_svc.create_solution(db, ten.id, bid.id, f"Solution {code}")
    ch = solution_svc.add_chapter(db, ten.id, sol.id, "C")
    solution_svc.add_section(db, ten.id, ch.id, "S")
    work = job_svc.create_job(db, ten.id, "external_task",
                              input_data={"solution_id": sol.id})
    pkg = tp_svc.create_task_package(
        db, ten.id, task_id=f"task_{code}", project_id=None,
        objective="obj", input_data={"job_id": work.id, "solution_id": sol.id,
                                     "tender_id": bid.id})
    created = api.create_dispatch({"tenant_id": ten.id, "task_id": pkg.task_id,
                                   "requested_by": "human"}, db)
    _executor_identity(db, ten, f"task_{code}")
    return ten, bid, sol, work, pkg, created


def _executor_identity(db, ten, task_id):
    tenant = db.query(Tenant).filter_by(id=ten.id).one()
    principal = db.query(TenantUser).filter_by(
        tenant_id=tenant.id,
        username=f"executor-{tenant.code}#t{tenant.id}").first()
    if principal is None:
        _, principal = make_human_principal(
            db, tenant, f"executor-{tenant.code}", grant=False)
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, tenant.id, principal, permission=permission)
    db.commit()
    return principal.id, task_id


def _mcp(db, tid, user_id=None, task_id=None):
    ten = db.query(Tenant).filter_by(id=tid).one()
    if task_id is None:
        dispatch = db.query(ExternalDispatch).filter_by(
            tenant_id=tid).order_by(ExternalDispatch.id).first()
        if dispatch is not None:
            task_id = dispatch.task_id
        else:
            task_id = f"task_{ten.code}"
            if not db.query(AITaskPackage).filter_by(
                    task_id=task_id, tenant_id=tid).first():
                tp_svc.create_task_package(
                    db, tid, task_id=task_id, project_id=None)
                db.commit()
    if task_id is not None:
        scoped_identity = _executor_identity(db, ten, task_id)
        if user_id is None:
            user_id = scoped_identity[0]
    if user_id is None or task_id is None:
        raise ValueError("测试必须显式提供可信 principal 和服务端 Task Scope")
    return MCPTools(db, MCPAuthContext(
        tenant_id=tid, user_id=user_id, task_id=task_id))


def _att(db, aid):
    return db.query(ExternalExecutionAttempt).filter_by(id=aid).first()


def _expire_lease(db, aid, stamp="2000-01-01T00:00:00"):
    a = _att(db, aid)
    a.lease_expires_at = stamp
    db.commit()
    return a


def _backdate(db, aid, seconds=120):
    a = _att(db, aid)
    a.updated_at = (datetime.now() - timedelta(seconds=seconds)).isoformat()
    db.commit()
    return a


def _human(db, ten, username="a7rev"):
    uid, _ = make_human_principal(db, ten, username)
    return uid


def _audit_rows(db, tenant_id, entity_id, action):
    return db.query(AuditLog).filter_by(
        tenant_id=tenant_id, entity_type="external_execution_attempt",
        entity_id=entity_id, action=action).all()


# ---- AI Gateway / Provider Executor 测试基建 ----

def _gateway() -> AIGateway:
    return AIGateway(
        registry=build_default_registry(),
        router=ModelRouter(),
        accounting=TokenAccounting(),
        providers={"mock": MockProvider()},
    )


def _ctx(task_type: str = "bid_analysis", tenant: str = "t-001"):
    return InfraContext(tenant_id=tenant, task_type=task_type,
                        request_id="req-a7", user_id="u-a7")


def _req(task_type: str = "bid_analysis"):
    return AIInfraRequest(task_type=task_type, input_text="某市政项目技术评分分析")


class _FakeResponse:
    def __init__(self, content, finish_reason="stop", usage=None):
        self.content = content
        self.finish_reason = finish_reason
        self.usage = usage
        self.provider_id = "mock"
        self.model_id = "mock-model"
        self.request_id = "r"
        self.trace_id = "t"
        self.metadata = {}


class _FailingAdapter:
    def __init__(self, exc):
        self.exc = exc
        self.calls = []

    def generate(self, request):
        self.calls.append(request)
        raise self.exc


class _SimpleRequest:
    tenant_id = 1
    primary_status = "AVAILABLE"
    request_id = "r1"
    provider_id = "starsea"
    model_id = "deepseek-v4-flash"


def _mock_registry(enabled_starsea=True, enabled_volcark=True):
    reg = Mock()
    star = Mock()
    star.provider_id = "starsea"
    star.adapter = AdapterType.OPENAI_COMPAT
    star.enabled = enabled_starsea
    vol = Mock()
    vol.provider_id = "volcark"
    vol.adapter = AdapterType.OPENAI_COMPAT
    vol.enabled = enabled_volcark
    reg.get.side_effect = lambda pid: star if pid == "starsea" else vol
    return reg


# =====================================================================
# 1. END-TO-END EXECUTION CHAIN（8）
# =====================================================================

class TestEndToEndChain:

    def test_e2e_full_dispatch_chain_happy_path(self, db):
        """User Request → Control Plane(create) → MCP(claim/heartbeat/submit)
        → Execution → process(AI review+simulation) → Human Gate(accept)
        → deposit → Audit。完整正向链路闭环。"""
        ten, bid, sol, work, pkg, created = _make_chain(db, "e1")
        t = _mcp(db, ten.id)
        # 控制面：人类发起派发（已由 _make_chain 完成 create_dispatch）
        assert created["dispatch"]["status"] == "READY"
        # MCP / Execution：claim → heartbeat → submit
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        s = t.submit_dispatch_result(c["id"], {"content": "external recommendation"})
        assert s["status"] == "SUBMITTED"
        # 下游：AI review + score simulation（不替代 Human Accept）
        proc = t.process_dispatch_submission(c["id"])
        assert proc["review_id"] and proc["simulation_id"]
        assert proc["human_accept_required"] is True
        # Human Gate：人工确认（服务端身份，AI 不可代行）
        uid = _human(db, ten)
        rv = result_pipeline.human_review(
            db, ten.id, work.id, "accept", reviewed_by="human",
            principal_user_id=uid)
        assert rv.decision == "accept" and rv.final_version
        # Knowledge Deposit（须经人工 Accept）
        dep = t.deposit_dispatch_knowledge(
            c["id"], review_id=proc["review_id"], simulation_id=proc["simulation_id"])
        assert dep["deposited"] is True
        # Audit：完整链路留痕
        acts = {r.action for r in db.query(AuditLog).filter_by(
            tenant_id=ten.id, entity_type="external_execution_attempt",
            entity_id=c["id"]).all()}
        assert {"claim", "heartbeat", "submit", "process", "deposit"} <= acts

    def test_e2e_reaches_submitted_status(self, db):
        ten, *_ , created = _make_chain(db, "e2")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        out = t.submit_dispatch_result(c["id"], {"content": "x"})
        assert out["status"] == "SUBMITTED"
        assert _att(db, c["id"]).submission_digest is not None

    def test_e2e_context_node_returns_task_scoped_fields(self, db):
        """Context 节点：get_dispatch_context 仅暴露授权字段，禁止 dump 全库。"""
        ten, *_ , created = _make_chain(db, "e3")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        ctx = t.get_dispatch_context(c["id"])
        # 最小必要字段存在
        for k in ("task_id", "attempt_id", "objective", "allowed_context",
                 "input", "constraints", "output_schema", "executor"):
            assert k in ctx
        assert ctx["executor"] == WORKBUDDY_EXECUTOR
        # 不得暴露未授权全库字段（如 tenant 内部表 dump / 密码 / secret）
        assert "password" not in json.dumps(ctx, ensure_ascii=False).lower()

    def test_e2e_process_creates_review_and_simulation(self, db):
        ten, *_ , created = _make_chain(db, "e4")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        t.submit_dispatch_result(c["id"], {"content": "x"})
        proc = t.process_dispatch_submission(c["id"])
        assert proc["review_id"] and proc["simulation_id"]

    def test_e2e_human_accept_produces_final_version(self, db):
        ten, bid, sol, work, pkg, created = _make_chain(db, "e5")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        t.submit_dispatch_result(c["id"], {"content": "accepted final"})
        t.process_dispatch_submission(c["id"])
        uid = _human(db, ten)
        rv = result_pipeline.human_review(
            db, ten.id, work.id, "accept", principal_user_id=uid)
        assert rv.final_version is not None
        assert db.query(KnowledgeDocument).filter_by(
            tenant_id=ten.id).count() == 0  # 尚未 deposit，无知识落库

    def test_e2e_audit_trail_complete_for_full_chain(self, db):
        ten, bid, sol, work, pkg, created = _make_chain(db, "e6")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        s = t.submit_dispatch_result(c["id"], {"content": "x"})
        proc = t.process_dispatch_submission(c["id"])
        uid = _human(db, ten)
        result_pipeline.human_review(
            db, ten.id, work.id, "accept", principal_user_id=uid)
        t.deposit_dispatch_knowledge(
            c["id"], review_id=proc["review_id"],
            simulation_id=proc["simulation_id"])
        rows = db.query(AuditLog).filter_by(
            tenant_id=ten.id, entity_type="external_execution_attempt",
            entity_id=c["id"]).all()
        for r in rows:
            d = json.loads(r.detail)
            assert d["executor"] == WORKBUDDY_EXECUTOR
            if "simulated" in d:
                assert d["simulated"] is False

    def test_e2e_gateway_node_execute_produces_normalized_response(self, db):
        """Gateway 节点：AIGateway.execute 七步流程产出规范化响应 + 记账。"""
        gw = _gateway()
        resp = gw.execute(_req(), _ctx())
        assert resp.provider_id == "mock"
        assert resp.model_id == "mock-analysis"
        assert resp.request_id == "req-a7"
        assert gw.accounting.count() == 1

    def test_e2e_provider_resolver_primary_channel_masked(self, db):
        """Provider 节点：resolve_primary 返回主通道 + 脱敏配置（无密钥）。"""
        res = ProviderResolver(_mock_registry(), tenant_id=1)
        primary = res.resolve_primary()
        assert primary.channel == ResolverChannel.PRIMARY
        assert "api_key" not in json.dumps(primary.to_dict(), ensure_ascii=False).lower()
        assert "secret" not in json.dumps(primary.to_dict(), ensure_ascii=False).lower()


# =====================================================================
# 2. FAILURE SCENARIOS（12）
# =====================================================================

class TestFailureScenarios:

    def test_provider_unavailable_raises_and_marks_failed(self, db):
        exec_ = GatewayProviderExecutor(
            ProviderResolver(_mock_registry(), tenant_id=1),
            {"openai_compat": _FailingAdapter(ProviderUnavailableError("svc down"))})
        ctx = GWContext(tenant_id=1)
        with pytest.raises(AIExecutionError):
            exec_.execute(_SimpleRequest(), mode=ExecutionMode.SYNC,
                          execution_context=ctx)
        assert ctx.status == "FAILED"

    def test_provider_timeout_raises_and_marks_failed(self, db):
        exec_ = GatewayProviderExecutor(
            ProviderResolver(_mock_registry(), tenant_id=1),
            {"openai_compat": _FailingAdapter(ProviderTimeoutError("timed out"))})
        ctx = GWContext(tenant_id=1)
        with pytest.raises(AIExecutionError):
            exec_.execute(_SimpleRequest(), mode=ExecutionMode.SYNC,
                          execution_context=ctx)
        assert ctx.status == "FAILED"

    def test_adapter_not_registered_rejected(self, db):
        exec_ = GatewayProviderExecutor(
            ProviderResolver(_mock_registry(), tenant_id=1), {})
        ctx = GWContext(tenant_id=1)
        with pytest.raises(AIExecutionError):
            exec_.execute(_SimpleRequest(), mode=ExecutionMode.SYNC,
                          execution_context=ctx)

    def test_gateway_requires_provider_no_silent_fallback(self, db):
        """Gateway 无 provider 实例即失败，无静默回退。"""
        with pytest.raises(GatewayError):
            AIGateway(
                registry=ModelRegistry(), router=ModelRouter(),
                accounting=TokenAccounting(), providers={})

    def test_anonymous_execution_rejected(self, db):
        """无 tenant 的执行上下文被拒绝（无法绕过 Tenant Isolation）。"""
        exec_ = GatewayProviderExecutor(
            ProviderResolver(_mock_registry(), tenant_id=1),
            {"openai_compat": MockProvider()})
        req = _SimpleRequest()
        req.tenant_id = None
        with pytest.raises(InvalidAIRequestError):
            exec_.execute(req, mode=ExecutionMode.SYNC, execution_context=None)

    def test_retry_exhaustion_terminal_failed_full_chain(self, db):
        ten, *_ , created = _make_chain(db, "f1")
        t = _mcp(db, ten.id)
        cur = _att(db, created["attempt"]["id"])
        for _ in range(3):
            cur.status = "FAILED"; db.commit(); _backdate(db, cur.id)
            nxt = t.retry_dispatch(cur.id)
            cur = _att(db, nxt["id"])
        assert cur.attempt_no == 4
        cur.status = "FAILED"; db.commit(); _backdate(db, cur.id)
        with pytest.raises(HTTPException) as ei:
            t.retry_dispatch(cur.id)
        assert ei.value.status_code == 409
        assert _att(db, cur.id).status == "FAILED"
        assert "retry_exhausted" in (_att(db, cur.id).failure or "")

    def test_backoff_enforced_then_released(self, db):
        ten, *_ , created = _make_chain(db, "f2")
        t = _mcp(db, ten.id)
        a = _att(db, created["attempt"]["id"])
        a.status = "FAILED"
        a.updated_at = datetime.now().isoformat()
        db.commit()
        with pytest.raises(HTTPException) as ei:
            t.retry_dispatch(a.id)
        assert "backoff" in ei.value.detail
        _backdate(db, a.id, seconds=300)
        assert t.retry_dispatch(a.id)["attempt_no"] == 2

    def test_human_reject_denies_deposit_and_audited(self, db):
        ten, bid, sol, work, pkg, created = _make_chain(db, "f3")
        t = _mcp(db, ten.id)
        s = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(s["id"])
        t.submit_dispatch_result(s["id"], {"content": "x"})
        t.process_dispatch_submission(s["id"])
        uid = _human(db, ten)
        rv = result_pipeline.human_review(
            db, ten.id, work.id, "reject", reviewed_by="human",
            principal_user_id=uid)
        assert rv.decision == "reject"
        with pytest.raises(HTTPException):
            t.deposit_dispatch_knowledge(s["id"])
        rows = _audit_rows(db, ten.id, s["id"], "deposit.denied")
        assert len(rows) == 1
        assert json.loads(rows[0].detail)["reason_code"] == "human_reject"
        assert db.query(KnowledgeDocument).filter_by(
            tenant_id=ten.id).count() == 0

    def test_no_human_accept_denies_deposit(self, db):
        ten, *_ , created = _make_chain(db, "f4")
        t = _mcp(db, ten.id)
        s = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(s["id"])
        t.submit_dispatch_result(s["id"], {"content": "x"})
        t.process_dispatch_submission(s["id"])
        with pytest.raises(HTTPException) as ei:
            t.deposit_dispatch_knowledge(s["id"])
        assert ei.value.status_code == 409
        assert json.loads(_audit_rows(db, ten.id, s["id"], "deposit.denied")[0].detail)["reason_code"] == "no_human_accept"

    def test_lease_expired_blocks_submit_final_gate(self, db):
        ten, *_ , created = _make_chain(db, "f5")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        _expire_lease(db, c["id"])
        with pytest.raises(HTTPException) as ei:
            t.submit_dispatch_result(c["id"], {"content": "stale"})
        assert ei.value.status_code == 409
        assert _att(db, c["id"]).submission_digest is None

    def test_duplicate_submit_idempotent_final_gate(self, db):
        ten, *_ , created = _make_chain(db, "f6")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        payload = {"content": "same"}
        first = t.submit_dispatch_result(c["id"], payload)
        second = t.submit_dispatch_result(c["id"], payload)
        assert first["submission_digest"] == second["submission_digest"]
        with pytest.raises(HTTPException):
            t.submit_dispatch_result(c["id"], {"content": "different"})

    def test_fallback_to_secondary_when_primary_unavailable(self, db):
        """主通道不可用 → 回落次通道（volcark）。"""
        res = ProviderResolver(_mock_registry(enabled_starsea=False), tenant_id=1)
        secondary = res.resolve_with_fallback("UNAVAILABLE", 0)
        assert secondary.provider_id == "volcark"
        assert secondary.channel == ResolverChannel.SECONDARY


# =====================================================================
# 3. SECURITY GATE（14）
# =====================================================================

class TestSecurityGate:

    # ---- Tenant Isolation ----
    def test_cross_tenant_claim_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "s1a")
        tb = tenant_svc.create_tenant(db, "s1b", "Other")
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).claim_dispatch(created_a["dispatch"]["id"])
        assert _att(db, created_a["attempt"]["id"]).status == "DISPATCHED"

    def test_cross_tenant_submit_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "s2a")
        tb = tenant_svc.create_tenant(db, "s2b", "Other")
        c = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).submit_dispatch_result(c["id"], {"x": 1})

    def test_cross_tenant_context_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "s3a")
        tb = tenant_svc.create_tenant(db, "s3b", "Other")
        a_claimed = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).get_dispatch_context(a_claimed["id"])

    def test_cross_tenant_report_failure_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "s4a")
        tb = tenant_svc.create_tenant(db, "s4b", "Other")
        c = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).report_dispatch_failure(c["id"])
        assert _att(db, c["id"]).status == "CLAIMED"

    # ---- RBAC fail closed ----
    def test_rbac_missing_auth_context_rejected(self, db):
        ten, *_ , created = _make_chain(db, "s5")
        with pytest.raises(Exception):
            MCPTools(db, MCPAuthContext(tenant_id=None)).claim_dispatch(
                created["dispatch"]["id"])

    def test_rbac_user_without_permission_rejected(self, db):
        ten, *_ , created = _make_chain(db, "s6")
        # 构造已认证但未授权 tender.write 的主体
        uid = make_human_principal(
            db, ten, "s6noperm", bind=True, grant=False)[1].id
        with pytest.raises(Exception):
            _mcp(db, ten.id, user_id=uid).claim_dispatch(
                created["dispatch"]["id"])

    def test_human_http_executor_bypass_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "s7a")
        c = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        human = User(id=999, username="h", password_hash="x",
                     must_change_password=False)
        with pytest.raises(HTTPException) as ei:
            api.fail_attempt(c["id"], {"tenant_id": ta.id,
                                       "executor": WORKBUDDY_EXECUTOR}, db, human)
        assert ei.value.status_code == 403

    # ---- Secret masking ----
    def test_resolved_provider_config_masked(self, db):
        res = ProviderResolver(_mock_registry(), tenant_id=1)
        primary = res.resolve_primary()
        blob = json.dumps(primary.to_dict(), ensure_ascii=False).lower()
        assert "api_key" not in blob
        assert "secret" not in blob
        assert "env:" not in blob

    def test_ai_gateway_has_no_credentials(self, db):
        gw = _gateway()
        health = gw.health()
        assert "status" in health
        # providers 都是 Mock，没有任何凭据字段
        assert gw._providers
        for p in gw._providers.values():
            assert not hasattr(p, "api_key")
            assert not hasattr(p, "api_key_ref")

    def test_secret_value_never_in_resolution_error(self, db, monkeypatch):
        monkeypatch.setenv("A7_HIDDEN_KEY", "sk-super-secret-a7")
        resolver = EnvSecretResolver()
        with pytest.raises(SecretResolutionError) as exc:
            resolver.resolve("env:A7_OTHER_MISSING")
        assert "sk-super-secret-a7" not in str(exc.value)

    # ---- Audit integrity ----
    def test_denial_audit_tenant_scoped_not_victim(self, db):
        ta, *_ , created_a = _make_chain(db, "s8a")
        tb = tenant_svc.create_tenant(db, "s8b", "Other")
        a_claimed = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).get_dispatch_status(a_claimed["id"])
        denied = _audit_rows(db, tb.id, a_claimed["id"], "get_dispatch_status.denied")
        assert denied == []
        # 越权方审计不得写入被访问方（属主）租户
        assert _audit_rows(db, ta.id, a_claimed["id"],
                           "get_dispatch_status.denied") == []

    def test_success_lifecycle_audit_has_stable_identity(self, db):
        ten, *_ , created = _make_chain(db, "s9")
        t = _mcp(db, ten.id)
        s = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(s["id"])
        t.submit_dispatch_result(s["id"], {"content": "x"})
        rows = db.query(AuditLog).filter_by(
            tenant_id=ten.id, entity_type="external_execution_attempt",
            entity_id=s["id"]).all()
        for r in rows:
            d = json.loads(r.detail)
            assert d["executor"] == WORKBUDDY_EXECUTOR
            assert d["simulated"] is False

    def test_lease_expired_denial_uses_stable_code(self, db):
        ten, *_ , created = _make_chain(db, "s10")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        _expire_lease(db, c["id"])
        with pytest.raises(HTTPException):
            t.submit_dispatch_result(c["id"], {"content": "stale"})
        d = json.loads(_audit_rows(db, ten.id, c["id"], "submit.denied")[0].detail)
        assert d["reason_code"] == "lease_expired"

    # ---- Human Apply boundary ----
    def test_mcp_exposes_no_self_human_accept_tool(self, db):
        """Human Apply 边界：MCP 工具面不得暴露「自行 Human Accept / 写 Final」
        的能力——必须经人工确认。"""
        ten, *_ , created = _make_chain(db, "s11")
        t = _mcp(db, ten.id)
        for forbidden in ("accept_review", "human_accept", "write_final",
                          "apply_final", "approve_result"):
            assert not hasattr(t, forbidden), f"MCP 不应暴露 {forbidden}"
        # TOOL_PERMISSIONS 中不得出现自我确认的权限点
        assert not any(("accept" in k or "final" in k)
                      for k in TOOL_PERMISSIONS), "MCP 不得自授 Human Accept 权限"

    def test_deposit_requires_human_accept_not_self_applied(self, db):
        ten, *_ , created = _make_chain(db, "s12")
        t = _mcp(db, ten.id)
        s = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(s["id"])
        t.submit_dispatch_result(s["id"], {"content": "x"})
        t.process_dispatch_submission(s["id"])
        # WorkBuddy（MCP 执行器）未经人工 Accept 直接 deposit → 拒绝
        with pytest.raises(HTTPException):
            t.deposit_dispatch_knowledge(s["id"])


# =====================================================================
# 4. PRODUCTION READINESS（8）
# =====================================================================

class TestProductionReadiness:

    def test_runtime_health_matrix_gateway_ok(self, db):
        gw = _gateway()
        health = gw.health()
        assert health["status"] == "ok"
        assert health["registered_models"] == 3
        assert health["supported_task_types"] == [
            "bid_analysis", "document_summary", "solution_generation"]

    def test_runtime_health_matrix_executor_contract(self, db):
        ten, *_ , created = _make_chain(db, "p2")
        c = _mcp(db, ten.id).get_executor_contract()
        assert c["lease_ttl_minutes"] > 0
        assert c["retry_policy"]["max_retry"] == 3
        assert c["terminal_states"] == ["FAILED", "EXPIRED"]
        assert c["lifecycle"] == ["DISPATCHED", "CLAIMED", "RUNNING", "SUBMITTED"]

    def test_idempotency_submit(self, db):
        ten, *_ , created = _make_chain(db, "p3")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        a = t.submit_dispatch_result(c["id"], {"content": "x"})
        b = t.submit_dispatch_result(c["id"], {"content": "x"})
        assert a["submission_digest"] == b["submission_digest"]

    def test_idempotency_failure_report(self, db):
        ten, *_ , created = _make_chain(db, "p4")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.report_dispatch_failure(c["id"], reason="boom")
        again = t.report_dispatch_failure(c["id"], reason="boom2")
        assert again["status"] == "FAILED"
        assert _att(db, c["id"]).failure == "boom"

    def test_idempotency_dispatch_create_records_key(self, db):
        ten, bid, sol, work, pkg, created = _make_chain(db, "p5")
        # create_dispatch 把幂等键写入 attempt（生命周期可追溯）
        assert created["attempt"]["idempotency_key"].startswith("dispatch-")

    def test_retry_governance_policy_active(self, db):
        """Retry governance 生效（precondition 复验）：can_retry/calculate_delay。"""
        p = RetryPolicy(max_retry=3, base_delay_seconds=1.0, max_delay_seconds=60.0)
        assert [p.can_retry(i) for i in range(4)] == [True, True, True, False]
        assert [p.calculate_delay(i) for i in range(3)] == [1.0, 2.0, 4.0]

    def test_gateway_health_reports_all_providers_available(self, db):
        gw = _gateway()
        hp = gw.health()["providers"]
        assert all(p["healthy"] for p in hp)
        assert len(hp) >= 1

    def test_no_anonymous_context_construction(self, db):
        with pytest.raises(ExecutionContextError):
            InfraContext(tenant_id="", task_type="bid_analysis",
                         request_id="r", user_id="u")
