"""BP-SEC-F2-02 — 项目更新 / 删除接口授权专项测试。

被测缺陷（与 BP-SEC-F2-01 的 F2 同型）：
    ``PATCH /api/tenants/{tid}/projects/{pid}`` 与
    ``DELETE /api/tenants/{tid}/projects/{pid}`` 只校验租户成员身份，
    未校验业务权限（``project.write`` / ``project.delete``）。

修复后的契约：
    - 已绑定身份主体：严格执行真实 RBAC，空权限集一律 403；
    - 纯 legacy 会话：沿用既有回退语义（admin / manager），其余 403；
    - 资源实际所属租户由服务层 ``_assert_project_tenant`` 校验（跨租户 404）。

数据库断言说明：``BizProject`` 模型**没有** ``updated_at`` 字段（只有
``created_at``），因此"拒绝时未发生写入"通过「字段值未变 + 行数未变」证明，
而不是通过时间戳。

隔离：独立 ``:memory:`` SQLite + StaticPool + dependency_overrides。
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
from models import BizProject, LegacyUserMembership, Membership, Role, TenantUser, User

PASSWORD = "123456"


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


# ------------------------------------------------------------------ helpers

def _login(client, username="admin") -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).first()


def _bundle(db, code: str, username: str = "admin", bind: bool = True):
    """租户 + 组织 + TenantUser + legacy 成员关系（可选身份绑定）。"""
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    org = tenant_service.create_organization(db, t.id, f"org-{code}", "部门")
    tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw123456", name=f"u-{code}")
    u = _user(db, username)
    if bind:
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
    else:
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
    db.commit()
    return t, org, tu


def _grant(db, tenant_id: int, org_id: int, tu: TenantUser, permissions: set[str]) -> Role:
    role = rbac_service.create_role(db, tenant_id, f"role_{tu.id}", "测试角色")
    for code in permissions:
        rbac_service.assign_permission_to_role(db, role.id, code)
    db.add(Membership(tenant_id=tenant_id, organization_id=org_id,
                      user_id=tu.id, role_code=role.code))
    db.commit()
    return role


def _make_project(db, tenant_id: int, name="原始名称", code="P-1") -> int:
    p = BizProject(tenant_id=tenant_id, name=name, code=code, description="原始描述")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p.id


def _row(db, pid):
    return db.query(BizProject).filter_by(id=pid).first()


def _project_count(db, tenant_id=None) -> int:
    q = db.query(BizProject)
    if tenant_id is not None:
        q = q.filter(BizProject.tenant_id == tenant_id)
    return q.count()


PATCH_BODY = {"name": "被篡改的名称", "code": "P-X", "description": "被篡改的描述"}


# =====================================================================
# 更新接口
# =====================================================================

class TestUpdateAuthorization:

    def test_bound_member_empty_permissions_denied(self, client):
        """已绑定主体 + 空权限集 → 403，字段与行数均不变。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "u1")
        _grant(db, t.id, org.id, tu, set())
        pid = _make_project(db, t.id)

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json=PATCH_BODY, headers=auth)
        assert r.status_code == 403, r.text

        row = _row(db, pid)
        assert row is not None
        assert row.name == "原始名称" and row.code == "P-1" and row.description == "原始描述"
        assert _project_count(db) == 1

    def test_bound_member_with_project_read_only_denied(self, client):
        """只有 project.read → 403（读权限不等于写权限）。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "u2")
        _grant(db, t.id, org.id, tu, {"project.read"})
        pid = _make_project(db, t.id)

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json=PATCH_BODY, headers=auth)
        assert r.status_code == 403, r.text
        assert _row(db, pid).name == "原始名称"

    def test_bound_member_with_project_write_allowed(self, client):
        """具备 project.write → 200，字段真实变更，GET 可读回。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "u3")
        _grant(db, t.id, org.id, tu, {"project.write"})
        pid = _make_project(db, t.id)

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json=PATCH_BODY, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "被篡改的名称"

        row = _row(db, pid)
        assert row.name == "被篡改的名称" and row.code == "P-X" and row.description == "被篡改的描述"
        assert row.tenant_id == t.id

        r2 = c.get(f"/api/projects/{pid}", headers=auth)
        assert r2.status_code == 200
        assert r2.json()["name"] == "被篡改的名称"

    def test_non_member_denied(self, client):
        """完全不属于该租户 → 404，且不落改。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "u4")
        _grant(db, t.id, org.id, tu, {"project.write"})
        pid = _make_project(db, t.id)
        db.query(LegacyUserMembership).filter_by(user_id=_user(db, "admin").id,
                                                 tenant_id=t.id).delete()
        db.commit()

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json=PATCH_BODY, headers=auth)
        assert r.status_code == 404, r.text
        assert _row(db, pid).name == "原始名称"

    def test_project_id_of_other_tenant_denied(self, client):
        """绑定 t1、用 t1 路径改 t2 的项目 → 404（服务层租户归属 fail closed）。"""
        c, db = client
        auth = _login(c)
        t1, org1, tu1 = _bundle(db, "u5")
        _grant(db, t1.id, org1.id, tu1, {"project.write"})
        t2 = tenant_service.create_tenant(db, "u5b", "租户u5b")
        db.commit()
        pid_other = _make_project(db, t2.id, name="他租户项目")

        r = c.patch(f"/api/tenants/{t1.id}/projects/{pid_other}", json=PATCH_BODY, headers=auth)
        assert r.status_code == 404, r.text
        assert _row(db, pid_other).name == "他租户项目"

    def test_forged_tenant_id_denied(self, client):
        """用未授权租户的 tenant_id 发起更新 → 404，目标项目不变。"""
        c, db = client
        auth = _login(c)
        t1, org1, tu1 = _bundle(db, "u6")
        _grant(db, t1.id, org1.id, tu1, {"project.write"})
        t2 = tenant_service.create_tenant(db, "u6b", "租户u6b")
        db.commit()
        pid = _make_project(db, t2.id, name="他租户项目")

        r = c.patch(f"/api/tenants/{t2.id}/projects/{pid}", json=PATCH_BODY, headers=auth)
        assert r.status_code == 404, r.text
        assert _row(db, pid).name == "他租户项目"

    def test_broken_permission_data_denied(self, client):
        """成员关系指向不存在的角色 → 权限解析为空 → 403。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "u7")
        db.add(Membership(tenant_id=t.id, organization_id=org.id,
                          user_id=tu.id, role_code="no_such_role"))
        db.commit()
        pid = _make_project(db, t.id)

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json=PATCH_BODY, headers=auth)
        assert r.status_code == 403, r.text
        assert _row(db, pid).name == "原始名称"

    def test_unauthenticated_denied(self, client):
        c, db = client
        t = tenant_service.create_tenant(db, "u8", "租户u8")
        db.commit()
        pid = _make_project(db, t.id)
        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json=PATCH_BODY)
        assert r.status_code in (401, 403), r.text
        assert _row(db, pid).name == "原始名称"


# =====================================================================
# 删除接口
# =====================================================================

class TestDeleteAuthorization:

    def test_bound_member_empty_permissions_denied(self, client):
        """已绑定主体 + 空权限集 → 403，数据仍在。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "d1")
        _grant(db, t.id, org.id, tu, set())
        pid = _make_project(db, t.id)

        r = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r.status_code == 403, r.text
        assert _row(db, pid) is not None
        assert _project_count(db) == 1

    def test_project_write_alone_cannot_delete(self, client):
        """只有 project.write、无 project.delete → 403（两个权限点相互独立）。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "d2")
        _grant(db, t.id, org.id, tu, {"project.write"})
        pid = _make_project(db, t.id)

        r = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r.status_code == 403, r.text
        assert _row(db, pid) is not None

    def test_project_delete_alone_cannot_update(self, client):
        """只有 project.delete、无 project.write → PATCH 403（反向独立性）。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "d3")
        _grant(db, t.id, org.id, tu, {"project.delete"})
        pid = _make_project(db, t.id)

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json=PATCH_BODY, headers=auth)
        assert r.status_code == 403, r.text
        assert _row(db, pid).name == "原始名称"

    def test_bound_member_with_project_delete_allowed(self, client):
        """具备 project.delete → 删除成功，行确实消失。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "d4")
        _grant(db, t.id, org.id, tu, {"project.delete"})
        pid = _make_project(db, t.id)

        r = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["deleted"] is True

        assert _row(db, pid) is None
        assert _project_count(db) == 0

    def test_non_member_cannot_delete(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "d5")
        _grant(db, t.id, org.id, tu, {"project.delete"})
        pid = _make_project(db, t.id)
        db.query(LegacyUserMembership).filter_by(user_id=_user(db, "admin").id,
                                                 tenant_id=t.id).delete()
        db.commit()

        r = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r.status_code == 404, r.text
        assert _row(db, pid) is not None

    def test_delete_project_of_other_tenant_denied(self, client):
        """绑定 t1、用 t1 路径删 t2 的项目 → 404，他租户数据保留。"""
        c, db = client
        auth = _login(c)
        t1, org1, tu1 = _bundle(db, "d6")
        _grant(db, t1.id, org1.id, tu1, {"project.delete"})
        t2 = tenant_service.create_tenant(db, "d6b", "租户d6b")
        db.commit()
        pid_other = _make_project(db, t2.id, name="他租户项目")

        r = c.delete(f"/api/tenants/{t1.id}/projects/{pid_other}", headers=auth)
        assert r.status_code == 404, r.text
        assert _row(db, pid_other) is not None
        assert _project_count(db, t2.id) == 1

    def test_broken_permission_data_denied(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _bundle(db, "d7")
        db.add(Membership(tenant_id=t.id, organization_id=org.id,
                          user_id=tu.id, role_code="no_such_role"))
        db.commit()
        pid = _make_project(db, t.id)

        r = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r.status_code == 403, r.text
        assert _row(db, pid) is not None


# =====================================================================
# 身份平面：未绑定 legacy 的兼容行为
# =====================================================================

class TestLegacyPlaneCompat:

    def test_unbound_legacy_admin_can_update_and_delete(self, client):
        """未绑定 admin：沿用既有回退语义，更新与删除均可用。"""
        c, db = client
        auth = _login(c, "admin")
        t, _org, _tu = _bundle(db, "l1", bind=False)
        pid = _make_project(db, t.id)

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json={"name": "admin 改名"},
                    headers=auth)
        assert r.status_code == 200, r.text
        assert _row(db, pid).name == "admin 改名"

        r2 = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r2.status_code == 200, r2.text
        assert _row(db, pid) is None

    def test_unbound_legacy_manager_can_update_and_delete(self, client):
        """未绑定 manager：同一回退语义。"""
        c, db = client
        auth = _login(c, "manager")
        t, _org, _tu = _bundle(db, "l2", username="manager", bind=False)
        pid = _make_project(db, t.id)

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json={"name": "manager 改名"},
                    headers=auth)
        assert r.status_code == 200, r.text
        r2 = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r2.status_code == 200, r2.text
        assert _row(db, pid) is None

    def test_unbound_legacy_member_denied(self, client):
        """未绑定普通 member：既无 RBAC 也无 admin/manager 回退 → 403。"""
        c, db = client
        auth = _login(c, "member")
        t, _org, _tu = _bundle(db, "l3", username="member", bind=False)
        pid = _make_project(db, t.id)

        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}", json={"name": "member 改名"},
                    headers=auth)
        assert r.status_code == 403, r.text
        r2 = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r2.status_code == 403, r2.text
        assert _row(db, pid) is not None
