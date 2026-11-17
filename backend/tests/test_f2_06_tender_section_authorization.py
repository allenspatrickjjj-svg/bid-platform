"""BP-SEC-F2-06 — Tender Section 创建授权专项测试（F-06-03）。

缺陷：`POST /api/tenders/{tid}/sections` 只校验租户成员，缺 `tender.write`。
修复：handler 首行解析租户后调用 `_require_project_permission(..., "tender.write")`，
      写入与审计均使用解析后的 tenant_id。

拒绝场景同时断言 HTTP 状态与数据库行数；
成功场景断言真实持久化与租户/招标归属。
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
from models import (LegacyUserMembership, Membership, Tender, TenderSection, User)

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


def _tenant(db, user=None, code="t1", perms=None):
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


def _tender(db, tenant_id, code="TC1"):
    t = Tender(tenant_id=tenant_id, title="TT", code=code)
    db.add(t); db.commit(); db.refresh(t)
    return t


def _count(db):
    return db.query(TenderSection).count()


class TestSectionAuthorization:

    def test_member_with_empty_permissions_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s1", perms=set())
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/sections",
                   json={"tenant_id": t.id, "title": "越权章节"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before == 0

    def test_member_with_other_permission_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s2", perms={"project.write", "project.read"})
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/sections",
                   json={"tenant_id": t.id, "title": "缺 tender.write"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before

    def test_bound_principal_ignores_legacy_admin_role(self, client):
        """已绑定主体即使 legacy_role=admin，也不得回退放行。"""
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s3", perms=set())
        td = _tender(db, t.id)
        before = _count(db)
        u.role = "admin"; db.commit()

        r = c.post(f"/api/tenders/{td.id}/sections",
                   json={"tenant_id": t.id, "title": "回退尝试"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before

    def test_member_with_tender_write_allowed(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s4", perms={"tender.write"})
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/sections",
                   json={"tenant_id": t.id, "title": "合法章节"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert _count(db) == before + 1
        row = db.query(TenderSection).filter_by(title="合法章节").first()
        assert row is not None and row.tender_id == td.id and row.tenant_id == t.id

        rl = c.get(f"/api/tenders/{td.id}/sections?tenant_id={t.id}",
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert rl.status_code == 200
        assert any(s["id"] == row.id for s in rl.json())

    def test_non_member_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "s5", perms={"tender.write"})
        t2 = _tenant(db, None, "s6")
        td = _tender(db, t2.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/sections",
                   json={"tenant_id": t2.id, "title": "跨租户"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _count(db) == before

    def test_forged_nonexistent_tenant_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "s7", perms={"tender.write"})
        td = _tender(db, t1.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/sections",
                   json={"tenant_id": 999999, "title": "伪造租户"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _count(db) == before

    def test_legacy_admin_still_allowed(self, client):
        """回归保护：未绑定 legacy admin 沿用既有回退语义，不得被本次收紧误伤。"""
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, None, "s8")
        td = _tender(db, t.id)
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
        u.role = "admin"; db.commit()
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/sections",
                   json={"tenant_id": t.id, "title": "legacy admin"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert _count(db) == before + 1
