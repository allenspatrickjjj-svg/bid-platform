"""Phase 28 — Real WorkBuddy Integration Operations（可自动化部分）。

覆盖：
- 28.1 Discovery 结论：复用既有 external_dispatch 契约 + MCPTools 业务边界，
  不重设计域模型（ExternalDispatch / ExternalExecutionAttempt / AITaskPackage）。
- 真实生命周期（经 MCP 工具，executor=WorkBuddy, simulated=false）：
  DISPATCHED → CLAIMED → (heartbeat) RUNNING → SUBMITTED →
  process（AI Review + Score Simulation）→ Human Accept（平台侧）→ Final → Knowledge Deposit。
- 异常自动化（允许自动化，不替代真实 Happy Path）：
  * lease 过期 recovery（过期 CLAIMED/RUNNING 可重新 claim，executor 重置）；
  * 重复 submit 幂等（同内容同 digest；冲突内容 409）；
  * 越权 tenant / task context access fail-closed（跨租户一律拒绝）。
- 协议级集成：经真实 McpServer.handle_request（JSON-RPC）发送 claim/submit，
  验证 wire 协议 + 认证/授权/tenant scope 边界。
"""
from __future__ import annotations
from human_principal import make_human_principal, grant_review_permission

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_svc
import tender as tender_svc
import solution as solution_svc
import job as job_svc
import task_package as tp_svc
import result_pipeline
from routers import external_dispatch as api
from mcp_tools import MCPTools, MCPAuthContext, WORKBUDDY_EXECUTOR
from mcp_transport import McpServer


def _hp(db, t, username="rv1"):
    """测试装置：构造【已认证 + 已绑定 Identity Bridge + 已授权】的人类主体。

    返回 principal_user_id（已认证 User.id）。负向用例请直接调用
    make_human_principal(..., bind=False/grant=False) 自定义。
    """
    uid, _ = make_human_principal(db, t, username)
    return uid


@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    session = sessionmaker(bind=eng)()
    yield session
    session.close()
    eng.dispose()


def _make_chain(db, code="wb", with_job=True):
    """构造 租户/项目/招标/方案/job/任务包 + dispatch（attempt 初始 DISPATCHED）。"""
    ten = tenant_svc.create_tenant(db, code, f"External {code}")
    bid = tender_svc.create_tender(db, ten.id, f"Tender {code}")
    sol = solution_svc.create_solution(db, ten.id, bid.id, f"Solution {code}")
    chapter = solution_svc.add_chapter(db, ten.id, sol.id, "Chapter")
    solution_svc.add_section(db, ten.id, chapter.id, "Section")
    work = job_svc.create_job(db, ten.id, "external_task",
                              input_data={"solution_id": sol.id})
    pkg = tp_svc.create_task_package(
        db, ten.id, task_id=f"task_{code}", project_id=None,
        objective="分析招标并生成方案建议",
        input_data={"job_id": work.id, "solution_id": sol.id,
                    "tender_id": bid.id})
    created = api.create_dispatch(
        {"tenant_id": ten.id, "task_id": pkg.task_id, "requested_by": "human"}, db)
    _, principal = make_human_principal(
        db, ten, f"executor-{code}", grant=False)
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, ten.id, principal, permission=permission)
    db.commit()
    return ten, bid, sol, work, pkg, created


def _mcp(db, tenant_id, user_id=None, task_id=None):
    if user_id is None or task_id is None:
        raise ValueError("测试必须显式提供可信 principal 和服务端 Task Scope")
    return MCPTools(db, MCPAuthContext(
        tenant_id=tenant_id, user_id=user_id, task_id=task_id))


def _executor_identity(db, tenant, code):
    principal = db.query(__import__("models").TenantUser).filter_by(
        tenant_id=tenant.id, username=f"executor-{code}#t{tenant.id}").first()
    if principal is None:
        _, principal = make_human_principal(
            db, tenant, f"executor-{code}", grant=False)
        for permission in ("tender.read", "tender.write", "project.read"):
            grant_review_permission(db, tenant.id, principal, permission=permission)
    task_id = f"task_{code}"
    try:
        tp_svc.get_task_package(db, task_id)
    except tp_svc.TaskPackageNotFoundError:
        tp_svc.create_task_package(db, tenant.id, task_id=task_id)
    db.commit()
    return principal.id, task_id


# =====================================================================
# 真实生命周期（经 MCP 工具；executor=WorkBuddy, simulated=false）
# =====================================================================

class TestRealLifecycle:

    def test_contract_and_lifecycle(self, db):
        ten, bid, sol, work, pkg, created = _make_chain(db)
        tools = _mcp(db, ten.id, *_executor_identity(db, ten, "wb"))

        # 契约
        contract = tools.get_executor_contract()
        assert contract["executor"] == WORKBUDDY_EXECUTOR
        assert contract["simulated_required"] is False
        assert contract["lifecycle"] == ["DISPATCHED", "CLAIMED", "RUNNING", "SUBMITTED"]

        # 可领取列表应含刚发布的 DISPATCHED attempt
        claimable = tools.list_claimable_dispatches()
        assert any(c["task_id"] == pkg.task_id and c["claimable"] for c in claimable)

        dispatch_id = created["dispatch"]["id"]
        claimed = tools.claim_dispatch(dispatch_id)
        assert claimed["status"] == "CLAIMED"
        assert claimed["executor"] == WORKBUDDY_EXECUTOR

        # 上下文（task-scoped / 最小必要）
        ctx = tools.get_dispatch_context(claimed["id"])
        assert ctx["task_id"] == pkg.task_id
        assert ctx["objective"]
        assert "allowed_context" in ctx

        # heartbeat → RUNNING（生命周期 RUNNING 态）
        hb = tools.heartbeat(claimed["id"])
        assert hb["status"] == "RUNNING"
        assert hb["heartbeat_at"]

        # 提交结果（Recommendation，非 Final）
        submitted = tools.submit_dispatch_result(
            claimed["id"], {"content": "WorkBuddy 真实建议"})
        assert submitted["status"] == "SUBMITTED"
        assert submitted["external_result_is_final"] is False
        assert submitted["executor"] == WORKBUDDY_EXECUTOR

        # 审计：executor=WorkBuddy, simulated=false
        from models import AuditLog
        audits = db.query(AuditLog).filter_by(
            tenant_id=ten.id, entity_type="external_execution_attempt",
            entity_id=claimed["id"]).all()
        acts = {a.action for a in audits}
        assert {"claim", "heartbeat", "submit"} <= acts
        for a in audits:
            d = __import__("json").loads(a.detail)
            assert d.get("executor") == WORKBUDDY_EXECUTOR
            assert d.get("simulated") is False

        # 下游：AI Review + Score Simulation（不替代 Human Accept）
        proc = tools.process_dispatch_submission(claimed["id"])
        assert proc["review_id"] and proc["simulation_id"]
        assert proc["human_accept_required"] is True
        assert proc["final_created"] is False

        # 平台侧 Human Accept（真实验收中由用户执行；此处验证管线贯通）
        accepted = result_pipeline.human_review(
            db, ten.id, work.id, "accept", reviewed_by="human", principal_user_id=_hp(db, ten))
        assert accepted.final_version

        # 知识沉淀（要求已 Human Accept + Final）
        dep = tools.deposit_dispatch_knowledge(
            claimed["id"], review_id=proc["review_id"],
            simulation_id=proc["simulation_id"])
        assert dep["deposited"] is True

    def test_status_reflects_lifecycle(self, db):
        ten, _, _, _, pkg, created = _make_chain(db)
        tools = _mcp(db, ten.id, *_executor_identity(db, ten, "wb"))
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        st = tools.get_dispatch_status(claimed["id"])
        assert st["status"] == "CLAIMED"
        assert st["lease_expired"] is False


# =====================================================================
# 异常自动化（租户 fail-closed / lease recovery / 幂等）
# =====================================================================

class TestAnomaly:

    def test_cross_tenant_claim_fail_closed(self, db):
        ta, _, _, _, pkg_a, created_a = _make_chain(db, "ta")
        tb = tenant_svc.create_tenant(db, "tb", "Other")
        tools_b = _mcp(db, tb.id, *_executor_identity(db, tb, "tb"))
        # B 租户尝试领取 A 的 dispatch → 404/fail-closed
        with pytest.raises(Exception):
            tools_b.claim_dispatch(created_a["dispatch"]["id"])

    def test_cross_tenant_context_fail_closed(self, db):
        ta, _, _, _, pkg_a, created_a = _make_chain(db, "ta")
        tb = tenant_svc.create_tenant(db, "tb", "Other")
        # A 先领取，得到合法 attempt
        a_claimed = _mcp(db, ta.id, *_executor_identity(db, ta, "ta")).claim_dispatch(created_a["dispatch"]["id"])
        # B 尝试读取 A 的 task context → MCPScopeError（fail-closed）
        with pytest.raises(Exception):
            _mcp(db, tb.id, *_executor_identity(db, tb, "tb")).get_dispatch_context(a_claimed["id"])

    def test_lease_expiry_recovery(self, db):
        ten, _, _, _, pkg, created = _make_chain(db, "lex")
        tools = _mcp(db, ten.id, *_executor_identity(db, ten, "lex"))
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        assert claimed["executor"] == WORKBUDDY_EXECUTOR
        # 模拟 lease 过期
        from models import ExternalExecutionAttempt
        a = db.query(ExternalExecutionAttempt).filter_by(id=claimed["id"]).first()
        a.lease_expires_at = "2000-01-01T00:00:00"
        db.commit()
        # 过期后可重新 claim（recovery），executor 重置为 WorkBuddy
        reclaimed = tools.claim_dispatch(created["dispatch"]["id"])
        assert reclaimed["status"] == "CLAIMED"
        assert reclaimed["executor"] == WORKBUDDY_EXECUTOR
        assert reclaimed["id"] == claimed["id"]

    def test_duplicate_submit_idempotent_and_conflict(self, db):
        ten, _, _, _, pkg, created = _make_chain(db, "dup")
        tools = _mcp(db, ten.id, *_executor_identity(db, ten, "dup"))
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(claimed["id"])
        payload = {"content": "same"}
        first = tools.submit_dispatch_result(claimed["id"], payload)
        second = tools.submit_dispatch_result(claimed["id"], payload)
        assert first["submission_digest"] == second["submission_digest"]
        # 冲突内容 → 409
        with pytest.raises(Exception):
            tools.submit_dispatch_result(claimed["id"], {"content": "different"})


# =====================================================================
# 协议级集成（真实 McpServer JSON-RPC，认证/授权/tenant scope 边界）
# =====================================================================

class TestMcpTransport:

    def test_wire_protocol_claim_submit(self, db):
        ten, _, _, _, pkg, created = _make_chain(db, "wire")
        # 认证提供方在服务端返回可信 principal 与 Task Scope。
        provider = lambda cred: (ten.id, *_executor_identity(db, ten, "wire"))
        server = McpServer(db, auth_provider=provider)

        def call(method, params, rid=1):
            return server.handle_request(
                {"jsonrpc": "2.0", "id": rid, "method": method, "params": params})

        # initialize 握手
        init = call("initialize", {"protocolVersion": "2024-11-05"})
        assert init["result"]["serverInfo"]["name"] == "bid-platform-mcp"
        # tools/list 应含新工具
        tl = call("tools/list", {})
        names = {t["name"] for t in tl["result"]["tools"]}
        assert "claim_dispatch" in names and "submit_dispatch_result" in names

        # claim_dispatch（经真实 wire 协议）
        r = call("tools/call",
                 {"name": "claim_dispatch",
                  "arguments": {"dispatch_id": created["dispatch"]["id"]}}, rid=10)
        assert r["result"]["content"][0]["text"]
        claimed = __import__("json").loads(r["result"]["content"][0]["text"])
        assert claimed["status"] == "CLAIMED"
        assert claimed["executor"] == WORKBUDDY_EXECUTOR

        # heartbeat → RUNNING
        r2 = call("tools/call",
                  {"name": "heartbeat", "arguments": {"attempt_id": claimed["id"]}},
                  rid=11)
        hb = __import__("json").loads(r2["result"]["content"][0]["text"])
        assert hb["status"] == "RUNNING"

        # submit
        r3 = call("tools/call",
                  {"name": "submit_dispatch_result",
                   "arguments": {"attempt_id": claimed["id"],
                                 "result": {"content": "wire result"}}}, rid=12)
        sub = __import__("json").loads(r3["result"]["content"][0]["text"])
        assert sub["status"] == "SUBMITTED"

    def test_unauthenticated_denied(self, db):
        server = McpServer(db, auth_provider=lambda cred: None)
        r = server.handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "claim_dispatch",
                        "arguments": {"dispatch_id": 1}}})
        assert r["error"]["code"] == -32001
