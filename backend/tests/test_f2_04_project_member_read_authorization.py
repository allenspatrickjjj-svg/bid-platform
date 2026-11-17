"""BP-SEC-F2-04 — E2（读取项目成员）授权专项测试。

契约：``GET /api/projects/{project_id}/members`` 必须持有既有权限点 ``project.read``；
仓库不存在「write 蕴含 read」的继承规则，故仅写权限不足以读取。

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
from models import BizProject, LegacyUserMembership, Membership, ProjectMember, Role, TenantUser, User

PASSWORD = "123456"
EXPECTED_FIELDS = {"id", "tenant_id", "project_id", "user_id", "role_code", "joined_at"}


@pytest.fixture()
def client(monkeypatch):
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    Tmp = sessionmaker(bind=eng)
    db = Tmp()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", Tmp)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    db.commit()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    eng.dispose()


def _login(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _user(db, username="admin") -> User:
    return db.query(User).filter_by(username=username).first()


def _tenant(db, code, username="admin", bind=True, grant=None):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    org = tenant_service.create_organization(db, t.id, f"org-{code}", "部门")
    tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name=f"u-{code}")
    u = _user(db, username)
    if bind:
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
    else:
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
    db.commit()
    if grant is not None:
        role = rbac_service.create_role(db, t.id, f"role_{code}", "测试角色")
        for p in grant:
            rbac_service.assign_permission_to_role(db, role.id, p)
        db.add(Membership(tenant_id=t.id, organization_id=org.id,
                          user_id=tu.id, role_code=role.code))
        db.commit()
    return t, org, tu


def _project(db, tenant_id, name="项目"):
    p = BizProject(tenant_id=tenant_id, name=name, code=f"P-{name}")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p.id


def _add_member(db, tenant_id, project_id, tu_id, role_code="member"):
    db.add(ProjectMember(tenant_id=tenant_id, project_id=project_id,
                         user_id=tu_id, role_code=role_code))
    db.commit()


def _count(db) -> int:
    return db.query(ProjectMember).count()


class TestMemberReadAuthorization:

    def test_unauthenticated_denied(self, client):
        c, db = client
        t, org, tu = _tenant(db, "r0")
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}")
        assert r.status_code in (401, 403), r.text
        assert "user_id" not in r.text

    def test_non_member_denied(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant(db, "r1", grant={"project.read"})
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)
        db.query(LegacyUserMembership).filter_by(user_id=_user(db).id, tenant_id=t.id).delete()
        db.commit()

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 404, r.text
        assert str(tu.id) not in r.text

    def test_bound_empty_permissions_denied(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant(db, "r2", grant=set())
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 403, r.text
        assert str(tu.id) not in r.text

    def test_bound_write_only_cannot_read(self, client):
        """仅有 project.write → 403（无 write⇒read 继承规则）。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant(db, "r3", grant={"project.write"})
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 403, r.text
        assert str(tu.id) not in r.text

    def test_bound_read_only_allowed(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant(db, "r4", grant={"project.read"})
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert len(rows) == 1 and rows[0]["user_id"] == tu.id
        assert rows[0]["project_id"] == pid and rows[0]["tenant_id"] == t.id

    def test_bound_read_write_allowed(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant(db, "r5", grant={"project.read", "project.write"})
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200, r.text

    def test_response_structure_documented(self, client):
        """锁定响应字段集合（本轮不改字段，仅记录）。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant(db, "r6", grant={"project.read"})
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        rows = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth).json()
        assert set(rows[0].keys()) == EXPECTED_FIELDS

    def test_cross_tenant_project_id_denied(self, client):
        """绑定 t1 且拥有 read，用 t1 的 tenant 查询 t2 的项目成员 → 404。"""
        c, db = client
        auth = _login(c)
        t1, org1, tu1 = _tenant(db, "r7", grant={"project.read"})
        t2 = tenant_service.create_tenant(db, "r7b", "租户r7b")
        org2 = tenant_service.create_organization(db, t2.id, "org-r7b", "部门")
        tu2 = tenant_service.create_tenant_user(db, t2.id, "u-r7b", "pw", name="u2")
        db.commit()
        pid_other = _project(db, t2.id, name="他租户项目")
        _add_member(db, t2.id, pid_other, tu2.id)

        r = c.get(f"/api/projects/{pid_other}/members?tenant_id={t1.id}", headers=auth)
        assert r.status_code == 404, r.text
        assert str(tu2.id) not in r.text

    def test_forged_tenant_id_denied(self, client):
        c, db = client
        auth = _login(c)
        t1, org1, tu1 = _tenant(db, "r8", grant={"project.read"})
        t2 = tenant_service.create_tenant(db, "r8b", "租户r8b")
        org2 = tenant_service.create_organization(db, t2.id, "org-r8b", "部门")
        tu2 = tenant_service.create_tenant_user(db, t2.id, "u-r8b", "pw", name="u2")
        db.commit()
        pid2 = _project(db, t2.id, name="他租户项目")
        _add_member(db, t2.id, pid2, tu2.id)

        r = c.get(f"/api/projects/{pid2}/members?tenant_id={t2.id}", headers=auth)
        assert r.status_code == 404, r.text
        assert str(tu2.id) not in r.text

    def test_nonexistent_project_rejected(self, client):
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant(db, "r9", grant={"project.read"})

        r = c.get(f"/api/projects/999999/members?tenant_id={t.id}", headers=auth)
        assert r.status_code in (400, 404), r.text

    def test_read_does_not_write(self, client):
        """拒绝路径不产生任何 ProjectMember 写入。"""
        c, db = client
        auth = _login(c)
        t, org, tu = _tenant(db, "r10", grant=set())
        pid = _project(db, t.id)
        before = _count(db)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 403, r.text
        assert _count(db) == before == 0


class TestMemberReadLegacyPlane:

    def test_unbound_admin_allowed(self, client):
        c, db = client
        auth = _login(c, "admin")
        t, org, tu = _tenant(db, "r11", bind=False)
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200, r.text
        assert len(r.json()) == 1

    def test_unbound_manager_allowed(self, client):
        c, db = client
        auth = _login(c, "manager")
        t, org, tu = _tenant(db, "r12", username="manager", bind=False)
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200, r.text

    def test_unbound_member_denied(self, client):
        c, db = client
        auth = _login(c, "member")
        t, org, tu = _tenant(db, "r13", username="member", bind=False)
        pid = _project(db, t.id)
        _add_member(db, t.id, pid, tu.id)

        r = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert r.status_code == 403, r.text
