"""Phase 9.4 — 写工具可信人工确认机制测试。

覆盖（服务层 + HTTP 面）：
- 签发：未绑定主体 403 语义 / 缺 RBAC 拒绝 / 只读工具拒绝 / 参数 Schema 校验 /
  Task Scope 未授权给 Agent 拒绝 / 正常签发（TTL + 参数快照 + issue 审计）；
- 执行：正常消费（真实创建 pending Job）+ consume 审计 / 单次使用 / 跨主体拒绝 /
  过期拒绝 / 未知凭据拒绝 / 跨 Agent 拒绝；
- 迁移：由 test_alembic_migration 的 57 表零漂移守卫覆盖。

隔离：独立内存 SQLite engine + StaticPool + monkeypatch，绝不触碰真实 bid_platform.db
（遵循 tests/test_test_isolation.py 红线；局部引擎变量必须叫 tmp_engine）。
"""
from __future__ import annotations

import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from agent_confirmation import (
    AgentConfirmationInputError,
    AgentConfirmationRejectedError,
    execute_confirmed,
    issue_confirmation,
)
from agent_console import PrincipalNotBoundError
from database import Base, get_db
import main as app_main
import job
import models
import rbac
import task_package
import tenant
from models import LegacyUserMembership, Tenant, TenantUser, User

AGENT_ID = "bid-assistant"
WRITE_TOOL = "bid.task.create"
READ_TOOL = "bid.project.lookup"
VALID_ARGUMENTS = {"objective": "生成资格核对建议", "capability": "analysis", "priority": 5}


# --------------------------------------------------------------------------- #
# 夹具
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
        tmp_engine.dispose()


def _grant_write(db, tenant_id: int, tenant_user_id: int) -> None:
    """给指定租户的 TenantUser 授予 project.write 并挂入组织。"""
    rbac.ensure_system_rbac(db)
    organization = tenant.create_organization(db, tenant_id, "conf-org", "部门")
    role = rbac.create_role(db, tenant_id, "agent-writer", "Agent Writer")
    rbac.assign_permission_to_role(db, role.id, "project.write")
    tenant.add_membership(
        db, tenant_id, organization.id, tenant_user_id, role_code=role.code)


def _issue(db, user_id=9202, tool=WRITE_TOOL, task_id="task-conf", **overrides):
    values = {
        "agent_id": AGENT_ID, "tenant_id": 9201, "user_id": user_id,
        "tool_name": tool, "task_id": task_id, "arguments": dict(VALID_ARGUMENTS),
    }
    values.update(overrides)
    return issue_confirmation(db, **values)


# --------------------------------------------------------------------------- #
# 签发
# --------------------------------------------------------------------------- #

def test_issue_requires_bound_principal(mem_db):
    """user 9203 有成员关系但未绑定 TenantUser → fail closed。"""
    with pytest.raises(PrincipalNotBoundError):
        _issue(mem_db, user_id=9203)


def test_issue_requires_rbac_permission(mem_db):
    with pytest.raises(AgentConfirmationRejectedError):
        _issue(mem_db)


def test_issue_rejects_readonly_tool(mem_db):
    _grant_write(mem_db, 9201, 9209)
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="只读确认", task_id="task-conf")
    with pytest.raises(AgentConfirmationInputError):
        _issue(mem_db, tool=READ_TOOL)


def test_issue_validates_arguments_against_schema(mem_db):
    _grant_write(mem_db, 9201, 9209)
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="参数校验", task_id="task-conf")
    with pytest.raises(AgentConfirmationInputError):
        _issue(mem_db, arguments={"priority": 1})          # 缺 objective
    with pytest.raises(AgentConfirmationInputError):
        _issue(mem_db, arguments={"objective": "x", "extra": 1})  # additionalProperties=False


def test_issue_rejects_scope_assigned_to_other_agent(mem_db):
    _grant_write(mem_db, 9201, 9209)
    task_package.create_task_package(
        mem_db, 9201, agent="another-agent", objective="他人任务", task_id="task-conf")
    with pytest.raises(AgentConfirmationRejectedError):
        _issue(mem_db)


def test_issue_happy_path_snapshots_arguments_and_audits(mem_db):
    _grant_write(mem_db, 9201, 9209)
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="创建任务", task_id="task-conf")
    body = _issue(mem_db)
    assert body["status"] == "issued"
    assert body["agent_id"] == AGENT_ID
    assert body["tool_name"] == WRITE_TOOL
    assert body["ttl_seconds"] > 0
    assert body["arguments"] == VALID_ARGUMENTS

    record = (mem_db.query(models.AgentConfirmation)
              .filter(models.AgentConfirmation.confirmation_id == body["confirmation_id"])
              .one())
    assert record.status == "issued"
    assert record.principal_id == 9209
    assert "生成资格核对建议" in record.arguments_json
    assert datetime.datetime.fromisoformat(record.expires_at) > datetime.datetime.fromisoformat(record.issued_at)
    events = (mem_db.query(models.AgentConfirmationEvent)
              .filter(models.AgentConfirmationEvent.confirmation_id == record.confirmation_id)
              .all())
    assert [item.action for item in events] == ["issue"]


# --------------------------------------------------------------------------- #
# 执行
# --------------------------------------------------------------------------- #

def _issue_and_reload(db):
    body = _issue(db)
    return (db.query(models.AgentConfirmation)
            .filter(models.AgentConfirmation.confirmation_id == body["confirmation_id"])
            .one())


def test_execute_happy_path_creates_pending_job_and_audits(mem_db):
    _grant_write(mem_db, 9201, 9209)
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="创建任务", task_id="task-conf")
    result = execute_confirmed(
        mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9202,
        confirmation_id=_issue_and_reload(mem_db).confirmation_id)
    assert result["final"] is False
    assert result["tool_name"] == WRITE_TOOL
    assert result["result"]["final"] is False
    job_id = result["result"]["job_id"]
    created = mem_db.query(job.AIJob).filter(job.AIJob.id == job_id).one()
    assert created.status == job.PENDING
    record = (mem_db.query(models.AgentConfirmation)
              .filter(models.AgentConfirmation.confirmation_id == result["confirmation_id"])
              .one())
    assert record.status == "consumed"
    assert record.consumed_at is not None
    actions = [item.action for item in (mem_db.query(models.AgentConfirmationEvent)
              .filter(models.AgentConfirmationEvent.confirmation_id == record.confirmation_id)
              .all())]
    assert actions == ["issue", "consume"]


def test_execute_is_single_use(mem_db):
    _grant_write(mem_db, 9201, 9209)
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="单次使用", task_id="task-conf")
    confirmation_id = _issue_and_reload(mem_db).confirmation_id
    execute_confirmed(mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9202,
                      confirmation_id=confirmation_id)
    with pytest.raises(AgentConfirmationRejectedError):
        execute_confirmed(mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9202,
                          confirmation_id=confirmation_id)


def test_execute_rejects_cross_principal(mem_db):
    """凭据绑定签发主体本人；换主体执行一律拒绝（不泄露归属细节之外的语义）。"""
    _grant_write(mem_db, 9201, 9209)
    # 给 user 9203 绑定另一个 TenantUser（同租户、同权限），模拟第二个合法主体。
    other = TenantUser(id=9210, tenant_id=9201, username="tu10",
                       password_hash="x", status="active")
    mem_db.add(other)
    membership = (mem_db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == 9203,
                          LegacyUserMembership.tenant_id == 9201)
                  .first())
    membership.tenant_user_id = 9210
    mem_db.commit()
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="跨主体", task_id="task-conf")
    confirmation_id = _issue_and_reload(mem_db).confirmation_id
    with pytest.raises(AgentConfirmationRejectedError):
        execute_confirmed(mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9203,
                          confirmation_id=confirmation_id)


def test_execute_rejects_expired(mem_db):
    _grant_write(mem_db, 9201, 9209)
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="过期", task_id="task-conf")
    record = _issue_and_reload(mem_db)
    record.expires_at = (datetime.datetime.now() - datetime.timedelta(seconds=1)
                         ).isoformat(timespec="seconds")
    mem_db.commit()
    with pytest.raises(AgentConfirmationRejectedError):
        execute_confirmed(mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9202,
                          confirmation_id=record.confirmation_id)
    reloaded = (mem_db.query(models.AgentConfirmation)
                .filter(models.AgentConfirmation.id == record.id).one())
    assert reloaded.status == "expired"


def test_execute_rejects_unknown_confirmation(mem_db):
    _grant_write(mem_db, 9201, 9209)
    with pytest.raises(AgentConfirmationRejectedError):
        execute_confirmed(mem_db, agent_id=AGENT_ID, tenant_id=9201, user_id=9202,
                          confirmation_id="deadbeef" * 4)


def test_execute_rejects_other_agent(mem_db):
    _grant_write(mem_db, 9201, 9209)
    task_package.create_task_package(
        mem_db, 9201, agent=AGENT_ID, objective="跨 Agent", task_id="task-conf")
    confirmation_id = _issue_and_reload(mem_db).confirmation_id
    with pytest.raises(AgentConfirmationRejectedError):
        execute_confirmed(mem_db, agent_id="other-agent", tenant_id=9201,
                          user_id=9202, confirmation_id=confirmation_id)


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
    db.close()
    tmp_engine.dispose()


def _auth(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _prepare_write_scope(db):
    """给 seed 的 admin 绑定 TenantUser + 授予 project.write + 建授权任务范围。"""
    admin = db.query(User).filter(User.username == "admin").first()
    assert admin is not None
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id).one())
    tenant_user = db.query(TenantUser).filter(
        TenantUser.id == membership.tenant_user_id).first()
    if tenant_user is None:
        tenant_user = TenantUser(
            tenant_id=membership.tenant_id,
            username=f"tu-{admin.username}-{admin.id}",
            password_hash="x", status="active")
        db.add(tenant_user)
        db.flush()
        membership.tenant_user_id = tenant_user.id
        db.commit()
    _grant_write(db, membership.tenant_id, tenant_user.id)
    task_package.create_task_package(
        db, membership.tenant_id, agent=AGENT_ID,
        objective="HTTP 确认", task_id="task-http-conf")
    return tenant_user


def test_confirmation_endpoints_require_auth(client):
    c, _db = client
    assert c.post(f"/api/agents/{AGENT_ID}/confirmations", json={}).status_code == 401
    assert c.post(f"/api/agents/{AGENT_ID}/executions", json={}).status_code == 401


def test_confirmation_http_roundtrip(client):
    c, db = client
    _prepare_write_scope(db)
    headers = _auth(c)
    r = c.post(f"/api/agents/{AGENT_ID}/confirmations", headers=headers, json={
        "tool": WRITE_TOOL, "task_id": "task-http-conf",
        "arguments": {"objective": "HTTP 创建任务"},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "issued"
    assert body["tool_name"] == WRITE_TOOL

    r2 = c.post(f"/api/agents/{AGENT_ID}/executions", headers=headers,
                json={"confirmation_id": body["confirmation_id"]})
    assert r2.status_code == 200, r2.text
    assert r2.json()["result"]["final"] is False

    # 单次使用：第二次执行 403
    r3 = c.post(f"/api/agents/{AGENT_ID}/executions", headers=headers,
                json={"confirmation_id": body["confirmation_id"]})
    assert r3.status_code == 403


def test_confirmation_http_rejects_missing_fields(client):
    c, db = client
    _prepare_write_scope(db)
    headers = _auth(c)
    r = c.post(f"/api/agents/{AGENT_ID}/confirmations", headers=headers,
               json={"tool": WRITE_TOOL})
    assert r.status_code == 400, r.text
    r2 = c.post(f"/api/agents/{AGENT_ID}/executions", headers=headers, json={})
    assert r2.status_code == 400, r2.text


def test_confirmation_http_unknown_agent_is_404(client):
    c, db = client
    _prepare_write_scope(db)
    r = c.post("/api/agents/does-not-exist/confirmations", headers=_auth(c),
               json={"tool": WRITE_TOOL, "task_id": "task-http-conf",
                     "arguments": dict(VALID_ARGUMENTS)})
    assert r.status_code == 404
