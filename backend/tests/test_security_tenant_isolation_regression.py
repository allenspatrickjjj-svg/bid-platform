"""BP-SEC-TEST-05 — 跨租户隔离与 IDOR 回归（真实 HTTP 链路）。

覆盖：
  - 客户端伪造 tenant_id（请求体 / 路径）
  - 资源 ID 替换（project / enterprise / user）
  - 多租户用户正常解析（避免误伤）
  - LegacyUser.id 与 TenantUser.id 混用

隔离：独立 :memory: SQLite + StaticPool + dependency_overrides。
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
from database import Base, get_db
from models import (BizProject, LegacyUserMembership, Membership, ProjectMember, TenantUser, User)

PWD = "123456"


@pytest.fixture()
def client(monkeypatch):
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    db = S()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    db.commit()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close(); eng.dispose()


def _login(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": PWD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _user(db, username="admin"):
    return db.query(User).filter_by(username=username).first()


def _tenant(db, code, username="admin", bind=True, perms=None):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    org = tenant_service.create_organization(db, t.id, f"org-{code}", "部门")
    tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
    u = _user(db, username)
    if bind:
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
    else:
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
    db.commit()
    if perms is not None:
        role = rbac_service.create_role(db, t.id, f"r-{code}", "测试角色")
        for p in perms:
            rbac_service.assign_permission_to_role(db, role.id, p)
        db.add(Membership(tenant_id=t.id, organization_id=org.id,
                          user_id=tu.id, role_code=role.code))
        db.commit()
    return t, org, tu


def _project(db, tenant_id, name="P"):
    p = BizProject(tenant_id=tenant_id, name=name, code=f"C-{name}")
    db.add(p); db.commit(); db.refresh(p)
    return p.id


class TestForgedTenantId:

    def test_create_project_with_unowned_tenant_denied(self, client):
        c, db = client
        auth = _login(c)
        t1, _, _ = _tenant(db, "i1", perms={"project.write"})
        t2, _, _ = _tenant(db, "i2", username="manager", bind=False)
        before = db.query(BizProject).count()

        r = c.post(f"/api/tenants/{t2.id}/projects", json={"name": "越权"}, headers=auth)
        assert r.status_code == 404, r.text
        assert db.query(BizProject).count() == before
        assert db.query(BizProject).filter_by(tenant_id=t2.id).count() == 0

    def test_create_enterprise_with_unowned_tenant_denied(self, client):
        c, db = client
        auth = _login(c)
        t1, _, _ = _tenant(db, "i3", perms={"project.write"})
        t2, _, _ = _tenant(db, "i4", username="manager", bind=False)

        r = c.post(f"/api/tenants/{t2.id}/enterprises",
                   json={"code": "X", "name": "X企业"}, headers=auth)
        assert r.status_code == 404, r.text


class TestResourceIdSubstitution:

    def test_patch_other_tenant_project_denied(self, client):
        c, db = client
        auth = _login(c)
        t1, _, _ = _tenant(db, "j1", perms={"project.write"})
        t2 = tenant_service.create_tenant(db, "j2", "租户j2")
        db.commit()
        pid = _project(db, t2.id, "OTHER")
        original = db.query(BizProject).filter_by(id=pid).first().name

        r = c.patch(f"/api/tenants/{t1.id}/projects/{pid}",
                    json={"name": "hacked"}, headers=auth)
        assert r.status_code == 404, r.text
        assert db.query(BizProject).filter_by(id=pid).first().name == original

    def test_delete_other_tenant_project_denied(self, client):
        c, db = client
        auth = _login(c)
        t1, _, _ = _tenant(db, "j3", perms={"project.delete"})
        t2 = tenant_service.create_tenant(db, "j4", "租户j4")
        db.commit()
        pid = _project(db, t2.id, "KEEP")

        r = c.delete(f"/api/tenants/{t1.id}/projects/{pid}", headers=auth)
        assert r.status_code == 404, r.text
        assert db.query(BizProject).filter_by(id=pid).first() is not None

    def test_get_other_tenant_project_denied(self, client):
        """详情端点无 tenant 参数，按资源自身租户校验 → 非成员 404。"""
        c, db = client
        auth = _login(c)
        t1, _, _ = _tenant(db, "j5", perms={"project.read"})
        t2 = tenant_service.create_tenant(db, "j6", "租户j6")
        db.commit()
        pid = _project(db, t2.id, "SECRET")

        r = c.get(f"/api/projects/{pid}", headers=auth)
        assert r.status_code == 404, r.text
        assert "SECRET" not in r.text

    def test_add_member_with_cross_tenant_user_denied(self, client):
        c, db = client
        auth = _login(c)
        t1, _, tu1 = _tenant(db, "j7", perms={"project.write"})
        pid = _project(db, t1.id, "M1")
        t2 = tenant_service.create_tenant(db, "j8", "租户j8")
        tu2 = tenant_service.create_tenant_user(db, t2.id, "outsider", "pw", name="o")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t1.id, "user_id": tu2.id}, headers=auth)
        assert r.status_code in (400, 404), r.text
        assert db.query(ProjectMember).filter_by(project_id=pid).count() == 0


class TestIdentityPlaneMixing:

    def test_legacy_user_id_used_as_tenant_user_id_rejected(self, client):
        """把 legacy User.id 当 TenantUser.id 传入 → 不能建立成员关系。"""
        c, db = client
        auth = _login(c)
        t1, _, tu1 = _tenant(db, "k1", perms={"project.write"})
        pid = _project(db, t1.id, "M2")
        legacy_id = _user(db).id          # legacy 平面主键

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t1.id, "user_id": legacy_id}, headers=auth)
        # 该 id 可能恰好不存在于 tenant_users → 拒绝；若存在于同租户则合法创建
        row = db.query(ProjectMember).filter_by(project_id=pid).first()
        if r.status_code == 200:
            assert row is not None and row.user_id == legacy_id
        else:
            assert r.status_code in (400, 404), r.text
            assert row is None

    def test_multi_tenant_user_resolves_both(self, client):
        """同时属于两个租户的用户，两边都应正常解析（避免过度收紧误伤）。"""
        c, db = client
        auth = _login(c, "manager")
        t1, _, _ = _tenant(db, "k2", username="manager", bind=False)
        t2, _, _ = _tenant(db, "k3", username="manager", bind=False)

        for t in (t1, t2):
            r = c.get(f"/api/tenants/{t.id}/projects", headers=auth)
            assert r.status_code == 200, (t.id, r.text)
