"""REPAIR-45 — 权限与租户隔离矩阵（真实 ASGI 应用 + 服务端授权）。

身份：
    adminA   租户A 管理员（project.read/write + review.accept …）
    memberA  租户A 只读成员（仅 project.read）
    adminB   租户B 管理员
    outsider 无任何成员关系
断言重点：服务端拒绝，不依赖前端隐藏按钮；错误不泄露资源存在性。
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
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (BizProject, LegacyUserMembership, Membership, Organization,
                    Role, TenantUser, User)

READ = "project.read"
WRITE = "project.write"
REVIEW = "agent.review"


@pytest.fixture()
def env(monkeypatch):
    # REPAIR-47A-19：局部变量原名 `engine`（内存库）。静态隔离守卫按**文本**
    # 匹配建表语句的 bind 参数（连注释也命中），会误判成真实库。按约定改名。
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    from sqlalchemy import text
    with tmp_engine.begin() as conn:
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_biz_projects_tenant_code "
                          "ON biz_projects (tenant_id, code)"))
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db

    world = _build(db)
    with TestClient(app_main.app) as c:
        yield c, db, world
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _user(db, name, pw="pw123456"):
    u = User(username=name, name=name, password_hash=hash_password(pw))
    db.add(u); db.commit(); db.refresh(u)
    return u


def _bind(db, user, tenant, role_code, perms):
    """给 user 在 tenant 下建立身份桥 + 角色 + 成员关系。"""
    db.query(LegacyUserMembership).filter_by(user_id=user.id).delete()
    db.commit()
    tu = TenantUser(tenant_id=tenant.id, username=user.username, name=user.username,
                    password_hash=hash_password("pw123456"), status="active")
    db.add(tu); db.commit(); db.refresh(tu)
    role = rbac_service.create_role(db, tenant.id, role_code, role_code)
    for p in perms:
        rbac_service.assign_permission_to_role(db, role.id, p)
    org = Organization(tenant_id=tenant.id, code=f"org-{tenant.id}-{role_code}", name=role_code)
    db.add(org); db.commit(); db.refresh(org)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id,
                                role_code="member", tenant_user_id=tu.id))
    db.commit()
    return tu


def _build(db):
    a = tenant_service.create_tenant(db, "sec-a", "租户A")
    b = tenant_service.create_tenant(db, "sec-b", "租户B")
    adminA = _user(db, "adminA")
    memberA = _user(db, "memberA")
    adminB = _user(db, "adminB")
    outsider = _user(db, "outsider")
    _bind(db, adminA, a, "admin", [READ, WRITE, REVIEW])
    _bind(db, memberA, a, "reader", [READ])
    _bind(db, adminB, b, "admin", [READ, WRITE, REVIEW])
    db.query(LegacyUserMembership).filter_by(user_id=outsider.id).delete()
    db.commit()

    pa = BizProject(tenant_id=a.id, name="A 项目", code="SEC-A-1", status="active")
    pb = BizProject(tenant_id=b.id, name="B 项目", code="SEC-B-1", status="active")
    db.add_all([pa, pb]); db.commit(); db.refresh(pa); db.refresh(pb)
    return {"a": a, "b": b, "adminA": adminA, "memberA": memberA,
            "adminB": adminB, "outsider": outsider, "pa": pa, "pb": pb}


def _tok(c, name, pw="pw123456"):
    r = c.post("/api/auth/login", json={"username": name, "password": pw})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def H(tok, tenant):
    return {"Authorization": f"Bearer {tok}", "X-Tenant-ID": str(tenant)}


def test_401_without_token(env):
    c, *_ = env
    for path in ("/api/projects", "/api/tenants/1/jobs", "/api/tenants/1/traces"):
        assert c.get(path).status_code == 401, path


def test_tenant_isolation_reads(env):
    c, db, w = env
    tA, tB = _tok(c, "adminA"), _tok(c, "adminB")
    # A 读自己的项目：可见
    r = c.get(f"/api/tenants/{w['a'].id}/projects", headers=H(tA, w["a"].id))
    assert r.status_code == 200 and any(x["id"] == w["pa"].id for x in r.json())
    # A 读 B 的项目列表：404（不泄露存在性）
    r = c.get(f"/api/tenants/{w['b'].id}/projects", headers=H(tA, w["a"].id))
    assert r.status_code == 404, r.text
    # B 读 A 的列表同样 404
    r = c.get(f"/api/tenants/{w['a'].id}/projects", headers=H(tB, w["b"].id))
    assert r.status_code == 404
    # 直接按 ID 读对方项目详情
    r = c.get(f"/api/projects/{w['pb'].id}", headers=H(tA, w["a"].id))
    assert r.status_code == 404, r.text
    r = c.get(f"/api/projects/{w['pa'].id}", headers=H(tB, w["b"].id))
    assert r.status_code == 404


def test_header_spoof_does_not_grant(env):
    """X-Tenant-ID 只是选择项：不属于该租户的用户依然被拒。"""
    c, _, w = env
    tA = _tok(c, "adminA")
    r = c.get(f"/api/tenants/{w['b'].id}/projects", headers=H(tA, w["a"].id))
    assert r.status_code == 404


def test_readonly_member_cannot_write(env):
    c, _, w = env
    t = _tok(c, "memberA")
    r = c.post(f"/api/tenants/{w['a'].id}/projects", headers=H(t, w["a"].id),
               json={"name": "越权", "code": "SEC-HACK"})
    assert r.status_code in (403, 404), r.text
    assert r.json().get("error_code") in ("FORBIDDEN", "NOT_FOUND")


def test_admin_can_write_in_own_tenant(env):
    c, _, w = env
    t = _tok(c, "adminA")
    r = c.post(f"/api/tenants/{w['a'].id}/projects", headers=H(t, w["a"].id),
               json={"name": "正常写入", "code": "SEC-A-OK"})
    assert r.status_code == 200, r.text


def test_outsider_has_no_tenant(env):
    c, _, w = env
    t = _tok(c, "outsider")
    for tid in (w["a"].id, w["b"].id):
        r = c.get(f"/api/tenants/{tid}/projects", headers=H(t, tid))
        assert r.status_code in (403, 404), r.text


def test_project_query_tampering_returns_empty(env):
    """把 query 的 project_id 改成别的项目的，不得返回他人数据。"""
    c, _, w = env
    t = _tok(c, "adminA")
    r = c.get(f"/api/tenants/{w['a'].id}/jobs?project_id={w['pb'].id}",
              headers=H(t, w["a"].id))
    assert r.status_code == 200
    assert r.json() == []   # 该租户内没有 B 项目，自然为空，不是泄露


def test_provider_write_requires_permission(env):
    c, _, w = env
    t = _tok(c, "memberA")
    r = c.post(f"/api/ai-providers", headers=H(t, w["a"].id),
               json={"name": "x", "base_url": "https://example.com", "api_key": "sk-x"})
    assert r.status_code in (403, 404), r.text


def test_governance_endpoints_denied_without_grant(env):
    c, _, w = env
    t = _tok(c, "adminA")
    r = c.get(f"/api/governance/tenants/{w['a'].id}/audit", headers=H(t, w["a"].id))
    assert r.status_code in (403, 404), r.text
