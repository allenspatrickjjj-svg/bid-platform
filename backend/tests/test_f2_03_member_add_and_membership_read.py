"""BP-SEC-F2-03 — E1（添加项目成员）与 E8（租户成员关系读取）专项测试。

E1 契约：添加项目成员必须持有 ``project.write``（既有权限点，未新增）。
E8 契约：成员关系列表仅对该租户成员可见。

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
from models import (BizProject, LegacyUserMembership, Membership, ProjectMember,
                    Role, TenantUser, User)

PASSWORD = "123456"


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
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


def _login(c, username="admin") -> dict:
    r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _user(db, username="admin") -> User:
    return db.query(User).filter_by(username=username).first()


def _tenant_with_principal(db, code: str, username="admin", bind=True, grant=None):
    """建租户 + 组织 + TenantUser(+租户角色权限) + legacy 成员关系。"""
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
    if grant is not None:
        role = rbac_service.create_role(db, t.id, f"role_{code}", "测试角色")
        for code_ in grant:
            rbac_service.assign_permission_to_role(db, role.id, code_)
        db.add(Membership(tenant_id=t.id, organization_id=org.id,
                          user_id=tu.id, role_code=role.code))
        db.commit()
    return t, org, tu


def _project(db, tenant_id: int, name="项目") -> int:
    p = BizProject(tenant_id=tenant_id, name=name, code=f"P-{name}")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p.id


def _member_count(db, project_id=None) -> int:
    q = db.query(ProjectMember)
    if project_id is not None:
        q = q.filter(ProjectMember.project_id == project_id)
    return q.count()


# =====================================================================
# E1 — 添加项目成员
# =====================================================================

class TestMemberAddAuthorization:

    def test_bound_empty_permissions_denied(self, client):
        """已绑定主体 + 空权限集 → 403，且不产生 ProjectMember。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e1a", grant=set())
        pid = _project(db, t.id)
        target = tenant_service.create_tenant_user(db, t.id, "target-a", "pw", name="ta")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target.id}, headers=auth)
        assert r.status_code == 403, r.text
        assert _member_count(db, pid) == 0

    def test_bound_read_only_denied(self, client):
        """只有 project.read → 403。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e1b", grant={"project.read"})
        pid = _project(db, t.id)
        target = tenant_service.create_tenant_user(db, t.id, "target-b", "pw", name="tb")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target.id}, headers=auth)
        assert r.status_code == 403, r.text
        assert _member_count(db, pid) == 0

    def test_bound_with_project_write_allowed(self, client):
        """具备 project.write → 200，数据库真实新增且字段正确。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e1c", grant={"project.write"})
        pid = _project(db, t.id)
        target = tenant_service.create_tenant_user(db, t.id, "target-c", "pw", name="tc")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target.id}, headers=auth)
        assert r.status_code == 200, r.text

        row = db.query(ProjectMember).filter_by(project_id=pid).first()
        assert row is not None
        assert row.project_id == pid and row.tenant_id == t.id and row.user_id == target.id

        rl = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        # BP-SEC-F2-04（E2）：读取项目成员需 project.read。本用例主体只有 project.write，
        # 且仓库无「write 蕴含 read」的正式继承规则 → 读取应被拒绝。
        assert rl.status_code == 403, rl.text

    def test_non_member_denied(self, client):
        """非该租户成员 → 404，不新增。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e1d", grant={"project.write"})
        pid = _project(db, t.id)
        target = tenant_service.create_tenant_user(db, t.id, "target-d", "pw", name="td")
        db.commit()
        db.query(LegacyUserMembership).filter_by(user_id=_user(db).id,
                                                 tenant_id=t.id).delete()
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target.id}, headers=auth)
        assert r.status_code == 404, r.text
        assert _member_count(db, pid) == 0

    def test_invalid_project_rejected(self, client):
        """不存在的 project_id → 按既有契约拒绝，不落库。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e1e", grant={"project.write"})
        target = tenant_service.create_tenant_user(db, t.id, "target-e", "pw", name="te")
        db.commit()

        r = c.post("/api/projects/999999/members",
                   json={"tenant_id": t.id, "user_id": target.id}, headers=auth)
        assert r.status_code in (400, 404), r.text
        assert _member_count(db) == 0

    def test_cross_tenant_target_user_rejected(self, client):
        """目标用户属于其他租户 → 拒绝（服务层同租户校验）。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e1f", grant={"project.write"})
        pid = _project(db, t.id)
        t2, _, tu2 = _tenant_with_principal(db, "e1f2", bind=False)
        target_other = tenant_service.create_tenant_user(db, t2.id, "target-f", "pw", name="tf")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target_other.id}, headers=auth)
        assert r.status_code in (400, 404), r.text
        assert _member_count(db, pid) == 0

    def test_forged_tenant_id_rejected(self, client):
        """请求体塞入未授权租户 → 404（服务端租户解析 fail closed）。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e1g", grant={"project.write"})
        pid = _project(db, t.id)
        t2 = tenant_service.create_tenant(db, "e1g2", "租户g2")
        db.commit()
        target = tenant_service.create_tenant_user(db, t2.id, "target-g", "pw", name="tg")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t2.id, "user_id": target.id}, headers=auth)
        assert r.status_code == 404, r.text
        assert _member_count(db, pid) == 0

    def test_unknown_role_code_does_not_grant_permissions(self, client):
        """未知 role_code：按既有契约存储，但不得转化为任何租户权限。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e1h", grant={"project.write"})
        pid = _project(db, t.id)
        target = tenant_service.create_tenant_user(db, t.id, "target-h", "pw", name="th")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target.id,
                         "role_code": "project_owner"}, headers=auth)
        assert r.status_code == 200, r.text

        # 项目级 role_code 不进入租户 RBAC：目标用户权限集仍为空
        perms = rbac_service.permissions_of_user(db, t.id, target.id)
        assert perms == set(), perms


class TestMemberAddLegacyPlane:

    def test_unbound_admin_allowed(self, client):
        """未绑定 legacy admin：沿用既有回退语义。"""
        c, db = client
        auth = _login(c, "admin")
        t, org, tu = _tenant_with_principal(db, "e1i", bind=False)
        pid = _project(db, t.id)
        target = tenant_service.create_tenant_user(db, t.id, "target-i", "pw", name="ti")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target.id}, headers=auth)
        assert r.status_code == 200, r.text
        assert _member_count(db, pid) == 1

    def test_unbound_manager_allowed(self, client):
        c, db = client
        auth = _login(c, "manager")
        t, org, tu = _tenant_with_principal(db, "e1j", username="manager", bind=False)
        pid = _project(db, t.id)
        target = tenant_service.create_tenant_user(db, t.id, "target-j", "pw", name="tj")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target.id}, headers=auth)
        assert r.status_code == 200, r.text
        assert _member_count(db, pid) == 1

    def test_unbound_member_denied(self, client):
        """未绑定普通 member → 403（不在 admin/manager 回退范围）。"""
        c, db = client
        auth = _login(c, "member")
        t, org, tu = _tenant_with_principal(db, "e1k", username="member", bind=False)
        pid = _project(db, t.id)
        target = tenant_service.create_tenant_user(db, t.id, "target-k", "pw", name="tk")
        db.commit()

        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": target.id}, headers=auth)
        assert r.status_code == 403, r.text
        assert _member_count(db, pid) == 0


# =====================================================================
# E8 — 租户成员关系读取
# =====================================================================

def _membership_rows(db, tenant_id, org_id, tu_ids):
    for i, tid_user in enumerate(tu_ids):
        db.add(Membership(tenant_id=tenant_id, organization_id=org_id,
                          user_id=tid_user, role_code="member"))
    db.commit()


class TestMembershipReadIsolation:

    def test_unauthenticated_rejected(self, client):
        c, db = client
        t = tenant_service.create_tenant(db, "e8a", "租户e8a")
        db.commit()
        r = c.get(f"/api/tenants/{t.id}/memberships")
        assert r.status_code in (401, 403), r.text

    def test_tenant_member_allowed(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e8b", bind=False)
        _membership_rows(db, t.id, org.id, [tu.id])

        r = c.get(f"/api/tenants/{t.id}/memberships", headers=auth)
        assert r.status_code == 200, r.text
        assert any(m["user_id"] == tu.id for m in r.json())

    def test_other_tenant_member_denied(self, client):
        """绑定 t1，请求 t2 的成员列表 → 404，且不泄露任何行。"""
        c, db = client
        auth = _login(c)
        t1, org1, tu1 = _tenant_with_principal(db, "e8c", bind=True)
        # t2 与 admin 无任何成员关系（只建租户/组织/用户）
        t2 = tenant_service.create_tenant(db, "e8c2", "租户e8c2")
        org2 = tenant_service.create_organization(db, t2.id, "org-e8c2", "部门")
        tu2 = tenant_service.create_tenant_user(db, t2.id, "u-e8c2", "pw", name="u2")
        db.commit()
        _membership_rows(db, t2.id, org2.id, [tu2.id])

        r = c.get(f"/api/tenants/{t2.id}/memberships", headers=auth)
        assert r.status_code == 404, r.text
        assert str(tu2.id) not in r.text

    def test_user_without_membership_denied(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e8d")
        _membership_rows(db, t.id, org.id, [tu.id])
        db.query(LegacyUserMembership).filter_by(user_id=_user(db).id,
                                                 tenant_id=t.id).delete()
        db.commit()

        r = c.get(f"/api/tenants/{t.id}/memberships", headers=auth)
        assert r.status_code == 404, r.text

    def test_org_id_same_tenant_filters(self, client):
        """同租户 org_id → 只返回该组织成员。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant_with_principal(db, "e8e", bind=False)
        org2 = tenant_service.create_organization(db, t.id, "org-e8e-2", "二部")
        tu2 = tenant_service.create_tenant_user(db, t.id, "u-e8e-2", "pw", name="u2")
        db.commit()
        _membership_rows(db, t.id, org.id, [tu.id])
        _membership_rows(db, t.id, org2.id, [tu2.id])

        r = c.get(f"/api/tenants/{t.id}/memberships?org_id={org2.id}", headers=auth)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert rows and all(m["organization_id"] == org2.id for m in rows)

    def test_org_id_other_tenant_no_leak(self, client):
        """org_id 属于其他租户 → 拒绝，且不返回任何数据。"""
        c, db = client
        auth = _login(c)
        t1, org1, tu1 = _tenant_with_principal(db, "e8f", bind=False)
        t2, org_other, tu2 = _tenant_with_principal(db, "e8f2", bind=False)
        _membership_rows(db, t1.id, org1.id, [tu1.id])
        _membership_rows(db, t2.id, org_other.id, [tu2.id])

        r = c.get(f"/api/tenants/{t1.id}/memberships?org_id={org_other.id}", headers=auth)
        assert r.status_code in (400, 404), r.text
        assert str(tu2.id) not in r.text

    def test_nonexistent_tenant_rejected(self, client):
        c, db = client
        auth = _login(c)
        r = c.get("/api/tenants/999999/memberships", headers=auth)
        assert r.status_code == 404, r.text
