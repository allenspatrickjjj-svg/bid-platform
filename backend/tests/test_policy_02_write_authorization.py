"""BP-SEC-POLICY-02 — A1/A2/C2 写接口授权专项。

A1 POST /api/tenants/{tid}/tenders            → tender.write
A2 POST /api/tenders/{tid}/requirements       → tender.write
C2 POST /api/external-dispatch                → bid.agent.dispatch（仅 HTTP 人类路径）

拒绝场景同时断言 HTTP 与数据库计数；成功场景断言真实落库与归属。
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
from models import (LegacyUserMembership, Membership, Requirement, Tender, User)

PWD = "123456"


@pytest.fixture()
def client():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    db = S()
    rbac_service.ensure_system_rbac(db)
    u = User(username="probe", name="p", role="member",
             password_hash=hash_password(PWD), title="t")
    db.add(u); db.commit()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db, u
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close(); eng.dispose()


def _login(c):
    r = c.post("/api/auth/login", json={"username": "probe", "password": PWD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant(db, user=None, code="p1", perms=None):
    t = tenant_service.create_tenant(db, code, f"T{code}")
    org = tenant_service.create_organization(db, t.id, f"o-{code}", "d")
    db.commit()
    if user is not None:
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
        db.commit()
        if perms is not None:
            role = rbac_service.create_role(db, t.id, f"r-{code}", "测试角色")
            for p in perms:
                rbac_service.assign_permission_to_role(db, role.id, p)
            db.add(Membership(tenant_id=t.id, organization_id=org.id,
                              user_id=tu.id, role_code=role.code))
            db.commit()
    return t


def _tender(db, tenant_id, code="PT1"):
    t = Tender(tenant_id=tenant_id, title="TT", code=code)
    db.add(t); db.commit(); db.refresh(t)
    return t


class TestA1CreateTender:

    def test_empty_permissions_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "t1", perms=set())
        before = db.query(Tender).filter_by(tenant_id=t.id).count()

        r = c.post(f"/api/tenants/{t.id}/tenders", json={"title": "越权招标"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert db.query(Tender).filter_by(tenant_id=t.id).count() == before

    def test_non_member_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "t2", perms={"tender.write"})
        t9 = _tenant(db, None, "t3")
        before = db.query(Tender).count()

        r = c.post(f"/api/tenants/{t9.id}/tenders", json={"title": "跨租户"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert db.query(Tender).count() == before

    def test_tender_write_allowed(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "t4", perms={"tender.write"})
        before = db.query(Tender).count()

        r = c.post(f"/api/tenants/{t.id}/tenders",
                   json={"title": "合法招标", "code": "OK-1"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert db.query(Tender).count() == before + 1
        row = db.query(Tender).filter_by(code="OK-1").first()
        assert row is not None and row.tenant_id == t.id

    def test_bound_legacy_admin_cannot_bypass(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "t5", perms=set())
        u.role = "admin"; db.commit()
        before = db.query(Tender).count()

        r = c.post(f"/api/tenants/{t.id}/tenders", json={"title": "回退"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert db.query(Tender).count() == before


class TestA2AddRequirement:

    def test_empty_permissions_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "t6", perms=set())
        td = _tender(db, t.id)
        before = db.query(Requirement).count()

        r = c.post(f"/api/tenders/{td.id}/requirements",
                   json={"tenant_id": t.id, "name": "越权要求"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert db.query(Requirement).count() == before

    def test_tender_write_allowed(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "t7", perms={"tender.write"})
        td = _tender(db, t.id, "PT2")
        before = db.query(Requirement).count()

        r = c.post(f"/api/tenders/{td.id}/requirements",
                   json={"tenant_id": t.id, "name": "合法要求"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert db.query(Requirement).count() == before + 1
        row = db.query(Requirement).filter_by(name="合法要求").first()
        assert row is not None and row.tender_id == td.id and row.tenant_id == t.id

    def test_non_member_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "t8", perms={"tender.write"})
        t9 = _tenant(db, None, "t9")
        td = _tender(db, t9.id, "PT3")
        before = db.query(Requirement).count()

        r = c.post(f"/api/tenders/{td.id}/requirements",
                   json={"tenant_id": t9.id, "name": "跨租户"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert db.query(Requirement).count() == before


class TestC2CreateDispatch:

    def test_empty_permissions_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "d1", perms=set())

        r = c.post("/api/external-dispatch",
                   json={"tenant_id": t.id, "task_id": "x", "requested_by": "u"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text

    def test_non_member_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "d2", perms={"bid.agent.dispatch"})
        t9 = _tenant(db, None, "d3")

        r = c.post("/api/external-dispatch",
                   json={"tenant_id": t9.id, "task_id": "x", "requested_by": "u"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text

    def test_bound_legacy_admin_cannot_bypass(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "d4", perms=set())
        u.role = "admin"; db.commit()

        r = c.post("/api/external-dispatch",
                   json={"tenant_id": t.id, "task_id": "x", "requested_by": "u"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
