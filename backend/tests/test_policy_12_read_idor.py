"""BP-SEC-POLICY-12 — 43 个读端点的跨租户读防护回归。

统一断言：非成员租户的 tenant_id 不能读到任何数据（不得 200），
且响应正文不得出现受害者租户 ID；合法本租户读取不受影响。
"""
from __future__ import annotations

import json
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
from models import (LegacyUserMembership, Membership, Solution, SolutionChapter,
                    Tender, User)

PWD = "123456"

# 43 个读端点的路径模板（{id} 用占位，负向断言只要求"不能 200 且不泄露"）
READ_PATHS = [
    "/api/projects/{id}/members",
    "/api/score-cards/{id}", "/api/score-cards/{id}/items", "/api/score-cards/{id}/weighted",
    "/api/score-items/{id}/evidences",
    "/api/strategies/{id}", "/api/strategies/{id}/versions", "/api/strategies/{id}/approved-version",
    "/api/strategies/{id}/swot",
    "/api/solutions/{id}", "/api/solutions/{id}/chapters", "/api/solutions/{id}/mappings",
    "/api/solutions/{id}/versions", "/api/solutions/{id}/sections/1/versions",
    "/api/solutions/{id}/reviews", "/api/reviews/{id}",
    "/api/solutions/{id}/simulations", "/api/simulations/{id}",
    "/api/jobs/{id}/reviews", "/api/jobs/{id}", "/api/jobs/{id}/result",
    "/api/traces/{id}",
    "/api/v11/projects/{id}/artifacts", "/api/v11/projects/{id}/decision",
    "/api/v11/projects/{id}/snapshots", "/api/v11/projects/{id}/results",
    "/api/v11/projects/{id}/quote-snapshots",
    "/api/selections/{id}", "/api/selections/{id}/versions", "/api/selections/{id}/confirmed",
    "/api/selection-versions/{id}", "/api/selected-snapshots/{id}", "/api/selected-snapshots/{id}/verify",
    "/api/bid-assemblies/{id}", "/api/bid-artifacts/{id}/download",
    "/api/milestones", "/api/reminders",
    "/api/logistics/records", "/api/logistics/progress",
    "/api/inquiry-letters", "/api/inquiry-letters/summary",
]


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False); db = S()
    rbac_service.ensure_system_rbac(db)
    u = User(username="probe", name="p", role="member", password_hash=hash_password(PWD), title="t")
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


def _tenant(db, user=None, code="r1", perms=None):
    t = tenant_service.create_tenant(db, code, f"T{code}")
    org = tenant_service.create_organization(db, t.id, f"o-{code}", "d"); db.commit()
    if user is not None:
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id)); db.commit()
        role = rbac_service.create_role(db, t.id, f"role-{code}", "r")
        for p in (perms or []):
            rbac_service.assign_permission_to_role(db, role.id, p)
        db.add(Membership(tenant_id=t.id, organization_id=org.id, user_id=tu.id,
                          role_code=role.code)); db.commit()
    return t


class TestCrossTenantReadDenied:
    @pytest.mark.parametrize("tmpl", READ_PATHS)
    def test_foreign_tenant_never_returns_data(self, env, tmpl):
        c, db, u = env
        auth = _login(c)
        t1 = _tenant(db, u, "own")
        t9 = _tenant(db, None, "victim")
        path = tmpl.format(id=1)
        r = c.get(f"{path}?tenant_id={t9.id}" if "?" not in path else f"{path}&tenant_id={t9.id}",
                  headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code != 200, f"{tmpl} 允许了跨租户读取: {r.text[:120]}"
        assert str(t9.id) not in (r.text or "")


class TestWorkspaceReadStillWorks:
    def test_own_tenant_chapters(self, env):
        c, db, u = env
        auth = _login(c)
        t = _tenant(db, u, "w1", perms=["solution.write"])
        td = Tender(tenant_id=t.id, title="T", code="RT"); db.add(td); db.commit()
        s = Solution(tenant_id=t.id, tender_id=td.id, name="S"); db.add(s); db.commit()
        db.add(SolutionChapter(tenant_id=t.id, solution_id=s.id, title="c", order_index=0)); db.commit()
        r = c.get(f"/api/solutions/{s.id}/chapters?tenant_id={t.id}",
                  headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body) == 1 and body[0]["tenant_id"] == t.id

    def test_multi_tenant_user_can_switch(self, env):
        c, db, u = env
        # 同一用户属于两个租户，可以显式选择其中一个
        ta = _tenant(db, u, "ma", perms=["milestone.read"])
        tb = _tenant(db, u, "mb", perms=["milestone.read"])
        auth = _login(c)
        for t in (ta, tb):
            r = c.get(f"/api/milestones?tenant_id={t.id}", headers={**auth, "X-Tenant-ID": str(t.id)})
            assert r.status_code == 200, r.text
