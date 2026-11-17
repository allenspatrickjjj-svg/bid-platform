"""BP-SEC-F2-01 — 项目创建授权专项测试（create_biz_project_api）。

被测缺陷（NAS 实证）：
    member 属于目标租户、权限集为空、无 ``project.write``，
    仍可 ``POST /api/tenants/{tid}/projects`` 并落库。

本文件锁定修复后的契约：
    - 成员身份 ≠ 项目创建权限；无 ``project.write`` 一律 403 且不落库；
    - 有 ``project.write`` 的已绑定主体可正常创建并持久化；
    - 纯 legacy 会话沿用既有回退语义（admin/manager），不作为新增绕过。

隔离：独立 ``:memory:`` SQLite + StaticPool + dependency_overrides，
绝不触碰真实 ``bid_platform.db``，也不连接任何远端数据库。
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
from models import BizProject, LegacyUserMembership, Membership, Role, TenantUser, User

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "123456"


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    db.commit()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client) -> dict:
    r = client.post("/api/auth/login",
                    json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _admin(db) -> User:
    return db.query(User).filter_by(username=ADMIN_USERNAME).first()


def _project_count(db, tenant_id=None) -> int:
    q = db.query(BizProject)
    if tenant_id is not None:
        q = q.filter(BizProject.tenant_id == tenant_id)
    return q.count()


def _bind_principal(db, user: User, tenant_id: int, tenant_user: TenantUser) -> None:
    """建立 legacy → TenantUser 的身份绑定（只证身份，不授权限）。"""
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant_id,
                                role_code="member", tenant_user_id=tenant_user.id))
    db.commit()


def _grant_role(db, tenant_id: int, org_id: int, tenant_user: TenantUser,
                permissions: set[str]) -> Role:
    """建租户自定义角色、按需授予权限点、绑定成员关系。"""
    role = rbac_service.create_role(db, tenant_id, f"role_{tenant_user.id}", "测试角色")
    for code in permissions:
        rbac_service.assign_permission_to_role(db, role.id, code)
    db.add(Membership(tenant_id=tenant_id, organization_id=org_id,
                      user_id=tenant_user.id, role_code=role.code))
    db.commit()
    return role


def _make_tenant_bundle(db, code: str, bind: bool = True):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    org = tenant_service.create_organization(db, t.id, f"org-{code}", "部门")
    tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw123456",
                                           name=f"u-{code}")
    admin = _admin(db)
    if bind:
        _bind_principal(db, admin, t.id, tu)
    else:
        db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t.id,
                                    role_code="member"))
        db.commit()
    return t, org, tu


# =====================================================================
# F2 原始复现
# =====================================================================

class TestF2OriginalReproduction:

    def test_member_with_empty_permissions_cannot_create_project(self, client):
        """F2 原样复现：成员 + 权限集为空 → 403 且库中无新增记录。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _make_tenant_bundle(db, "f2a")
        _grant_role(db, t.id, org.id, tu, permissions=set())  # 权限集为空

        before = _project_count(db)
        r = c.post(f"/api/tenants/{t.id}/projects",
                   json={"name": "越权项目"}, headers=auth)

        assert r.status_code == 403, r.text
        assert _project_count(db) == before
        assert _project_count(db, t.id) == 0

    def test_member_without_project_write_cannot_create_project(self, client):
        """有租户身份与其它权限，但缺 project.write → 403。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _make_tenant_bundle(db, "f2b")
        _grant_role(db, t.id, org.id, tu, permissions={"project.read", "tender.read"})

        before = _project_count(db)
        r = c.post(f"/api/tenants/{t.id}/projects",
                   json={"name": "缺写权限"}, headers=auth)
        assert r.status_code == 403, r.text
        assert _project_count(db) == before


# =====================================================================
# 合法路径仍然可用
# =====================================================================

class TestLegitimateCreateStillWorks:

    def test_member_with_project_write_can_create(self, client):
        """具备 project.write → 创建成功、落库、可读取、租户正确。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _make_tenant_bundle(db, "ok1")
        _grant_role(db, t.id, org.id, tu, permissions={"project.write"})

        before = _project_count(db)
        r = c.post(f"/api/tenants/{t.id}/projects",
                   json={"name": "合法项目", "code": "ZB-OK-1"}, headers=auth)
        assert r.status_code == 200, r.text
        pid = r.json()["id"]

        # 数据库持久化断言（不只断言 HTTP 状态码）
        assert _project_count(db) == before + 1
        row = db.query(BizProject).filter_by(id=pid).first()
        assert row is not None
        assert row.name == "合法项目"
        assert row.tenant_id == t.id

        # 读取回环
        r2 = c.get(f"/api/tenants/{t.id}/projects", headers=auth)
        assert r2.status_code == 200
        assert any(p["id"] == pid for p in r2.json())

    def test_legacy_admin_without_binding_keeps_working(self, client):
        """回归保护：未绑定主体的 legacy admin 仍可创建（既有正式回退语义）。"""
        c, db = client
        auth = _login(c)
        t, _, _ = _make_tenant_bundle(db, "ok2", bind=False)

        before = _project_count(db)
        r = c.post(f"/api/tenants/{t.id}/projects",
                   json={"name": "legacy 管理员项目"}, headers=auth)
        assert r.status_code == 200, r.text
        assert _project_count(db) == before + 1


# =====================================================================
# 默认拒绝的各类边界
# =====================================================================

class TestDefaultDeny:

    def test_non_member_rejected(self, client):
        """不属于目标租户 → 404（不泄露存在性），且不落库。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _make_tenant_bundle(db, "den1")
        _grant_role(db, t.id, org.id, tu, permissions={"project.write"})
        # 撤销 admin 的成员关系，使其完全不属于该租户
        db.query(LegacyUserMembership).filter_by(user_id=_admin(db).id,
                                                 tenant_id=t.id).delete()
        db.commit()

        before = _project_count(db)
        r = c.post(f"/api/tenants/{t.id}/projects",
                   json={"name": "非成员"}, headers=auth)
        assert r.status_code == 404, r.text
        assert _project_count(db) == before

    def test_cross_tenant_request_rejected(self, client):
        """绑定 t1、请求 t2 → 404，且 t2 无新增。"""
        c, db = client
        auth = _login(c)
        t1, org1, tu1 = _make_tenant_bundle(db, "x1")
        _grant_role(db, t1.id, org1.id, tu1, permissions={"project.write"})
        t2 = tenant_service.create_tenant(db, "x2", "租户x2")
        db.commit()

        before = _project_count(db)
        r = c.post(f"/api/tenants/{t2.id}/projects",
                   json={"name": "跨租户"}, headers=auth)
        assert r.status_code == 404, r.text
        assert _project_count(db) == before
        assert _project_count(db, t2.id) == 0

    def test_bound_principal_without_membership_rows_denied(self, client):
        """身份已绑定但权限数据缺失（无 Membership 行）→ 默认拒绝。"""
        c, db = client
        auth = _login(c)
        t, _org, _tu = _make_tenant_bundle(db, "den2")  # 只绑定身份，不给角色

        before = _project_count(db)
        r = c.post(f"/api/tenants/{t.id}/projects",
                   json={"name": "权限数据缺失"}, headers=auth)
        assert r.status_code == 403, r.text
        assert _project_count(db) == before

    def test_role_reference_missing_denied(self, client):
        """成员关系指向不存在的角色 → 权限解析为空 → 拒绝。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _make_tenant_bundle(db, "den3")
        db.add(Membership(tenant_id=t.id, organization_id=org.id,
                          user_id=tu.id, role_code="no_such_role"))
        db.commit()

        before = _project_count(db)
        r = c.post(f"/api/tenants/{t.id}/projects",
                   json={"name": "角色缺失"}, headers=auth)
        assert r.status_code == 403, r.text
        assert _project_count(db) == before

    def test_unauthenticated_rejected(self, client):
        """无凭证 → 401，且不落库。"""
        c, db = client
        t, _org, _tu = _make_tenant_bundle(db, "den4")
        before = _project_count(db)
        r = c.post(f"/api/tenants/{t.id}/projects", json={"name": "匿名"})
        assert r.status_code in (401, 403), r.text
        assert _project_count(db) == before

    def test_legacy_plain_member_without_binding_denied(self, client):
        """纯 legacy、角色为 member（无项目权限）→ 拒绝。"""
        c, db = client
        auth = _login(c)
        t, _org, _tu = _make_tenant_bundle(db, "den5", bind=False)

        # 把 admin 的 legacy 角色降为 member，模拟 NAS 上的普通成员
        admin = _admin(db)
        original_role = admin.role
        admin.role = "member"
        db.commit()
        try:
            before = _project_count(db)
            r = c.post(f"/api/tenants/{t.id}/projects",
                       json={"name": "legacy 普通成员"}, headers=auth)
            assert r.status_code == 403, r.text
            assert _project_count(db) == before
        finally:
            admin.role = original_role
            db.commit()
