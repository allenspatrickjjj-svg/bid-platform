"""TASK-008 — RBAC / Authorization 测试：Role / Permission / 授权判定 / platform_admin 隔离红线。

覆盖：
- ensure_system_rbac 幂等初始化系统角色与权限点。
- 租户自定义角色创建 / 权限绑定 / 权限聚合。
- has_permission / permissions_of_user 授权判定（跨租户默认拒绝）。
- 【隔离红线】租户自定义角色 code=platform_admin 不获系统级权限。
- API 集成（登录后访问 RBAC 端点）。

服务层测试用独立内存 SQLite（不污染真实 bid_platform.db）；
API 测试同样用独立临时 engine + `app.dependency_overrides[get_db]`。

【V1.0-05 修复】原实现对 `database.engine`（真实 bid_platform.db）执行
`drop_all` —— 跑一次回归就会清空真实库。现一律禁止测试触碰真实引擎。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import tenant as tenant_service
import rbac as rbac_service
import main as app_main


# ---- 服务层独立临时 engine ----
@pytest.fixture()
def db():
    # StaticPool 强制单连接共享 :memory:，避免每次拿连接拿到独立内存库。
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


# ---- API 用独立临时 engine + 依赖覆盖（绝不触碰真实库） ----
@pytest.fixture()
def client(monkeypatch):
    # StaticPool 强制单连接共享 :memory:，让 seed/RBAC 写入对 FastAPI 端点可见。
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
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client, username: str = "admin", password: str = "123456") -> str:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _make_tenant_with_user(db, tenant_code="t1", user="alice"):
    """构造租户 + 组织 + 用户 + 成员（role_code=member），返回 (tenant, org, user, membership)。"""
    t = tenant_service.create_tenant(db, tenant_code, f"租户{tenant_code}")
    o = tenant_service.create_organization(db, t.id, f"org-{tenant_code}", "部门")
    u = tenant_service.create_tenant_user(db, t.id, user, "pw123456", name=user)
    m = tenant_service.add_membership(db, t.id, o.id, u.id, role_code="member")
    return t, o, u, m


# =====================================================================
# 系统 RBAC 初始化
# =====================================================================

class TestSystemRbac:

    def test_ensure_system_rbac_creates_admin_and_permissions(self, db):
        rbac_service.ensure_system_rbac(db)
        from models import Role, Permission
        roles = db.query(Role).all()
        perms = db.query(Permission).all()
        assert any(r.code == rbac_service.PLATFORM_ADMIN and r.is_system
                   for r in roles)
        assert {p.code for p in perms} >= set(rbac_service.SYSTEM_PERMISSIONS)
        # platform_admin 拥有全部系统权限
        admin = next(r for r in roles if r.code == rbac_service.PLATFORM_ADMIN)
        assert rbac_service.role_permission_codes(db, admin.id) == set(rbac_service.SYSTEM_PERMISSIONS)

    def test_ensure_system_rbac_idempotent(self, db):
        rbac_service.ensure_system_rbac(db)
        rbac_service.ensure_system_rbac(db)
        from models import Role, Permission
        assert db.query(Role).filter(Role.code == rbac_service.PLATFORM_ADMIN).count() == 1
        # 每个权限点全局唯一
        codes = [p.code for p in db.query(Permission).all()]
        assert len(codes) == len(set(codes))


# =====================================================================
# 租户自定义角色
# =====================================================================

class TestTenantRoles:

    def test_create_role_and_assign_permission(self, db):
        rbac_service.ensure_system_rbac(db)
        t, o, u, m = _make_tenant_with_user(db)
        r = rbac_service.create_role(db, t.id, "tender_editor", "投标编辑")
        assert r.is_system is False and r.tenant_id == t.id
        rbac_service.assign_permission_to_role(db, r.id, "project.write")
        assert rbac_service.role_permission_codes(db, r.id) == {"project.write"}

    def test_duplicate_role_code_rejected(self, db):
        rbac_service.ensure_system_rbac(db)
        t, _, _, _ = _make_tenant_with_user(db)
        rbac_service.create_role(db, t.id, "editor", "编辑")
        with pytest.raises(rbac_service.DuplicateRoleError):
            rbac_service.create_role(db, t.id, "editor", "重复")

    def test_system_role_cannot_be_deleted_or_modified(self, db):
        rbac_service.ensure_system_rbac(db)
        from models import Role
        admin = db.query(Role).filter(Role.code == rbac_service.PLATFORM_ADMIN).first()
        with pytest.raises(rbac_service.RbacError):
            rbac_service.delete_role(db, admin.id)
        with pytest.raises(rbac_service.RbacError):
            rbac_service.assign_permission_to_role(db, admin.id, "project.write")

    def test_assign_unknown_permission_rejected(self, db):
        rbac_service.ensure_system_rbac(db)
        t, _, _, _ = _make_tenant_with_user(db)
        r = rbac_service.create_role(db, t.id, "editor", "编辑")
        with pytest.raises(rbac_service.PermissionNotFoundError):
            rbac_service.assign_permission_to_role(db, r.id, "nonexistent.perm")


# =====================================================================
# 授权判定 & Tenant Isolation
# =====================================================================

class TestAuthorization:

    def test_permissions_aggregate_across_memberships(self, db):
        rbac_service.ensure_system_rbac(db)
        t, o, u, m = _make_tenant_with_user(db)
        r1 = rbac_service.create_role(db, t.id, "reader", "读者")
        r2 = rbac_service.create_role(db, t.id, "editor", "编辑")
        rbac_service.assign_permission_to_role(db, r1.id, "project.read")
        rbac_service.assign_permission_to_role(db, r2.id, "project.write")
        # 给 alice 加 reader 与 editor 两个角色
        from models import Membership
        db.add(Membership(tenant_id=t.id, organization_id=o.id, user_id=u.id, role_code="reader"))
        db.add(Membership(tenant_id=t.id, organization_id=o.id, user_id=u.id, role_code="editor"))
        db.commit()
        perms = rbac_service.permissions_of_user(db, t.id, u.id)
        assert perms == {"project.read", "project.write"}
        assert rbac_service.has_permission(db, t.id, u.id, "project.write")
        assert not rbac_service.has_permission(db, t.id, u.id, "tenant.manage")

    def test_cross_tenant_user_gets_no_permissions(self, db):
        """B 租户的用户查询 A 租户下的权限 → 空集（隔离，不泄露）。"""
        rbac_service.ensure_system_rbac(db)
        ta, _, ua, _ = _make_tenant_with_user(db, "ta", "alice")
        tb, _, ub, _ = _make_tenant_with_user(db, "tb", "bob")
        # alice 在 ta 拥有 project.read
        r = rbac_service.create_role(db, ta.id, "reader", "读者")
        rbac_service.assign_permission_to_role(db, r.id, "project.read")
        from models import Membership
        db.add(Membership(tenant_id=ta.id,
                          organization_id=db.query(Membership).filter(Membership.user_id == ua.id).first().organization_id,
                          user_id=ua.id, role_code="reader"))
        db.commit()
        # alice（ta）在 ta 拥有 project.read
        assert rbac_service.has_permission(db, ta.id, ua.id, "project.read")
        # bob 是 tb 的用户，查询 ta 租户权限 → 空（跨租户默认拒绝）
        assert rbac_service.permissions_of_user(db, ta.id, ub.id) == set()
        assert rbac_service.has_permission(db, ta.id, ub.id, "project.read") is False

    def test_assert_permission_denied_raises(self, db):
        rbac_service.ensure_system_rbac(db)
        t, _, u, _ = _make_tenant_with_user(db)
        with pytest.raises(rbac_service.PermissionDeniedError):
            rbac_service.assert_permission(db, t.id, u.id, "project.write")


# =====================================================================
# 【隔离红线】租户自定义 platform_admin 不得获得系统级权限
# =====================================================================

class TestPlatformAdminIsolation:

    def test_tenant_custom_platform_admin_role_gets_no_system_permissions(self, db):
        """核心红线：租户自定义角色 code=platform_admin，is_system=False，不获系统级权限。

        即使用户的成员 role_code=platform_admin，也只能解析到租户自定义角色，
        仅获得显式绑定的权限，绝不获得 tenant.manage / rbac.manage 等系统权限，
        也绝不被 is_platform_admin 判为真。
        """
        rbac_service.ensure_system_rbac(db)
        t, o, u, m = _make_tenant_with_user(db, "t1", "mallory")
        # 租户创建 code 与系统 platform_admin 完全相同的自定义角色
        custom = rbac_service.create_role(db, t.id, rbac_service.PLATFORM_ADMIN, "自称平台管理员")
        assert custom.is_system is False
        # 只给它显式绑定 project.read
        rbac_service.assign_permission_to_role(db, custom.id, "project.read")
        # mallory 的成员 role_code=platform_admin，应解析到该租户自定义角色
        from models import Membership
        db.add(Membership(tenant_id=t.id, organization_id=o.id, user_id=u.id,
                          role_code=rbac_service.PLATFORM_ADMIN))
        db.commit()
        perms = rbac_service.permissions_of_user(db, t.id, u.id)
        # 只能获得显式绑定的 project.read，绝不能获得系统级权限
        assert perms == {"project.read"}
        assert "tenant.manage" not in perms
        assert "rbac.manage" not in perms
        assert rbac_service.has_permission(db, t.id, u.id, "tenant.manage") is False
        assert rbac_service.is_platform_admin(db, u.id) is False

    def test_tenant_user_cannot_become_platform_admin_via_role_code(self, db):
        """租户用户即使成员 role_code=platform_admin，也不是系统平台管理员。"""
        rbac_service.ensure_system_rbac(db)
        t, o, u, _ = _make_tenant_with_user(db, "t1", "sysadmin")
        from models import Membership
        db.add(Membership(tenant_id=t.id, organization_id=o.id, user_id=u.id,
                          role_code=rbac_service.PLATFORM_ADMIN))
        db.commit()
        # 系统级角色不通过租户 Membership 分配 → 租户用户永不是平台管理员
        assert rbac_service.is_platform_admin(db, u.id) is False
        # 若租户未定义同名自定义角色，role_code=platform_admin 也解析不到任何角色
        assert rbac_service.permissions_of_user(db, t.id, u.id) == set()


# =====================================================================
# Self-Escalation 红线（普通租户用户不能自我提权）
# =====================================================================

class TestSelfEscalation:

    def test_tenant_role_cannot_gain_system_only_permissions(self, db):
        """租户自定义角色不能绑定系统独占权限（rbac.manage / tenant.manage）。"""
        rbac_service.ensure_system_rbac(db)
        t, _, _, _ = _make_tenant_with_user(db, "t1", "mallory")
        r = rbac_service.create_role(db, t.id, "admin", "自称管理员")
        for sys_perm in ("rbac.manage", "tenant.manage"):
            with pytest.raises(rbac_service.RbacError):
                rbac_service.assign_permission_to_role(db, r.id, sys_perm)

    def test_tenant_user_has_no_system_permission(self, db):
        """普通租户用户聚合权限中不含任何系统独占权限。"""
        rbac_service.ensure_system_rbac(db)
        t, o, u, _ = _make_tenant_with_user(db, "t1", "mallory")
        # 给一个自定义角色绑定 rbac 之外的业务权限，也建同名 platform_admin 自定义角色
        editor = rbac_service.create_role(db, t.id, "editor", "编辑")
        rbac_service.assign_permission_to_role(db, editor.id, "project.write")
        from models import Membership
        db.add(Membership(tenant_id=t.id, organization_id=o.id, user_id=u.id,
                          role_code="editor"))
        db.commit()
        perms = rbac_service.permissions_of_user(db, t.id, u.id)
        assert "rbac.manage" not in perms
        assert "tenant.manage" not in perms
        assert perms == {"project.write"}


# =====================================================================
# API 集成
# =====================================================================

class TestRbacAPI:

    def test_permissions_endpoint(self, client):
        token = _login(client)
        r = client.get("/api/rbac/permissions", headers=_auth(token))
        assert r.status_code == 200
        codes = {p["code"] for p in r.json()}
        assert "tenant.manage" in codes and "project.write" in codes

    def test_role_lifecycle_via_api(self, client, monkeypatch):
        # 新治理模型：租户创建须 platform_admin；角色/权限须该租户治理主体。
        from governance_helpers import (
            auth, bootstrap_orphan_governor, bootstrap_platform_admin,
            create_tenant, login, user_id_by_username,
        )
        admin_token = bootstrap_platform_admin(client, monkeypatch)
        tid = create_tenant(client, admin_token, "rbac1", "RBAC租户")
        manager_id = user_id_by_username("manager")
        bootstrap_orphan_governor(client, admin_token, tid, manager_id,
                                  reason="init rbac tenant")
        m_token = login(client, "manager")
        h = auth(m_token)
        r = client.post(f"/api/governance/tenants/{tid}/roles",
                        json={"code": "editor", "name": "编辑",
                              "actor_password": "123456"}, headers=h)
        assert r.status_code == 200, r.text
        rid = r.json()["role_id"]
        assert r.json()["code"] == "editor"
        # 绑定权限
        r2 = client.post(f"/api/governance/tenants/{tid}/roles/{rid}/permissions",
                         json={"permission_code": "project.write",
                               "actor_password": "123456"}, headers=h)
        assert r2.status_code == 200
        assert r2.json()["permission"] == "project.write"
        # 授权查询
        perm_list = client.get("/api/rbac/permissions", headers=h).json()
        _ = perm_list
        # 角色删除已收拢到专用治理流程（默认拒绝）
        r3 = client.delete(f"/api/roles/{rid}", headers=h)
        assert r3.status_code == 403

    def test_rbac_endpoint_requires_auth(self, client):
        r = client.get("/api/rbac/permissions")
        assert r.status_code == 401
