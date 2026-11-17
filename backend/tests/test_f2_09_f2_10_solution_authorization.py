"""BP-SEC-F2-09 / F2-10 — 方案创建与内置模板采纳授权专项。

F-09：`POST /api/tenants/{tid}/solutions`（handler 原无租户解析、无权限点）
F-10：`POST /api/solution-templates/builtin/{code}/adopt`（仅成员校验）
修复后两者均要求：目标租户成员 + `solution.write`。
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
from builtin_templates import list_builtin_templates
from database import Base, get_db
from models import LegacyUserMembership, Membership, Solution, Tender, User
from models_bid_knowledge import SolutionTemplate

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


def _tender(db, tenant_id, code="TS1"):
    t = Tender(tenant_id=tenant_id, title="TT", code=code)
    db.add(t); db.commit(); db.refresh(t)
    return t


def _count(db):
    return db.query(Solution).count()


def _tpl_count(db):
    return db.query(SolutionTemplate).count()


BUILTIN_CODE = list_builtin_templates()[0]["code"]


class TestSolutionCreateAuthorization:

    def test_empty_permissions_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s1", perms=set())
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenants/{t.id}/solutions",
                   json={"tender_id": td.id, "name": "越权方案"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before

    def test_unrelated_permission_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s2", perms={"project.write"})
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenants/{t.id}/solutions",
                   json={"tender_id": td.id, "name": "x"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before

    def test_non_member_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "s3", perms={"solution.write"})
        t2 = _tenant(db, None, "s4")
        td = _tender(db, t2.id)
        before = _count(db)

        r = c.post(f"/api/tenants/{t2.id}/solutions",
                   json={"tender_id": td.id, "name": "跨租户"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _count(db) == before

    def test_forged_tenant_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s5", perms={"solution.write"})
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post("/api/tenants/999999/solutions",
                   json={"tender_id": td.id, "name": "x"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 404, r.text
        assert _count(db) == before

    def test_cross_tenant_tender_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "s6", perms={"solution.write"})
        t2 = _tenant(db, None, "s7")
        td_other = _tender(db, t2.id, "TS-OTHER")
        before = _count(db)

        r = c.post(f"/api/tenants/{t1.id}/solutions",
                   json={"tender_id": td_other.id, "name": "x"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code in (400, 404), r.text
        assert _count(db) == before

    def test_solution_write_allowed(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s8", perms={"solution.write"})
        td = _tender(db, t.id)
        before = _count(db)

        r = c.post(f"/api/tenants/{t.id}/solutions",
                   json={"tender_id": td.id, "name": "合法方案"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert _count(db) == before + 1
        row = db.query(Solution).filter_by(name="合法方案").first()
        assert row is not None and row.tenant_id == t.id and row.tender_id == td.id

    def test_bound_principal_ignores_legacy_admin(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "s9", perms=set())
        td = _tender(db, t.id)
        u.role = "admin"; db.commit()
        before = _count(db)

        r = c.post(f"/api/tenants/{t.id}/solutions",
                   json={"tender_id": td.id, "name": "x"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _count(db) == before


class TestAdoptBuiltinAuthorization:

    def test_unauthenticated_denied(self, client):
        c, db, _ = client
        t = _tenant(db, None, "b1")
        r = c.post(f"/api/solution-templates/builtin/{BUILTIN_CODE}/adopt",
                   json={"tenant_id": t.id})
        assert r.status_code in (401, 403), r.text

    def test_empty_permissions_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "b2", perms=set())
        before = _tpl_count(db)

        r = c.post(f"/api/solution-templates/builtin/{BUILTIN_CODE}/adopt",
                   json={"tenant_id": t.id}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _tpl_count(db) == before

    def test_non_member_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "b3", perms={"solution.write"})
        t2 = _tenant(db, None, "b4")
        before = _tpl_count(db)

        r = c.post(f"/api/solution-templates/builtin/{BUILTIN_CODE}/adopt",
                   json={"tenant_id": t2.id}, headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _tpl_count(db) == before

    def test_solution_write_adopts(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "b5", perms={"solution.write"})
        before = _tpl_count(db)

        r = c.post(f"/api/solution-templates/builtin/{BUILTIN_CODE}/adopt",
                   json={"tenant_id": t.id}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert _tpl_count(db) == before + 1
        assert db.query(SolutionTemplate).filter_by(tenant_id=t.id).count() == 1

    def test_nonexistent_template_404(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "b6", perms={"solution.write"})
        before = _tpl_count(db)

        r = c.post("/api/solution-templates/builtin/no-such-code/adopt",
                   json={"tenant_id": t.id}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 404, r.text
        assert _tpl_count(db) == before

    def test_repeat_adopt_idempotent(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "b7", perms={"solution.write"})
        hdrs = {**auth, "X-Tenant-ID": str(t.id)}

        r1 = c.post(f"/api/solution-templates/builtin/{BUILTIN_CODE}/adopt",
                    json={"tenant_id": t.id}, headers=hdrs)
        assert r1.status_code == 200, r1.text
        after1 = _tpl_count(db)
        r2 = c.post(f"/api/solution-templates/builtin/{BUILTIN_CODE}/adopt",
                    json={"tenant_id": t.id}, headers=hdrs)
        assert r2.status_code == 200, r2.text
        assert _tpl_count(db) == after1      # 幂等：不重复插入
