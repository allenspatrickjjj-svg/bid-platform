"""V1.0-04 — MCP stdio launcher-trusted 认证通道测试。

背景（真实缺陷，实测复现）：
标准 MCP Client（含 WorkBuddy）只能通过 tool arguments 传参，无法提供服务端
要求的 ``_meta.credential``；工具 inputSchema 又是 ``additionalProperties: false``，
不接受额外凭证字段 → 所有 tools/call 返回 -32001 unauthenticated，
V1.0-03-R 的"真实 WorkBuddy MCP 会话"因此无法闭环。

本测试覆盖 V1.0-04 新增的 launcher 通道：
- 身份来自【服务端环境变量】，客户端无法自声明 tenant/task 扩权；
- 默认拒绝：缺 MCP_AUTH_TOKEN / 缺 tenant / 非法 tenant 一律 deny；
- 默认 MCP_AUTH_MODE 仍为 token（既有行为不变，0 回归）；
- 端到端：经 McpServer.handle_request 真实取到授权任务包；
- 跨租户拒绝、无 secret 泄漏。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import enterprise as ent_service
import tender as tender_service
import solution as solution_service
import task_package as tp_service
import mcp_transport as mcp_t
from human_principal import make_human_principal, grant_review_permission
from models import LegacyUserMembership


LAUNCHER_ENV = {
    "MCP_AUTH_MODE": "launcher",
    "MCP_AUTH_TOKEN": "test-token-value",
    "MCP_LAUNCHER_TENANT_ID": "1",
}


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


@pytest.fixture()
def launcher_env(monkeypatch):
    """注入 launcher 通道所需环境变量（身份由服务端 env 声明）。"""

    def _set(**overrides):
        for k in ("MCP_AUTH_MODE", "MCP_AUTH_TOKEN", "MCP_LAUNCHER_TENANT_ID",
                  "MCP_LAUNCHER_USER_ID", "MCP_LAUNCHER_TASK_ID"):
            monkeypatch.delenv(k, raising=False)
        env = dict(LAUNCHER_ENV)
        env.update(overrides)
        for k, v in env.items():
            if v is None:
                monkeypatch.delenv(k, raising=False)
            else:
                monkeypatch.setenv(k, v)
        return env

    return _set


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_task(db, t, task_id="task_launcher"):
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


def _make_principal(db, tenant):
    _, principal = make_human_principal(
        db, tenant, f"launcher-{tenant.id}", grant=False)
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, tenant.id, principal, permission=permission)
    db.commit()
    return principal


def _call(srv, name, arguments=None, meta=None, rid=1):
    params = {"name": name, "arguments": arguments or {}}
    if meta is not None:
        params["_meta"] = meta
    return srv.handle_request({"jsonrpc": "2.0", "id": rid,
                               "method": "tools/call", "params": params})


# =====================================================================
# auth provider 单元：身份解析 + 默认拒绝
# =====================================================================

class TestLauncherAuthProvider:

    def test_requires_user_and_task_scope(self, launcher_env):
        launcher_env()
        assert mcp_t._launcher_auth_provider(None) is None

    def test_resolves_optional_user_and_task(self, launcher_env):
        launcher_env(MCP_LAUNCHER_TENANT_ID="7", MCP_LAUNCHER_USER_ID="3",
                     MCP_LAUNCHER_TASK_ID="task-9")
        assert mcp_t._launcher_auth_provider(None) == (7, 3, "task-9")

    def test_deny_without_server_token(self, launcher_env):
        """未配置 MCP_AUTH_TOKEN → 认证不可用 → deny（默认拒绝）。"""
        launcher_env(MCP_AUTH_TOKEN=None)
        assert mcp_t._launcher_auth_provider(None) is None

    def test_deny_without_tenant_id(self, launcher_env):
        launcher_env(MCP_LAUNCHER_TENANT_ID=None)
        assert mcp_t._launcher_auth_provider(None) is None

    def test_deny_non_integer_tenant(self, launcher_env):
        launcher_env(MCP_LAUNCHER_TENANT_ID="not-a-number")
        assert mcp_t._launcher_auth_provider(None) is None

    def test_deny_zero_tenant(self, launcher_env):
        launcher_env(MCP_LAUNCHER_TENANT_ID="0")
        assert mcp_t._launcher_auth_provider(None) is None

    def test_ignores_client_credential(self, launcher_env):
        """launcher 通道不接受客户端自声明身份（防伪造扩权）。"""
        launcher_env(MCP_LAUNCHER_TENANT_ID="5", MCP_LAUNCHER_USER_ID="3",
                     MCP_LAUNCHER_TASK_ID="server-task")
        cred = {"token": "whatever", "tenant_id": "999", "task_id": "other"}
        assert mcp_t._launcher_auth_provider(cred) == (5, 3, "server-task")


class TestResolveAuthProvider:

    def test_default_mode_is_token(self, monkeypatch):
        monkeypatch.delenv("MCP_AUTH_MODE", raising=False)
        assert mcp_t.resolve_auth_provider() is mcp_t._token_auth_provider

    def test_launcher_mode_selected(self, monkeypatch):
        monkeypatch.setenv("MCP_AUTH_MODE", "launcher")
        assert mcp_t.resolve_auth_provider() is mcp_t._launcher_auth_provider

    def test_unknown_mode_falls_back_to_token(self, monkeypatch):
        monkeypatch.setenv("MCP_AUTH_MODE", "something-else")
        assert mcp_t.resolve_auth_provider() is mcp_t._token_auth_provider


class TestNormalizeIdentity:

    def test_two_tuple_without_task_scope_rejected(self):
        assert mcp_t._normalize_identity((3, 4)) is None

    def test_three_tuple_with_task(self):
        assert mcp_t._normalize_identity((3, 4, "t1")) == (3, 4, "t1")

    def test_none_and_invalid(self):
        assert mcp_t._normalize_identity(None) is None
        assert mcp_t._normalize_identity((0, None)) is None
        assert mcp_t._normalize_identity(("x", None)) is None


# =====================================================================
# 端到端：经 McpServer 真实取授权任务包
# =====================================================================

class TestLauncherToolsCall:

    def test_get_task_package_without_client_credential(self, db, launcher_env):
        """标准客户端（无任何带外凭证）可真实取到授权任务包。"""
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        principal = _make_principal(db, t)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(t.id),
                     MCP_LAUNCHER_USER_ID=str(principal.id),
                     MCP_LAUNCHER_TASK_ID=pkg.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        resp = _call(srv, "get_task_package")
        assert "error" not in resp, resp.get("error")
        assert pkg.task_id in resp["result"]["content"][0]["text"]

    def test_client_declared_tenant_does_not_escalate(self, db, launcher_env):
        """客户端自声明 tenant_id=999 不改变服务端 env 身份。"""
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        principal = _make_principal(db, t)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(t.id),
                     MCP_LAUNCHER_USER_ID=str(principal.id),
                     MCP_LAUNCHER_TASK_ID=pkg.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        resp = _call(srv, "get_task_package",
                     meta={"credential": {"token": "x", "tenant_id": "999"}})
        assert "error" not in resp, resp.get("error")
        assert pkg.task_id in resp["result"]["content"][0]["text"]

    def test_cross_tenant_denied(self, db, launcher_env):
        """B 租户身份请求 A 租户任务包 → MCPScopeError 拒绝。"""
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, _, _, pkg_a = _make_task(db, ta, task_id="task_a")
        principal = _make_principal(db, tb)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(tb.id),
                     MCP_LAUNCHER_USER_ID=str(principal.id),
                     MCP_LAUNCHER_TASK_ID=pkg_a.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        resp = _call(srv, "get_task_package")
        assert "error" in resp
        assert resp["error"]["code"] == -32003
        assert "租户" in resp["error"]["message"]

    def test_missing_task_scope_denied(self, db, launcher_env):
        """未声明 MCP_LAUNCHER_TASK_ID → 无授权任务包 → Task Scope 拒绝。"""
        t = _make_tenant(db)
        _make_task(db, t)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(t.id))
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        resp = _call(srv, "get_task_package")
        assert "error" in resp

    def test_unconfigured_token_denied(self, db, launcher_env):
        launcher_env(MCP_AUTH_TOKEN=None)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        resp = _call(srv, "get_task_package")
        assert resp["error"]["code"] == -32001

    def test_no_secret_in_error_message(self, db, launcher_env):
        """错误消息不得泄漏 token。"""
        launcher_env(MCP_AUTH_TOKEN=None)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        resp = _call(srv, "get_task_package")
        msg = resp["error"]["message"]
        assert "test-token-value" not in msg
        assert "token" not in msg.lower().replace("credentials", "")

    def test_token_channel_behavior_unchanged(self, db, launcher_env):
        """token 通道（默认）行为零回归：仍要求每次调用携带凭证。"""
        launcher_env(MCP_AUTH_MODE="token", MCP_LAUNCHER_TENANT_ID=str(1))
        srv = mcp_t.McpServer(db, auth_provider=mcp_t.resolve_auth_provider())
        resp = _call(srv, "get_task_package")
        assert resp["error"]["code"] == -32001

    def test_missing_launcher_user_is_authentication_error(self, db, launcher_env):
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(t.id),
                     MCP_LAUNCHER_TASK_ID=pkg.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        resp = _call(srv, "get_task_package")
        _assert_auth_protocol_denied(resp)

    def test_forged_launcher_user_is_authentication_error(self, db, launcher_env):
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(t.id),
                     MCP_LAUNCHER_USER_ID="999999",
                     MCP_LAUNCHER_TASK_ID=pkg.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        resp = _call(srv, "get_task_package",
                     arguments={"user_id": "1", "tenant_id": str(t.id)})
        _assert_auth_protocol_denied(resp)

    def test_unbound_tenant_user_is_authentication_error(self, db, launcher_env):
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        _, principal = make_human_principal(db, t, "unbound-launcher", bind=False)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(t.id),
                     MCP_LAUNCHER_USER_ID=str(principal.id),
                     MCP_LAUNCHER_TASK_ID=pkg.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        _assert_auth_protocol_denied(_call(srv, "get_task_package"))

    def test_missing_identity_bridge_timestamp_is_authentication_error(self, db, launcher_env):
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        principal = _make_principal(db, t)
        binding = db.query(LegacyUserMembership).filter_by(
            tenant_id=t.id, tenant_user_id=principal.id).one()
        binding.bridge_bound_at = None
        db.commit()
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(t.id),
                     MCP_LAUNCHER_USER_ID=str(principal.id),
                     MCP_LAUNCHER_TASK_ID=pkg.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        _assert_auth_protocol_denied(_call(srv, "get_task_package"))

    def test_cross_tenant_principal_is_authentication_error(self, db, launcher_env):
        ta = _make_tenant(db, "auth-tenant-a")
        tb = _make_tenant(db, "auth-tenant-b")
        _, _, _, pkg_a = _make_task(db, ta, task_id="task-auth-a")
        principal_b = _make_principal(db, tb)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(ta.id),
                     MCP_LAUNCHER_USER_ID=str(principal_b.id),
                     MCP_LAUNCHER_TASK_ID=pkg_a.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        _assert_auth_protocol_denied(_call(srv, "get_task_package"))

    def test_missing_permission_is_authentication_error(self, db, launcher_env):
        t = _make_tenant(db)
        _, _, _, pkg = _make_task(db, t)
        _, principal = make_human_principal(db, t, "permissionless-launcher", grant=False)
        launcher_env(MCP_LAUNCHER_TENANT_ID=str(t.id),
                     MCP_LAUNCHER_USER_ID=str(principal.id),
                     MCP_LAUNCHER_TASK_ID=pkg.task_id)
        srv = mcp_t.McpServer(db, auth_provider=mcp_t._launcher_auth_provider)
        _assert_auth_protocol_denied(_call(srv, "get_task_package"))


def _assert_auth_protocol_denied(resp):
    assert resp["error"]["code"] == -32001, resp
    message = resp["error"]["message"]
    assert "Traceback" not in message
    assert "sqlite" not in message.lower()
    assert "SELECT" not in message
    assert "test-token-value" not in message
