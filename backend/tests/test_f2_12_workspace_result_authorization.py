"""BP-SEC-F2-12 — rescore / process_result 的租户与权限闸回归。

两个 handler 修复前均把 payload['tenant_id'] 直传服务层（与 F2-11 同型）。
修复后：会话租户解析 + solution.write + 服务/审计统一使用解析值。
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
from models import LegacyUserMembership, Membership, ScoreSimulation, Solution, Tender, User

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


def _tenant(db, user=None, code="f1", perms=None):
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


def _solution(db, tenant_id, code="S"):
    td = Tender(tenant_id=tenant_id, title="T", code=f"T-{code}")
    db.add(td); db.commit()
    s = Solution(tenant_id=tenant_id, tender_id=td.id, name=code)
    db.add(s); db.commit(); db.refresh(s)
    return s


def _sims(db):
    return db.query(ScoreSimulation).count()


class TestRescore:
    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "r1", perms=set()); s = _solution(db, t.id)
        before = _sims(db)
        r = c.post(f"/api/solutions/{s.id}/rescore", json={"tenant_id": t.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _sims(db) == before

    def test_unrelated_permission_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "r2", perms={"project.write"}); s = _solution(db, t.id)
        before = _sims(db)
        r = c.post(f"/api/solutions/{s.id}/rescore", json={"tenant_id": t.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _sims(db) == before

    def test_non_member_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "r3", perms={"solution.write"})
        t9 = _tenant(db, None, "r4"); s = _solution(db, t9.id, "V1")
        before = _sims(db)
        r = c.post(f"/api/solutions/{s.id}/rescore", json={"tenant_id": t9.id},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _sims(db) == before

    def test_forged_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "r5", perms={"solution.write"}); s = _solution(db, t.id)
        before = _sims(db)
        r = c.post(f"/api/solutions/{s.id}/rescore", json={"tenant_id": 999999},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 404, r.text
        assert _sims(db) == before

    def test_bound_legacy_admin_cannot_bypass(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "r6", perms=set()); s = _solution(db, t.id)
        u.role = "admin"; db.commit()
        before = _sims(db)
        r = c.post(f"/api/solutions/{s.id}/rescore", json={"tenant_id": t.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _sims(db) == before

    def test_solution_write_allowed(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "r7", perms={"solution.write"}); s = _solution(db, t.id)
        before = _sims(db)
        r = c.post(f"/api/solutions/{s.id}/rescore", json={"tenant_id": t.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert _sims(db) == before + 1


class TestProcessResult:
    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "p1", perms=set())
        r = c.post("/api/jobs/1/process", json={"tenant_id": t.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text

    def test_unrelated_permission_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "p2", perms={"project.read"})
        r = c.post("/api/jobs/1/process", json={"tenant_id": t.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text

    def test_non_member_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "p3", perms={"solution.write"})
        t9 = _tenant(db, None, "p4")
        r = c.post("/api/jobs/1/process", json={"tenant_id": t9.id},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text

    def test_forged_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "p5", perms={"solution.write"})
        r = c.post("/api/jobs/1/process", json={"tenant_id": 999999},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 404, r.text

    def test_bound_legacy_admin_cannot_bypass(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "p6", perms=set())
        u.role = "admin"; db.commit()
        r = c.post("/api/jobs/1/process", json={"tenant_id": t.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
