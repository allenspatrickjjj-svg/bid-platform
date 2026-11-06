"""V1.0-03-C — Real MCP Transport 测试：JSON-RPC 协议边界 / 认证 / 授权 / 最小权限。

覆盖：
- initialize：协议版本 + capabilities 协商。
- tools/list：列出 9 个受保护工具。
- tools/call：携带有效认证 → 调工具。
- 无认证 → REJECT。
- 跨租户 → REJECT。
- 越 Task Scope → REJECT。
- 未知工具 → REJECT。
- JSON-RPC 错误格式（parse / method not found）。
- MCP 不提供 arbitrary SQL（无 execute_sql 等）。
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
import tenant as tenant_service
import enterprise as ent_service
import tender as tender_service
import solution as solution_service
import task_package as tp_service
import job as job_service
import mcp_transport as mcp_t
from mcp_tools import MCPError
from human_principal import make_human_principal, grant_review_permission


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_task(db, t, task_id="task_valid"):
    p = ent_service.create_biz_project(db, t.id, "项目A")
    tdr = tender_service.create_tender(db, t.id, "招标A")
    sol = solution_service.create_solution(db, t.id, tdr.id, "方案A")
    ctx = tp_service.build_allowed_context(db, t.id, tender_id=tdr.id,
                                           solution_id=sol.id,
                                           allowed_document_ids=[1, 2])
    pkg = tp_service.create_task_package(db, t.id, project_id=p.id,
                                         objective="分析", allowed_context=ctx,
                                         task_id=task_id)
    return p, tdr, sol, pkg


def _principal(db, tenant, code="transport-executor"):
    _, principal = make_human_principal(db, tenant, code, grant=False)
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, tenant.id, principal, permission=permission)
    db.commit()
    return principal


def _auth_provider(cred):
    """模拟服务端认证提供方：返回可信 TenantUser 与签发的 Task Scope。"""
    if not cred or cred.get("token") != "valid-token":
        return None
    return (int(cred.get("tenant_id", 0)), cred.get("user_id"),
            cred.get("task_id"))


def _cred(db, tenant, user=None, task_id="task_valid"):
    if user is None:
        user = _principal(db, tenant).id
    return {"token": "valid-token", "tenant_id": str(tenant.id),
            "user_id": user, "task_id": task_id}


# =====================================================================
# 协议边界
# =====================================================================

class TestProtocol:

    def test_wire_json_round_trips_cjk_and_emoji(self):
        payload = {"result": {"content": "投标方案：质量优先，✅ 🚀"}}
        encoded = mcp_t._wire_json(payload)
        assert json.loads(encoded) == payload
        assert "投标方案" not in encoded

    def test_initialize(self, db):
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({"jsonrpc": "2.0", "id": 1,
                                   "method": "initialize", "params": {}})
        assert resp["id"] == 1
        assert "protocolVersion" in resp["result"]
        assert resp["result"]["capabilities"]["tools"] is not None

    def test_tools_list_has_twenty_six_explicit_tools(self, db):
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({"jsonrpc": "2.0", "id": 2,
                                   "method": "tools/list", "params": {}})
        names = [t["name"] for t in resp["result"]["tools"]]
        expected = {
            "get_task_package", "get_project_context", "get_score_items",
            "get_strategy", "get_products", "get_indicators",
            "get_knowledge_context", "submit_result", "update_job_status",
            "get_executor_contract", "list_claimable_dispatches",
            "claim_dispatch", "heartbeat", "get_dispatch_context",
            "submit_dispatch_result", "get_dispatch_status",
            "report_dispatch_failure", "process_dispatch_submission",
            "deposit_dispatch_knowledge", "retry_dispatch",
            "create_proposal_draft_plan", "generate_proposal_draft_sections",
            "execute_proposal_draft_section", "get_proposal_draft_plan",
            "get_proposal_draft_section", "get_proposal_draft_status",
        }
        assert len(names) == 26
        assert set(names) == expected

    def test_ping(self, db):
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({"jsonrpc": "2.0", "id": 3,
                                   "method": "ping", "params": {}})
        assert resp["result"] == {}

    def test_method_not_found(self, db):
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({"jsonrpc": "2.0", "id": 4,
                                   "method": "drop_all", "params": {}})
        assert resp["error"]["code"] == mcp_t.METHOD_NOT_FOUND

    def test_invalid_jsonrpc_version(self, db):
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({"jsonrpc": "1.0", "id": 5,
                                   "method": "ping", "params": {}})
        assert resp["error"]["code"] == mcp_t.INVALID_REQUEST

    def test_initialize_version_negotiation(self, db):
        """initialize 进行 protocol version 协商。"""
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({"jsonrpc": "2.0", "id": 6,
                                   "method": "initialize",
                                   "params": {"protocolVersion": "2025-06-18"}})
        assert resp["result"]["protocolVersion"] == "2025-06-18"
        # 不支持的版本 → 回退服务器支持版本
        resp2 = srv.handle_request({"jsonrpc": "2.0", "id": 7,
                                    "method": "initialize",
                                    "params": {"protocolVersion": "9999-01-01"}})
        assert resp2["result"]["protocolVersion"] == "2024-11-05"

    def test_notifications_initialized_no_response(self, db):
        """notifications/initialized 是通知：handle_request 返回 None（无响应）。"""
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({"jsonrpc": "2.0",
                                   "method": "notifications/initialized",
                                   "params": {}})
        assert resp is None   # JSON-RPC 通知不返回响应


# =====================================================================
# tools/call + 认证
# =====================================================================

class TestToolsCall:

    def test_authenticated_get_task_package(self, db):
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({
            "jsonrpc": "2.0", "id": 10, "method": "tools/call",
            "params": {"name": "get_task_package",
                       "arguments": {},
                       "_meta": {"credential": _cred(db, t, task_id=pkg.task_id)}}})
        assert resp["id"] == 10
        assert "error" not in resp, resp.get("error")
        text = resp["result"]["content"][0]["text"]
        assert pkg.task_id in text

    def test_unauthenticated_rejected(self, db):
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        # 无凭证
        resp = srv.handle_request({
            "jsonrpc": "2.0", "id": 11, "method": "tools/call",
            "params": {"name": "get_task_package",
                       "arguments": {"task_id": pkg.task_id}, "_meta": {}}})
        assert resp["error"]["code"] == -32001  # unauthenticated
        assert "unauthenticated" in resp["error"]["message"]

    def test_bad_token_rejected(self, db):
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({
            "jsonrpc": "2.0", "id": 12, "method": "tools/call",
            "params": {"name": "get_task_package",
                       "arguments": {"task_id": pkg.task_id},
                       "_meta": {"credential": {"token": "bad", "tenant_id": str(t.id)}}}})
        assert resp["error"]["code"] == -32001

    def test_cross_tenant_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, _, _, pkg_a = _make_task(db, ta)
        _, _, _, pkg_b = _make_task(db, tb, task_id="task_tenant_b")
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        # B 的服务端 scope 不能读取 A 的任务包，即使参数伪报 task_id。
        resp = srv.handle_request({
            "jsonrpc": "2.0", "id": 13, "method": "tools/call",
            "params": {"name": "get_task_package",
                       "arguments": {"task_id": pkg_a.task_id},
                       "_meta": {"credential": _cred(
                           db, tb, task_id=pkg_b.task_id)}}})
        assert "error" in resp  # 跨租户被拒（MCPTools 层 MCPScopeError）

    def test_unknown_tool_rejected(self, db):
        t = _make_tenant(db)
        _make_task(db, t)
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({
            "jsonrpc": "2.0", "id": 14, "method": "tools/call",
            "params": {"name": "execute_sql", "arguments": {}, "_meta": {"credential": _cred(db, t)}}})
        assert "error" in resp
        assert "unknown tool" in resp["error"]["message"]

    def test_submit_result_creates_recommendation(self, db):
        """submit_result 经 MCP 只能产生 Recommendation（非 Final）。"""
        t = _make_tenant(db)
        tdr = tender_service.create_tender(db, t.id, "招标A")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
        job = job_service.create_job(db, t.id, "external_task",
                                     input_data={"solution_id": sol.id})
        job_service.transition_job(db, job.id, "running")
        job_service.transition_job(db, job.id, "awaiting_review")
        pkg = tp_service.create_task_package(
            db, t.id, task_id="task_valid", project_id=None,
            objective="提交建议", input_data={"job_id": job.id})
        srv = mcp_t.McpServer(db, auth_provider=_auth_provider)
        resp = srv.handle_request({
            "jsonrpc": "2.0", "id": 15, "method": "tools/call",
            "params": {"name": "submit_result",
                       "arguments": {"job_id": job.id, "result": {"content": "AI 建议"}},
                       "_meta": {"credential": _cred(
                           db, t, task_id=pkg.task_id)}}})
        assert "error" not in resp
        # 结果写入 AIJob（Recommendation），非 Final Solution
        from job import get_job_result
        assert get_job_result(db, job.id) == {"content": "AI 建议"}


# =====================================================================
# 边界：MCP 无 arbitrary SQL
# =====================================================================

class TestBoundary:

    def test_no_arbitrary_sql(self):
        import inspect
        src = inspect.getsource(mcp_t.McpServer)
        assert "execute_sql" not in src
        assert "raw_sql" not in src
        assert "conn.execute" not in src

    def test_no_direct_db_in_tools(self):
        """MCP Transport 不含 Session 业务逻辑（db 只传给 MCPTools）。"""
        import inspect
        src = inspect.getsource(mcp_t.McpServer)
        # 有 handle_request 协议处理，无 SELECT/SQL
        assert "SELECT" not in src.upper()
