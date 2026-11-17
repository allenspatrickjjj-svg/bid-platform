"""BP-SEC-F2-07 — Tender Document 创建授权专项测试。

缺陷：`POST /api/tenders/{tid}/documents` 仅校验租户成员，缺 `tender.write`。
修复：解析租户后调用 `_require_project_permission(..., "tender.write")`，
      写入与审计均使用解析后的 tenant_id。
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
from models import (LegacyUserMembership, Membership, Tender, TenderDocument, User)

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


def _tender(db, tenant_id, code="TD1"):
    t = Tender(tenant_id=tenant_id, title="TT", code=code)
    db.add(t); db.commit(); db.refresh(t)
    return t


def _count(db):
    return db.query(TenderDocument).count()


class TestTenderDocumentAuthorization:

    def test_member_with_empty_permissions_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "d1", perms=set())
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/documents",
                   json={"tenant_id": t.id, "title": "越权文档"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before == 0

    def test_member_with_unrelated_permission_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "d2", perms={"project.write", "project.read"})
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/documents",
                   json={"tenant_id": t.id, "title": "缺 tender.write"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before

    def test_non_member_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "d3", perms={"tender.write"})
        t2 = _tenant(db, None, "d4")
        td = _tender(db, t2.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/documents",
                   json={"tenant_id": t2.id, "title": "跨租户"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _count(db) == before

    def test_cross_tenant_resource_id_rejected(self, client):
        """成员身份合法、权限也够，但 tender 属别的租户 → 服务层拒绝且零写入。"""
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "d5", perms={"tender.write"})
        t2 = _tenant(db, None, "d6")
        td_other = _tender(db, t2.id, "TD-OTHER")
        before = _count(db)

        r = c.post(f"/api/tenders/{td_other.id}/documents",
                   json={"tenant_id": t1.id, "title": "替换招标ID"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code in (400, 404), r.text
        assert _count(db) == before

    def test_member_with_tender_write_allowed(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "d7", perms={"tender.write"})
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenders/{td.id}/documents",
                   json={"tenant_id": t.id, "title": "合法文档", "file_type": "pdf"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert _count(db) == before + 1

        row = db.query(TenderDocument).filter_by(title="合法文档").first()
        assert row is not None
        assert row.tender_id == td.id and row.tenant_id == t.id

        rl = c.get(f"/api/tenders/{td.id}/documents?tenant_id={t.id}",
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert rl.status_code == 200
        assert any(x["id"] == row.id for x in rl.json())

    def test_bound_principal_ignores_legacy_admin_role(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "d8", perms=set())
        td = _tender(db, t.id)
        before = _count(db)
        u.role = "admin"; db.commit()

        r = c.post(f"/api/tenders/{td.id}/documents",
                   json={"tenant_id": t.id, "title": "回退尝试"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before
