"""TASK-007 — 租户域测试：模型 / 服务 / Tenant Data Isolation / API。

覆盖：
- 租户 / 组织 / 多租户用户 / 成员身份 的创建与唯一性约束。
- ResourceOwnership 资源归属。
- Tenant Data Isolation：未归属资源拒绝、跨租户访问拒绝（红线）。
- 口令哈希不外泄（序列化不返回 password_hash）。
- FastAPI 集成：登录后用历史会话 token 访问租户 API。

测试隔离：服务层测试使用独立临时 SQLite engine（不碰真实 bid_platform.db）；
API 测试同样使用独立临时 engine —— 通过 `app.dependency_overrides[get_db]`
把 FastAPI 的会话依赖指向临时库。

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

# 导入主应用（挂载全部路由）
import main as app_main


# ---- 服务层用独立临时 engine（不污染真实库） ----
@pytest.fixture()
def tdb():
    # StaticPool 强制单连接共享 :memory: 库，避免每个 session 拿到独立的内存库。
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    yield db
    db.close()
    tmp_engine.dispose()


# ---- API 用独立临时 engine + 依赖覆盖（绝不触碰真实库） ----
@pytest.fixture()
def client(monkeypatch):
    # StaticPool 强制单连接共享 :memory: 库，避免 FastAPI 端点用新连接查不到 seed 数据。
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


# =====================================================================
# 服务层
# =====================================================================

class TestTenantService:

    def test_create_tenant(self, tdb):
        t = tenant_service.create_tenant(tdb, "t1", "租户甲")
        assert t.id and t.code == "t1" and t.name == "租户甲"
        assert t.status == "active"

    def test_duplicate_tenant_code_rejected(self, tdb):
        tenant_service.create_tenant(tdb, "t1", "租户甲")
        with pytest.raises(tenant_service.DuplicateCodeError):
            tenant_service.create_tenant(tdb, "t1", "重复")

    def test_tenant_not_found(self, tdb):
        with pytest.raises(tenant_service.TenantNotFoundError):
            tenant_service.get_tenant(tdb, 99999)

    def test_create_org_and_user_and_membership(self, tdb):
        t = tenant_service.create_tenant(tdb, "t1", "租户甲")
        o = tenant_service.create_organization(tdb, t.id, "org1", "某部门")
        u = tenant_service.create_tenant_user(tdb, t.id, "user1", "secret123", name="张三")
        m = tenant_service.add_membership(tdb, t.id, o.id, u.id, role_code="member")
        assert m.tenant_id == t.id and m.organization_id == o.id and m.user_id == u.id
        # 序列化不泄露口令哈希
        assert "password_hash" not in tenant_service._tu_dict(u)

    def test_cross_tenant_membership_rejected(self, tdb):
        """把 A 租户的用户加入 B 租户的组织 → 拒绝（红线）。"""
        ta = tenant_service.create_tenant(tdb, "ta", "租户A")
        tb = tenant_service.create_tenant(tdb, "tb", "租户B")
        oa = tenant_service.create_organization(tdb, ta.id, "orgA", "A部门")
        ub = tenant_service.create_tenant_user(tdb, tb.id, "userB", "pw", name="B用户")
        with pytest.raises(tenant_service.TenantIsolationError):
            tenant_service.add_membership(tdb, ta.id, oa.id, ub.id)


# =====================================================================
# Tenant Data Isolation（红线）
# =====================================================================

class TestTenantIsolation:

    def test_unowned_resource_rejected(self, tdb):
        ta = tenant_service.create_tenant(tdb, "ta", "租户A")
        with pytest.raises(tenant_service.TenantIsolationError):
            tenant_service.assert_tenant_access(tdb, ta.id, "project", 1001)

    def test_cross_tenant_resource_rejected(self, tdb):
        ta = tenant_service.create_tenant(tdb, "ta", "租户A")
        tb = tenant_service.create_tenant(tdb, "tb", "租户B")
        tenant_service.attach_resource(tdb, ta.id, "project", 5001)
        # 租户 B 无权访问 A 的资源
        with pytest.raises(tenant_service.TenantIsolationError):
            tenant_service.assert_tenant_access(tdb, tb.id, "project", 5001)
        # 租户 A 有权
        tenant_service.assert_tenant_access(tdb, ta.id, "project", 5001)

    def test_tenant_of_resource_and_list(self, tdb):
        ta = tenant_service.create_tenant(tdb, "ta", "租户A")
        tb = tenant_service.create_tenant(tdb, "tb", "租户B")
        tenant_service.attach_resource(tdb, ta.id, "project", 1001)
        tenant_service.attach_resource(tdb, tb.id, "document", 2002)
        assert tenant_service.tenant_of_resource(tdb, "project", 1001) == ta.id
        assert tenant_service.tenant_of_resource(tdb, "document", 2002) == tb.id
        assert tenant_service.tenant_of_resource(tdb, "project", 999) is None
        # 每租户只列出自己的资源
        a_res = tenant_service.list_resources(tdb, ta.id)
        b_res = tenant_service.list_resources(tdb, tb.id)
        assert len(a_res) == 1 and a_res[0].tenant_id == ta.id
        assert len(b_res) == 1 and b_res[0].tenant_id == tb.id

    def test_resource_cannot_be_double_attached(self, tdb):
        ta = tenant_service.create_tenant(tdb, "ta", "租户A")
        tenant_service.attach_resource(tdb, ta.id, "project", 777)
        with pytest.raises(tenant_service.TenantError):
            tenant_service.attach_resource(tdb, ta.id, "project", 777)


# =====================================================================
# API 集成
# =====================================================================

class TestTenantAPI:

    def test_login_then_create_tenant(self, client, monkeypatch):
        # 租户创建是系统级治理操作，须由 platform_admin 执行。
        # 通过一次性部署令牌引导出首位系统治理主体后，方可创建租户。
        from governance_helpers import bootstrap_platform_admin
        admin_token = bootstrap_platform_admin(client, monkeypatch)
        h = _auth(admin_token)
        r = client.post("/api/tenants", json={"code": "t1", "name": "租户甲"}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["code"] == "t1" and "password_hash" not in body

    def test_tenant_api_requires_auth(self, client):
        # 未登录访问租户 API → 401
        r = client.get("/api/tenants")
        assert r.status_code == 401

    def test_full_tenant_flow_via_api(self, client, monkeypatch):
        # 新治理模型：租户创建须 platform_admin；租户内组织/成员/角色须该租户治理主体。
        from governance_helpers import (
            auth, bootstrap_orphan_governor, bootstrap_platform_admin,
            create_tenant, login, user_id_by_username,
        )
        admin_token = bootstrap_platform_admin(client, monkeypatch)
        # 系统治理主体创建租户
        tid = create_tenant(client, admin_token, "flow", "流程租户")
        # 孤儿租户：由 platform_admin 显式指派首位治理主体（不得自动加入本人）
        manager_id = user_id_by_username("manager")
        bootstrap_orphan_governor(client, admin_token, tid, manager_id,
                                  reason="初始化租户治理")
        # 治理主体登录后执行租户内操作
        m_token = login(client, "manager")
        h = auth(m_token)
        o = client.post(f"/api/tenants/{tid}/organizations",
                        json={"code": "orgX", "name": "X部门"}, headers=h).json()
        # 先以既有 legacy 用户新增为租户成员，再派生租户身份（TenantUser）
        member_id = user_id_by_username("member")
        am = client.post(f"/api/governance/tenants/{tid}/members",
                         json={"user_id": member_id, "actor_password": "123456"},
                         headers=h).json()
        assert am["tenant_id"] == tid
        tu = client.post(f"/api/governance/tenants/{tid}/principals",
                         json={"user_id": member_id, "actor_password": "123456",
                               "initial_password": "pw-tenant-member-12"},
                         headers=h).json()
        # 创建租户角色并授予该租户身份
        role = client.post(f"/api/governance/tenants/{tid}/roles",
                           json={"code": "member", "name": "成员",
                                 "actor_password": "123456"}, headers=h).json()
        gr = client.post(f"/api/governance/tenants/{tid}/principals/{tu['tenant_user_id']}/roles",
                         json={"role_id": role["role_id"], "actor_password": "123456"},
                         headers=h).json()
        assert gr["tenant_id"] == tid
        # 资源归属 + 隔离（仅要求登录）
        ro = client.post(f"/api/tenants/{tid}/resources",
                         json={"resource_type": "project", "resource_id": 42},
                         headers=h).json()
        assert ro["tenant_id"] == tid
        q = client.get(f"/api/tenants/{tid}/resources", headers=h).json()
        assert any(x["resource_id"] == 42 for x in q)
        # 归属查询端点返回该资源所属租户
        r_tenant = client.get("/api/resources/project/42/tenant", headers=h).json()
        assert r_tenant["tenant_id"] == tid
        # 未归属资源 → 404（不暴露存在性）
        r_missing = client.get("/api/resources/project/99999/tenant", headers=h)
        assert r_missing.status_code == 404
