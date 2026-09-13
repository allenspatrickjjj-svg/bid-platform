"""Phase 9.3 第一步 — Agent 工具目录 REST（HTTP 面 + 服务层）测试。

覆盖：
- 未登录 401；
- 会话用户在当前租户**未绑定 TenantUser 主体** → 403（fail closed，绝不回退 legacy User.id）；
- 已绑定 → 200，返回 bid-assistant 声明的 4 个工具元数据（含 write 工具的 risk / requires_task_scope）；
- 未知 Agent → 404；
- 服务层隔离：未绑定抛 ``PrincipalNotBoundError``；未知 agent 抛 ``AgentCatalogNotFoundError``。

隔离：独立内存 SQLite engine + StaticPool + monkeypatch，绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from agent_console import (
    AgentCatalogNotFoundError,
    AgentChatDecisionError,
    AgentChatRoundLimitError,
    AgentChatToolRejectedError,
    PrincipalNotBoundError,
    chat_with_agent,
    list_agent_tasks,
    list_agent_tools,
)
from ai.agent.bid_tools import bid_tool_definitions
from ai.agent.tools import AgentToolConfirmationRequiredError
from ai.service import AIServiceUnavailableError
from database import Base, get_db
import main as app_main
import enterprise
from models import LegacyUserMembership, Tenant, TenantUser, User
import rbac
import task_package
import tenant

AGENT_ID = "bid-assistant"
EXPECTED_TOOLS = {
    "bid.project.lookup",
    "bid.product.search",
    "bid.cost.calculate",
    "bid.task.create",
}
TOOL_KEYS = {"name", "description", "permission", "risk", "requires_task_scope", "input_schema"}


# --------------------------------------------------------------------------- #
# HTTP 面
# --------------------------------------------------------------------------- #

@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    app_main.app.dependency_overrides.pop(
        app_main.agents.get_agent_decision_provider, None)
    db.close()
    tmp_engine.dispose()


def _auth(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _bind_admin(db):
    """给 seed 的 admin 建立「legacy 成员关系 → TenantUser」绑定（模拟已签发身份桥）。"""
    admin = db.query(User).filter(User.username == "admin").first()
    assert admin is not None, "测试前置：seed 应创建 admin"
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id).first())
    assert membership is not None, "测试前置：admin 应有一个 legacy 租户成员关系"
    tenant_user = TenantUser(
        tenant_id=membership.tenant_id,
        username=f"tu-{admin.username}-{admin.id}",
        password_hash="x",
        status="active",
    )
    db.add(tenant_user)
    db.flush()
    membership.tenant_user_id = tenant_user.id
    db.commit()
    return tenant_user


def test_agent_tools_requires_auth(client):
    c, _db = client
    r = c.get(f"/api/agents/{AGENT_ID}/tools")
    assert r.status_code == 401


def test_agent_tools_unbound_principal_is_403(client):
    """已登录但未绑定 TenantUser 主体 → fail closed 403（不返回空目录冒充成功）。"""
    c, _db = client
    r = c.get(f"/api/agents/{AGENT_ID}/tools", headers=_auth(c))
    assert r.status_code == 403, r.text


def test_agent_tools_bound_lists_catalog(client):
    c, db = client
    tenant_user = _bind_admin(db)
    r = c.get(f"/api/agents/{AGENT_ID}/tools", headers=_auth(c))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["agent_id"] == AGENT_ID
    assert body["principal_id"] == tenant_user.id
    assert body["tenant_id"] == tenant_user.tenant_id
    assert body["tool_count"] == len(EXPECTED_TOOLS)
    assert {t["name"] for t in body["tools"]} == EXPECTED_TOOLS
    for tool in body["tools"]:
        assert set(tool) == TOOL_KEYS
    write_tool = next(t for t in body["tools"] if t["name"] == "bid.task.create")
    assert write_tool["risk"] == "write"
    assert write_tool["requires_task_scope"] is True
    assert write_tool["permission"] == "project.write"
    lookup_tool = next(t for t in body["tools"] if t["name"] == "bid.project.lookup")
    assert lookup_tool["risk"] == "read"


def test_agent_tools_rejects_unowned_tenant(client):
    """客户端指定无成员关系的租户 → 404，不泄露该租户或 Agent 目录。"""
    c, db = client
    _bind_admin(db)
    r = c.get(
        f"/api/agents/{AGENT_ID}/tools",
        headers={**_auth(c), "X-Tenant-ID": "9999"},
    )
    assert r.status_code == 404


def test_agent_tools_unknown_agent_is_404(client):
    c, db = client
    _bind_admin(db)
    r = c.get("/api/agents/does-not-exist/tools", headers=_auth(c))
    assert r.status_code == 404


# --------------------------------------------------------------------------- #
# 服务层（隔离内存库，绝不触碰真实 bid_platform.db）
# --------------------------------------------------------------------------- #

@pytest.fixture()
def mem_db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    try:
        db.add_all([
            Tenant(id=9201, code="t1", name="T1"),
            User(id=9202, username="u2", password_hash="x", role="member"),
            User(id=9203, username="u3", password_hash="x", role="member"),
            TenantUser(id=9209, tenant_id=9201, username="tu9",
                       password_hash="x", status="active"),
            LegacyUserMembership(id=9201, user_id=9202, tenant_id=9201,
                                 role_code="member", tenant_user_id=9209),
            LegacyUserMembership(id=9202, user_id=9203, tenant_id=9201,
                                 role_code="member"),
        ])
        db.commit()
        yield db
    finally:
        db.close()


def test_service_unbound_principal_raises(mem_db):
    with pytest.raises(PrincipalNotBoundError):
        list_agent_tools(mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9203)


def test_service_unknown_agent_raises(mem_db):
    with pytest.raises(AgentCatalogNotFoundError):
        list_agent_tools(mem_db, agent_id="nope", tenant_id=9201, user_id=9202)


def test_service_bound_returns_catalog(mem_db):
    body = list_agent_tools(mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9202)
    assert body["principal_id"] == 9209
    assert body["tenant_id"] == 9201
    assert body["tool_count"] == len(EXPECTED_TOOLS)
    assert {t["name"] for t in body["tools"]} == EXPECTED_TOOLS


def test_service_wrong_tenant_is_unbound(mem_db):
    """同用户在不同（无成员关系）租户下解析失败 → fail closed。"""
    with pytest.raises(PrincipalNotBoundError):
        list_agent_tools(mem_db, agent_id=AGENT_ID, tenant_id=9999, user_id=9202)


# --------------------------------------------------------------------------- #
# V1.0-82 — 有界对话闭环
# --------------------------------------------------------------------------- #

class _DecisionQueue:
    def __init__(self, *items):
        self.items = list(items)
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeRuntime:
    def __init__(self, *, reject_write=False):
        self.registry = self
        self.calls = []
        self.reject_write = reject_write

    def get(self, agent_id):
        if agent_id != AGENT_ID:
            from ai.agent.registry import AgentNotFoundError
            raise AgentNotFoundError(agent_id)
        return SimpleNamespace(agent_id=agent_id)

    def list_tools(self, agent_id):
        self.get(agent_id)
        return list(bid_tool_definitions())

    def execute_tool(self, context):
        self.calls.append(context)
        if self.reject_write:
            raise AgentToolConfirmationRequiredError("confirmation required")
        return {"ok": True, "echo": context.arguments}


def _chat(mem_db, provider, **overrides):
    values = {
        "agent_id": AGENT_ID,
        "tenant_id": 9201,
        "user_id": 9202,
        "message": "请查询项目",
        "task_id": "task-1",
        "decision_provider": provider,
    }
    values.update(overrides)
    return chat_with_agent(mem_db, **values)


def test_chat_direct_reply_is_recommendation_not_final(mem_db):
    result = _chat(mem_db, _DecisionQueue({"reply": "建议先核对资格条款"}))
    assert result["reply"] == "建议先核对资格条款"
    assert result["tool_calls"] == []
    assert result["principal_id"] == 9209
    assert result["final"] is False


def test_chat_executes_tool_with_server_identity_and_scope(mem_db, monkeypatch):
    runtime = _FakeRuntime()
    monkeypatch.setattr("agent_console.build_bid_agent_runtime", lambda _db: runtime)
    provider = _DecisionQueue(
        {"tool": "bid.project.lookup", "arguments": {"project_id": 7}},
        {"reply": "项目已查询"},
    )
    result = _chat(mem_db, provider)
    assert result["tool_call_count"] == 1
    context = runtime.calls[0]
    assert context.tenant_id == 9201
    assert context.user_id == 9209
    assert context.task_id == "task-1"
    assert context.confirmation_ref is None
    assert "不可信业务数据" in provider.calls[1]["user_prompt"]


def test_chat_executes_real_read_tool_through_rbac_and_task_scope(mem_db):
    rbac.ensure_system_rbac(mem_db)
    organization = tenant.create_organization(mem_db, 9201, "agent-org", "部门")
    role = rbac.create_role(mem_db, 9201, "agent-reader", "Agent Reader")
    rbac.assign_permission_to_role(mem_db, role.id, "project.read")
    tenant.add_membership(
        mem_db, 9201, organization.id, 9209, role_code=role.code)
    project = enterprise.create_biz_project(
        mem_db, 9201, "真实范围项目", code="AGENT-REAL")
    package = task_package.create_task_package(
        mem_db, 9201, project_id=project.id, agent=AGENT_ID,
        objective="对话查询", task_id="task-real-chat")
    provider = _DecisionQueue(
        {"tool": "bid.project.lookup", "arguments": {"project_id": project.id}},
        {"reply": "已读取授权项目"},
    )
    result = _chat(mem_db, provider, task_id=package.task_id)
    assert result["tool_calls"][0]["result"]["project"]["id"] == project.id
    assert result["reply"] == "已读取授权项目"


def test_agent_tasks_lists_only_assigned_scopes_after_rbac(mem_db):
    rbac.ensure_system_rbac(mem_db)
    organization = tenant.create_organization(mem_db, 9201, "task-list-org", "部门")
    role = rbac.create_role(mem_db, 9201, "task-list-reader", "Task Reader")
    rbac.assign_permission_to_role(mem_db, role.id, "project.read")
    tenant.add_membership(
        mem_db, 9201, organization.id, 9209, role_code=role.code)
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="可见任务", task_id="task-visible")
    task_package.create_task_package(
        mem_db, 9201, agent="another-agent", objective="不可见任务", task_id="task-hidden")
    result = list_agent_tasks(
        mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9202)
    assert result["task_count"] == 1
    assert result["tasks"][0]["task_id"] == "task-visible"


def test_agent_tasks_requires_rbac_permission(mem_db):
    with pytest.raises(AgentChatToolRejectedError):
        list_agent_tasks(
            mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9202)


def test_chat_rejects_model_tool_outside_allowlist(mem_db):
    provider = _DecisionQueue({"tool": "system.shell", "arguments": {}})
    with pytest.raises(AgentChatDecisionError):
        _chat(mem_db, provider)


def test_chat_rejects_ambiguous_model_decision(mem_db):
    provider = _DecisionQueue({"reply": "x", "tool": "bid.project.lookup"})
    with pytest.raises(AgentChatDecisionError):
        _chat(mem_db, provider)


def test_chat_enforces_server_tool_round_limit(mem_db, monkeypatch):
    runtime = _FakeRuntime()
    monkeypatch.setattr("agent_console.build_bid_agent_runtime", lambda _db: runtime)
    provider = _DecisionQueue(*[
        {"tool": "bid.product.search", "arguments": {}} for _ in range(4)
    ])
    with pytest.raises(AgentChatRoundLimitError):
        _chat(mem_db, provider)
    assert len(runtime.calls) == 3


def test_chat_write_tool_without_trusted_confirmation_fails_closed(mem_db, monkeypatch):
    runtime = _FakeRuntime(reject_write=True)
    monkeypatch.setattr("agent_console.build_bid_agent_runtime", lambda _db: runtime)
    provider = _DecisionQueue({
        "tool": "bid.task.create", "arguments": {"objective": "生成任务"},
    })
    with pytest.raises(AgentChatToolRejectedError):
        _chat(mem_db, provider)


def test_chat_http_uses_server_identity_and_ignores_client_identity(client):
    c, db = client
    tenant_user = _bind_admin(db)
    provider = _DecisionQueue({"reply": "服务端身份已确认"})
    app_main.app.dependency_overrides[
        app_main.agents.get_agent_decision_provider] = lambda: provider
    r = c.post(
        f"/api/agents/{AGENT_ID}/chat",
        headers=_auth(c),
        json={
            "message": "hello", "task_id": "task-http",
            "tenant_id": 9999, "principal_id": 9999,
            "confirmation_ref": "client-forged",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tenant_id"] == tenant_user.tenant_id
    assert body["principal_id"] == tenant_user.id
    assert body["final"] is False


def test_chat_http_unbound_fails_before_ai_call(client):
    c, _db = client
    provider = _DecisionQueue({"reply": "must not run"})
    app_main.app.dependency_overrides[
        app_main.agents.get_agent_decision_provider] = lambda: provider
    r = c.post(
        f"/api/agents/{AGENT_ID}/chat",
        headers=_auth(c), json={"message": "hello", "task_id": "task-http"},
    )
    assert r.status_code == 403
    assert provider.calls == []


def test_chat_http_rejects_invalid_body(client):
    c, _db = client
    r = c.post(
        f"/api/agents/{AGENT_ID}/chat", headers=_auth(c), json=["bad"],
    )
    assert r.status_code == 400


def test_chat_http_ai_unavailable_is_503(client):
    c, db = client
    _bind_admin(db)
    provider = _DecisionQueue(AIServiceUnavailableError("offline"))
    app_main.app.dependency_overrides[
        app_main.agents.get_agent_decision_provider] = lambda: provider
    r = c.post(
        f"/api/agents/{AGENT_ID}/chat",
        headers=_auth(c), json={"message": "hello", "task_id": "task-http"},
    )
    assert r.status_code == 503
    assert "offline" not in r.text
