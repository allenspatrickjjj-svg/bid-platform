"""REPAIR-05 — GET /api/selections 列表端点契约测试。

覆盖：租户隔离、项目过滤（经 tenders.biz_project_id JOIN）、分页、权限拒绝。
隔离纪律：内存 SQLite + StaticPool + dependency_overrides，不触碰真实库。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (BizProject, LegacyUserMembership, Membership, Organization,
                    ProductSelection, Role, TenantUser, Tender, User)


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _tenant(db, code):
    import tenant as tenant_service
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _bind(db, tenant_id, perms=("selection.read",), username="admin"):
    admin = db.query(User).filter(User.username == "admin").first()
    tu = TenantUser(tenant_id=tenant_id, username=f"u{tenant_id}",
                    name="u", password_hash=hash_password("pw"), status="active")
    db.add(tu); db.commit(); db.refresh(tu)
    lum = (db.query(LegacyUserMembership)
           .filter(LegacyUserMembership.user_id == admin.id,
                   LegacyUserMembership.tenant_id == tenant_id).first())
    if lum is None:
        lum = LegacyUserMembership(user_id=admin.id, tenant_id=tenant_id, role_code="member")
        db.add(lum)
    lum.tenant_user_id = tu.id
    org = Organization(tenant_id=tenant_id, code=f"org{tenant_id}", name="org")
    db.add(org); db.commit(); db.refresh(org)
    role = Role(tenant_id=tenant_id, code=f"role{tenant_id}", name="r", is_system=False)
    db.add(role); db.commit(); db.refresh(role)
    for p in perms:
        rbac_service.assign_permission_to_role(db, role.id, p)
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    db.commit()
    return admin


def _login(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _seed(db, tenant_id, project_ids, n=3):
    """返回 {入参 pid: (真实项目 id, [selections])}。"""
    made = {}
    for pid in project_ids:
        proj = BizProject(tenant_id=tenant_id, name=f"项目{pid}", code=f"P{tenant_id}-{pid}",
                          status="active")
        db.add(proj); db.commit(); db.refresh(proj)
        for i in range(n):
            t = Tender(tenant_id=tenant_id, biz_project_id=proj.id,
                       code=f"T{tenant_id}-{pid}-{i}", title=f"招标{i}", status="active")
            db.add(t); db.commit(); db.refresh(t)
            s = ProductSelection(tenant_id=tenant_id, tender_id=t.id,
                                 name=f"选型{pid}-{i}", created_by="test")
            db.add(s); db.commit(); db.refresh(s)
            made.setdefault(pid, (proj.id, []))[1].append(s)
    return made


def test_list_returns_only_own_tenant(env):
    c, db = env
    t1 = _tenant(db, "s1")
    t2 = _tenant(db, "s2")
    _bind(db, t1.id)
    _seed(db, t1.id, [101], n=2)
    _seed(db, t2.id, [201], n=2)
    h = {**_login(c), "X-Tenant-ID": str(t1.id)}
    r = c.get("/api/selections", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2
    assert all(i["tenant_id"] == t1.id for i in body["items"])
    assert {i["name"] for i in body["items"]} == {"选型101-0", "选型101-1"}


def test_project_filter_uses_tender_biz_project(env):
    c, db = env
    t1 = _tenant(db, "s1")
    _bind(db, t1.id)
    _seed(db, t1.id, [101], n=1)
    seeded = _seed(db, t1.id, [202], n=2)
    real_pid = seeded[202][0]
    h = {**_login(c), "X-Tenant-ID": str(t1.id)}
    r = c.get(f"/api/selections?project_id={real_pid}", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 2
    assert all(i["name"].startswith("选型202") for i in r.json()["items"])
    # 不存在的项目 → 空集而不是全量
    r2 = c.get("/api/selections?project_id=999999", headers=h)
    assert r2.status_code == 200 and r2.json()["total"] == 0


def test_pagination_and_ordering(env):
    c, db = env
    t1 = _tenant(db, "s1")
    _bind(db, t1.id)
    _seed(db, t1.id, [101], n=5)
    h = {**_login(c), "X-Tenant-ID": str(t1.id)}
    r = c.get("/api/selections?limit=2&offset=0", headers=h)
    b = r.json()
    assert b["total"] == 5 and b["count"] == 2 and len(b["items"]) == 2
    ids = [i["id"] for i in b["items"]]
    assert ids == sorted(ids, reverse=True)      # 倒序
    r2 = c.get("/api/selections?limit=2&offset=4", headers=h)
    assert r2.json()["count"] == 1
    # 参数边界
    assert c.get("/api/selections?limit=0", headers=h).status_code == 422
    assert c.get("/api/selections?limit=201", headers=h).status_code == 422


def test_missing_permission_denied(env):
    c, db = env
    t1 = _tenant(db, "s1")
    _bind(db, t1.id, perms=())          # 不授予 selection.read
    _seed(db, t1.id, [101], n=1)
    h = {**_login(c), "X-Tenant-ID": str(t1.id)}
    r = c.get("/api/selections", headers=h)
    assert r.status_code == 403, r.text


def test_non_member_tenant_denied(env):
    c, db = env
    t1 = _tenant(db, "s1")
    t2 = _tenant(db, "s2")
    _bind(db, t1.id)
    _seed(db, t2.id, [201], n=1)
    h = {**_login(c), "X-Tenant-ID": str(t2.id)}   # 未加入 t2
    r = c.get("/api/selections", headers=h)
    assert r.status_code in (403, 404), r.text


def test_empty_tenant_returns_empty_page(env):
    c, db = env
    t1 = _tenant(db, "s1")
    _bind(db, t1.id)
    h = {**_login(c), "X-Tenant-ID": str(t1.id)}
    r = c.get("/api/selections", headers=h)
    assert r.status_code == 200
    assert r.json() == {"tenant_id": t1.id, "count": 0, "total": 0,
                        "limit": 50, "offset": 0, "items": []}
