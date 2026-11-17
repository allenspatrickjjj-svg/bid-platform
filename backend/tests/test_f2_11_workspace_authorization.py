"""BP-SEC-F2-11 — Workspace 6 个写接口的跨租户与权限闸回归。

修复前：6 个 handler 直接把 payload['tenant_id'] 传给服务层，非成员可写他租户方案。
修复后：租户由会话推导 + `solution.write` 闸 + 服务/审计统一使用解析后的 tenant_id。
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
from models import (LegacyUserMembership, Membership, Requirement, Solution,
                    SolutionChapter, SolutionContent, SolutionSection, Tender, User)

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


def _tenant(db, user=None, code="w1", perms=None):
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


def _solution(db, tenant_id, code="S1"):
    td = Tender(tenant_id=tenant_id, title="T", code=f"T-{code}")
    db.add(td); db.commit()
    s = Solution(tenant_id=tenant_id, tender_id=td.id, name=code)
    db.add(s); db.commit(); db.refresh(s)
    return s


def _chapter(db, tenant_id, solution_id):
    ch = SolutionChapter(tenant_id=tenant_id, solution_id=solution_id, title="ch", order_index=0)
    db.add(ch); db.commit(); db.refresh(ch)
    return ch


def _section(db, tenant_id, chapter_id, solution_id):
    sec = SolutionSection(tenant_id=tenant_id, chapter_id=chapter_id, title="sec", order_index=0)
    db.add(sec); db.commit(); db.refresh(sec)
    return sec


def _requirement(db, tenant_id):
    td = Tender(tenant_id=tenant_id, title="TR", code=f"TR-{tenant_id}")
    db.add(td); db.commit(); db.refresh(td)
    r = Requirement(tenant_id=tenant_id, tender_id=td.id, name="req", category="technical",
                    requirement_type="must")
    db.add(r); db.commit(); db.refresh(r)
    return r


class TestAddChapter:
    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "c1", perms=set()); s = _solution(db, t.id)
        before = db.query(SolutionChapter).count()
        r = c.post(f"/api/solutions/{s.id}/chapters", json={"tenant_id": t.id, "title": "x"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert db.query(SolutionChapter).count() == before

    def test_non_member_other_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "c2", perms={"solution.write"})
        t9 = _tenant(db, None, "c3"); s = _solution(db, t9.id, "VICTIM")
        before = db.query(SolutionChapter).count()
        r = c.post(f"/api/solutions/{s.id}/chapters", json={"tenant_id": t9.id, "title": "x"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert db.query(SolutionChapter).count() == before

    def test_legacy_admin_bound_cannot_bypass(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "c4", perms=set()); s = _solution(db, t.id)
        u.role = "admin"; db.commit()
        before = db.query(SolutionChapter).count()
        r = c.post(f"/api/solutions/{s.id}/chapters", json={"tenant_id": t.id, "title": "x"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert db.query(SolutionChapter).count() == before

    def test_valid_write_ok(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "c5", perms={"solution.write"}); s = _solution(db, t.id)
        before = db.query(SolutionChapter).count()
        r = c.post(f"/api/solutions/{s.id}/chapters", json={"tenant_id": t.id, "title": "合法章节"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert db.query(SolutionChapter).count() == before + 1
        row = db.query(SolutionChapter).filter_by(title="合法章节").first()
        assert row is not None and row.tenant_id == t.id and row.solution_id == s.id


class TestAddSection:
    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "s1", perms=set()); s = _solution(db, t.id)
        ch = _chapter(db, t.id, s.id)
        before = db.query(SolutionSection).count()
        r = c.post(f"/api/chapters/{ch.id}/sections", json={"tenant_id": t.id, "title": "x"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert db.query(SolutionSection).count() == before

    def test_non_member_other_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "s2", perms={"solution.write"})
        t9 = _tenant(db, None, "s3"); s = _solution(db, t9.id, "V2"); ch = _chapter(db, t9.id, s.id)
        before = db.query(SolutionSection).count()
        r = c.post(f"/api/chapters/{ch.id}/sections", json={"tenant_id": t9.id, "title": "x"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert db.query(SolutionSection).count() == before

    def test_valid_write_ok(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "s4", perms={"solution.write"}); s = _solution(db, t.id)
        ch = _chapter(db, t.id, s.id)
        before = db.query(SolutionSection).count()
        r = c.post(f"/api/chapters/{ch.id}/sections", json={"tenant_id": t.id, "title": "合法小节"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert db.query(SolutionSection).count() == before + 1


class TestMapRequirement:
    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "m1", perms=set()); s = _solution(db, t.id)
        ch = _chapter(db, t.id, s.id); sec = _section(db, t.id, ch.id, s.id)
        req = _requirement(db, t.id)
        r = c.post(f"/api/solutions/{s.id}/mappings",
                   json={"tenant_id": t.id, "section_id": sec.id, "requirement_id": req.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text

    def test_non_member_other_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "m2", perms={"solution.write"})
        t9 = _tenant(db, None, "m3"); s = _solution(db, t9.id, "V3")
        ch = _chapter(db, t9.id, s.id); sec = _section(db, t9.id, ch.id, s.id)
        req = _requirement(db, t9.id)
        r = c.post(f"/api/solutions/{s.id}/mappings",
                   json={"tenant_id": t9.id, "section_id": sec.id, "requirement_id": req.id},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text


class TestWriteContent:
    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "w1", perms=set()); s = _solution(db, t.id)
        ch = _chapter(db, t.id, s.id); sec = _section(db, t.id, ch.id, s.id)
        r = c.post(f"/api/solutions/{s.id}/sections/{sec.id}/content",
                   json={"tenant_id": t.id, "content": "x", "content_type": "ai_draft"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text

    def test_non_member_other_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "w2", perms={"solution.write"})
        t9 = _tenant(db, None, "w3"); s = _solution(db, t9.id, "V4")
        ch = _chapter(db, t9.id, s.id); sec = _section(db, t9.id, ch.id, s.id)
        r = c.post(f"/api/solutions/{s.id}/sections/{sec.id}/content",
                   json={"tenant_id": t9.id, "content": "x", "content_type": "ai_draft"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text

    def test_valid_write_ok(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "w4", perms={"solution.write"}); s = _solution(db, t.id)
        ch = _chapter(db, t.id, s.id); sec = _section(db, t.id, ch.id, s.id)
        r = c.post(f"/api/solutions/{s.id}/sections/{sec.id}/content",
                   json={"tenant_id": t.id, "content": "内容", "content_type": "ai_draft"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text


class TestReview:
    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "r1", perms=set()); s = _solution(db, t.id)
        r = c.post(f"/api/solutions/{s.id}/review",
                   json={"tenant_id": t.id, "ai": False, "execution_mode": "simulated"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text

    def test_non_member_other_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "r2", perms={"solution.write"})
        t9 = _tenant(db, None, "r3"); s = _solution(db, t9.id, "V5")
        r = c.post(f"/api/solutions/{s.id}/review",
                   json={"tenant_id": t9.id, "ai": False, "execution_mode": "simulated"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text


class TestSimulate:
    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "z1", perms=set()); s = _solution(db, t.id)
        r = c.post(f"/api/solutions/{s.id}/simulate",
                   json={"tenant_id": t.id, "execution_mode": "simulated"},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text

    def test_non_member_other_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "z2", perms={"solution.write"})
        t9 = _tenant(db, None, "z3"); s = _solution(db, t9.id, "V6")
        r = c.post(f"/api/solutions/{s.id}/simulate",
                   json={"tenant_id": t9.id, "execution_mode": "simulated"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
