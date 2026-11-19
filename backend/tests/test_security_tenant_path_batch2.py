"""BP-SEC-FIX-08 — tenant-path 第二批授权一致性回归。

覆盖 FIX-07 之外、静态审计确认缺少"租户成员校验"的读端点：
capability / flywheel / rbac(roles) / scorestrategy / tenant / workspace / bidops。

每条端点两类断言：
- 非成员访问 → 403/404，且响应不泄露目标租户标识；
- 合法成员访问 → 保持原有行为（不得一律拒绝）。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import LegacyUserMembership, User

PWD = "123456"

# 这三个端点原本就有 tender.read 权限门（非缺口）：同租户无该权限时 403 属正确语义。
PERMISSION_GATED = {
    "/api/tenants/{tid}/score-cards",
    "/api/tenants/{tid}/strategies",
    "/api/tenants/{tid}/tenders/abolition-check-overview",
}

PATHS = [
    "/api/tenants/{tid}/capabilities",
    "/api/tenants/{tid}/knowledge/bases",
    "/api/tenants/{tid}/roles",
    "/api/tenants/{tid}/score-cards",
    "/api/tenants/{tid}/strategies",
    "/api/tenants/{tid}",
    "/api/tenants/{tid}/organizations",
    "/api/tenants/{tid}/users",
    "/api/tenants/{tid}/resources",
    "/api/tenants/{tid}/solutions",
    "/api/tenants/{tid}/tenders/abolition-check-overview",
]


@pytest.fixture()
def world():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()

    def _user(name):
        u = User(username=name, name=name, role="member", password_hash=hash_password(PWD))
        db.add(u); db.flush(); return u

    def _tenant(code, user):
        t = tenant_service.create_tenant(db, code, f"T{code}")
        tenant_service.create_organization(db, t.id, f"o-{code}", "d")
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name=f"u{code}")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
        db.commit(); return t

    ua, ub = _user("alpha"), _user("bravo")
    ta, tb = _tenant("ta", ua), _tenant("tb", ub)

    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    try:
        yield c, db, {"A": (ua, ta), "B": (ub, tb)}
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)
        db.close(); eng.dispose()


def _login(c, username):
    r = c.post("/api/auth/login", json={"username": username, "password": PWD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.mark.parametrize("path", PATHS)
def test_cross_tenant_rejected(world, path):
    c, db, ids = world
    _, tb = ids["B"]
    auth = _login(c, "alpha")
    r = c.get(path.format(tid=tb.id), headers=auth)
    assert r.status_code in (403, 404), f"{path} 跨租户未被拒绝: {r.status_code} {r.text[:160]}"
    assert str(tb.id) not in r.text


@pytest.mark.parametrize("path", PATHS)
def test_same_tenant_allowed(world, path):
    c, db, ids = world
    _, ta = ids["A"]
    auth = _login(c, "alpha")
    r = c.get(path.format(tid=ta.id), headers=auth)
    if path in PERMISSION_GATED:
        # 已授权端点：成员身份通过，但因缺少 tender.read 返回 403 —— 这是权限语义，不是越权。
        assert r.status_code in (200, 403), f"{path} 同租户异常: {r.status_code} {r.text[:160]}"
        if r.status_code == 403:
            assert "tender.read" in r.text
    else:
        assert r.status_code == 200, f"{path} 同租户被误拒: {r.status_code} {r.text[:160]}"


# ---- FIX-09 追加：权限查询端点只能查自己（或平台管理员）----

def test_user_permissions_cross_user_rejected(world):
    c, db, ids = world
    _, ta = ids["A"]
    ub, _ = ids["B"]
    auth = _login(c, "alpha")
    r = c.get(f"/api/tenants/{ta.id}/users/{ub.id}/permissions", headers=auth)
    assert r.status_code == 403, r.text[:160]


def test_user_permissions_self_allowed(world):
    c, db, ids = world
    ua, ta = ids["A"]
    auth = _login(c, "alpha")
    r = c.get(f"/api/tenants/{ta.id}/users/{ua.id}/permissions", headers=auth)
    assert r.status_code == 200, r.text[:160]
    assert r.json()["user_id"] == ua.id


def test_authorized_cross_tenant_rejected(world):
    c, db, ids = world
    ua, ta = ids["A"]
    ub, tb = ids["B"]
    auth = _login(c, "alpha")
    r = c.get(f"/api/tenants/{tb.id}/users/{ub.id}/authorized",
              params={"perm": "project.read"}, headers=auth)
    assert r.status_code in (403, 404), r.text[:160]
