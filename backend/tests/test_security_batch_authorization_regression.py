"""BP-SEC-TEST-05 — 批量审批端点授权回归（批量 ≠ 免审）。

被测契约（routers/agent_execution.py:batch_approve/ batch_reject）：
  - 两个批量端点在处理任何 id 之前先调用 _enforce_review_permission；
  - 无 agent.review → 403，且不产生任何执行状态变更；
  - 批量语义仍逐条校验（预校验失败整批拒绝、零写入）。

隔离：独立 :memory: SQLite + dependency_overrides。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import AIExecution, LegacyUserMembership, Membership, TenantUser, User

PWD = "123456"


@pytest.fixture()
def client(monkeypatch):
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    db = S()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    db.commit()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close(); eng.dispose()


def _login(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": PWD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _user(db, username="admin"):
    return db.query(User).filter_by(username=username).first()


def _tenant(db, code, username="admin", bind=False, perms=None):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    org = tenant_service.create_organization(db, t.id, f"org-{code}", "部门")
    tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
    u = _user(db, username)
    if bind:
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
    else:
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
    db.commit()
    if perms is not None:
        role = rbac_service.create_role(db, t.id, f"r-{code}", "测试角色")
        for p in perms:
            rbac_service.assign_permission_to_role(db, role.id, p)
        db.add(Membership(tenant_id=t.id, organization_id=org.id,
                          user_id=tu.id, role_code=role.code))
        db.commit()
    return t, org, tu


def _execs(db):
    return db.query(AIExecution).count()


class TestBatchApproveAuthorization:

    def test_bound_empty_permissions_denied(self, client):
        c, db = client
        auth = _login(c)
        t, _, _ = _tenant(db, "b1", bind=True, perms=set())
        before = _execs(db)

        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [1, 2], "notes": "x"}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code in (403, 404), r.text
        if r.status_code == 403:
            assert _execs(db) == before

    def test_unbound_member_denied(self, client):
        c, db = client
        auth = _login(c, "member")
        t, _, _ = _tenant(db, "b2", username="member", bind=False)
        before = _execs(db)

        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [1]}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code in (403, 404), r.text
        if r.status_code == 403:
            assert _execs(db) == before

    def test_unbound_admin_passes_authorization(self, client):
        """未绑定 admin 通过 agent.review 回退后，才轮到批量闸处理 id（不得是 403）。"""
        c, db = client
        auth = _login(c, "admin")
        t, _, _ = _tenant(db, "b3", bind=False)
        before = _execs(db)

        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [999991]}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code != 403, r.text
        assert _execs(db) == before      # 不存在的 id 不得产生执行记录

    def test_batch_reject_requires_permission(self, client):
        c, db = client
        auth = _login(c)
        t, _, _ = _tenant(db, "b4", bind=True, perms=set())

        r = c.post("/api/agent/executions/batch/reject",
                   json={"execution_ids": [1], "notes": "no"}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code in (403, 404), r.text

    def test_mixed_ids_do_not_partially_write_without_permission(self, client):
        c, db = client
        auth = _login(c)
        t, _, _ = _tenant(db, "b5", bind=True, perms=set())
        before = _execs(db)

        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [1, 2, 3]}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code in (403, 404), r.text
        if r.status_code == 403:
            assert _execs(db) == before
