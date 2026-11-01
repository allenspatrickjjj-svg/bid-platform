"""CTL-2 / D-06 — agent_execution 族端点租户推导契约测试。

Architecture Controller 裁决（docs/authorization-decisions-v1.2.md D-06）：
agent_execution 5 处端点与 agent_optimization 7 处端点的租户上下文改用平台
canonical 依赖 ``require_legacy_tenant``——显式 ``X-Tenant-ID`` 请求头 +
活跃租户成员校验（fail closed），替换原「当前用户首个 LegacyUserMembership」
无排序推导（多成员用户语义歧义）。

依赖本身的 403/404 语义由 tests/test_security_tenant_auth.py 全面锁定；
本文件锁定 **agent_execution 端点到该依赖的接线**（缺陷原所在）：

1. 多成员用户 + 未指定 X-Tenant-ID → 403（歧义不猜，禁静默取首个）；
2. 指定非成员租户 → 404（不泄露租户存在性）；
3. 指定成员租户 → 200（正常解析）；
4. 单一成员用户 + 未指定 → 200（无歧义时保持可用）。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from agent_runtime.models import AgentDefinition, AgentTask
from auth import hash_password
from database import Base, get_db
from governance_helpers import auth, bootstrap_platform_admin, create_tenant, login
from models import LegacyUserMembership, User


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _make_user(db, username: str, tenant_ids: list[int]) -> User:
    """建用户并同批落 membership（避开 before_flush 守卫抢 id）。"""
    user = User(username=username, name=username, role="member",
                title="契约测试", password_hash=hash_password("123456"))
    db.add(user)
    for tid in tenant_ids:
        db.add(LegacyUserMembership(user=user, tenant_id=tid, role_code="member"))
    db.commit()
    return user


def _make_task(db, tenant_id: int) -> int:
    adef = AgentDefinition(tenant_id=tenant_id, name="bid_analysis")
    db.add(adef)
    db.commit()
    task = AgentTask(tenant_id=tenant_id, agent_id=adef.id, status="WAITING_HUMAN",
                     request_id=str(uuid.uuid4()))
    db.add(task)
    db.commit()
    return task.id


class TestAgentExecutionTenantContract:

    def test_multi_member_without_header_fails_closed_403(self, client, monkeypatch):
        """多成员用户未指定租户 → 403：歧义不猜（原 .first() 缺陷的行为反转）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "ct2a", "租户CT2A")
        tid2 = create_tenant(c, tok, "ct2b", "租户CT2B")
        _make_user(db, "ct2multi", [tid1, tid2])
        task_id = _make_task(db, tid1)

        r = c.get(f"/api/agent/executions/{task_id}",
                  headers=auth(login(c, "ct2multi")))
        assert r.status_code == 403, r.text
        assert "租户" in r.json()["detail"]

    def test_non_member_tenant_header_denied_404(self, client, monkeypatch):
        """指定非成员租户 → 404：不泄露租户存在性。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "ct2c", "租户CT2C")
        tid2 = create_tenant(c, tok, "ct2d", "租户CT2D")
        _make_user(db, "ct2member1", [tid1])
        task_id = _make_task(db, tid1)

        r = c.get(f"/api/agent/executions/{task_id}",
                  headers={**auth(login(c, "ct2member1")), "X-Tenant-ID": str(tid2)})
        assert r.status_code == 404, r.text
        assert r.json()["detail"] == "租户或资源不存在"

    def test_member_tenant_header_resolves_200(self, client, monkeypatch):
        """指定成员租户 → 200：显式选择已授权租户可正常解析。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "ct2e", "租户CT2E")
        _make_user(db, "ct2member2", [tid1])
        task_id = _make_task(db, tid1)

        r = c.get(f"/api/agent/executions/{task_id}",
                  headers={**auth(login(c, "ct2member2")), "X-Tenant-ID": str(tid1)})
        assert r.status_code == 200, r.text
        assert r.json()["execution_id"] == task_id
        assert r.json()["human_gate"]["can_reject"] is True

    def test_single_member_without_header_resolves_200(self, client, monkeypatch):
        """单一成员用户未指定 → 200：无歧义时保持可用（不破坏既有前端调用）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "ct2f", "租户CT2F")
        _make_user(db, "ct2single", [tid1])
        task_id = _make_task(db, tid1)

        r = c.get(f"/api/agent/executions/{task_id}",
                  headers=auth(login(c, "ct2single")))
        assert r.status_code == 200, r.text
        assert r.json()["execution_id"] == task_id
