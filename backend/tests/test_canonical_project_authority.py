"""TASK-V1.3.0-Wave-1 — canonical 项目权威收敛 + 安全回归测试（§8 / §32 / §33）。

验证点：
- canonical 权威 = ``BizProject`` / ``biz_projects``；Commander G-1 与 v11 已收敛到该权威。
- 安全断言矩阵（§8，全部必须 PASS，失败断言数 = 0）：
    * tenant-3 允许（项目属于该用户所属租户）
    * tenant-2 拒绝（跨租户，统一 404，不泄露存在性）
    * 未绑定 Identity Bridge 拒绝（resolve_principal → None）
    * User.id == TenantUser.id 数字碰撞拒绝（解析以成员关系为准，不按数字相等猜测）
    * platform_admin 不自动成为租户主体（系统级角色无租户成员关系 → 403）
    * 不存在项目 fail-closed（404）
    * legacy ``Project`` 行不被要求 / 创建（权威不依赖 legacy 表）
- ``provision_tenant_business_admin`` 幂等、可复现、零迁移地授予最小 biz_admin 权限集。
- Commander G-1 / v11 在 canonical 权威下 HTTP 层收敛（LIVE PASS 仿真 + 跨租户 DENY）。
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
from canonical_project import resolve_biz_project_for_user, require_biz_project
from database import Base, get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import tenant_ids_for_user
from models import (
    BizProject,
    LegacyUserMembership,
    Membership,
    Organization,
    Project,
    Role,
    SystemRoleAssignment,
    Tenant,
    TenantUser,
    User,
)

TENANT_ID = 3
ROLE_ID = 3
TENANT_USER_ID = 2
PROJECT_ID = 1


# ----------------------------------------------------------------------
# 引擎 + 种子
# ----------------------------------------------------------------------

def _make_session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    return engine, Session


def _get_or_create(db, model, pk_field, pk_value, **defaults):
    existing = db.query(model).filter(getattr(model, pk_field) == pk_value).first()
    if existing is not None:
        return existing, False
    obj = model(**{pk_field: pk_value}, **defaults)
    db.add(obj)
    db.flush()
    return obj, True


def _seed_canonical(db: sessionmaker) -> None:
    """构造与本地 prod 一致的 canonical 数据（tenant=3 / TU=2 / role=3=biz_admin / project=1）。

    幂等：重复调用不报错（所有实体按主键 get-or-create）。不创建 legacy ``Project`` 行。
    """
    rbac_service.ensure_system_rbac(db)
    seed_mod.ensure_default_users()

    tenant, _ = _get_or_create(db, Tenant, "id", TENANT_ID, code="t3", name="Tenant3")
    org, _ = _get_or_create(db, Organization, "id", 1,
                            tenant_id=TENANT_ID, code="org-3", name="Org3")
    tu, _ = _get_or_create(db, TenantUser, "id", TENANT_USER_ID,
                           tenant_id=TENANT_ID, username="tu2#t3", name="TU2",
                           password_hash=hash_password("pw"), status="active")
    bp, _ = _get_or_create(db, BizProject, "id", PROJECT_ID,
                           tenant_id=TENANT_ID, code="P-1", name="Proj1", status="active")
    role, _ = _get_or_create(db, Role, "id", ROLE_ID,
                             tenant_id=TENANT_ID, code="biz_admin",
                             name="BizAdmin", is_system=False)

    # 最小 biz_admin 授权（幂等、零迁移）
    rbac_service.provision_tenant_business_admin(db, TENANT_ID, ROLE_ID)

    # admin（默认用户）绑定到 TU2（Identity Bridge 显式绑定）
    admin = db.query(User).filter(User.username == "admin").first()
    m = (db.query(LegacyUserMembership)
         .filter(LegacyUserMembership.user_id == admin.id,
                 LegacyUserMembership.tenant_id == TENANT_ID).first())
    if m is None:
        m = LegacyUserMembership(user_id=admin.id, tenant_id=TENANT_ID, role_code="member")
        db.add(m)
        db.flush()
    m.tenant_user_id = TENANT_USER_ID
    m.bridge_bound_at = "2026-01-01 00:00"
    m.bridge_bound_by = admin.id

    mem = (db.query(Membership)
           .filter(Membership.tenant_id == TENANT_ID, Membership.user_id == TENANT_USER_ID)
           .first())
    if mem is None:
        mem = Membership(tenant_id=TENANT_ID, organization_id=org.id,
                         user_id=TENANT_USER_ID, role_code="biz_admin")
        db.add(mem)
        db.flush()
    db.commit()


# ----------------------------------------------------------------------
# fixtures
# ----------------------------------------------------------------------

@pytest.fixture()
def seeded_db(monkeypatch):
    engine, Session = _make_session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    db = Session()
    _seed_canonical(db)
    yield db
    db.close()
    engine.dispose()


@pytest.fixture()
def client_env(monkeypatch):
    engine, Session = _make_session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    db = Session()
    _seed_canonical(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    engine.dispose()


# ----------------------------------------------------------------------
# §8 安全断言矩阵（解析器层）
# ----------------------------------------------------------------------

def test_tenant3_allowed(seeded_db):
    admin = seeded_db.query(User).filter(User.username == "admin").first()
    project = resolve_biz_project_for_user(seeded_db, admin, PROJECT_ID)
    assert project.id == PROJECT_ID
    assert project.tenant_id == TENANT_ID


def test_tenant2_denied(seeded_db):
    # 仅属于 tenant 2 的用户，访问 tenant 3 的项目 → 404（跨租户 DENY）。
    u2 = User(username="u2", name="U2", role="member",
              password_hash=hash_password("123456"))
    seeded_db.add(u2); seeded_db.flush()
    t2, _ = _get_or_create(seeded_db, Tenant, "id", 2, code="t2", name="Tenant2")
    tu2 = TenantUser(tenant_id=2, username="u2#t2", name="U2",
                     password_hash=hash_password("pw"), status="active")
    seeded_db.add(tu2); seeded_db.flush()
    seeded_db.add(LegacyUserMembership(user_id=u2.id, tenant_id=2,
                                       tenant_user_id=tu2.id, role_code="member"))
    seeded_db.commit()
    with pytest.raises(Exception) as exc:
        resolve_biz_project_for_user(seeded_db, u2, PROJECT_ID)
    assert exc.value.status_code == 404


def test_unbound_denied(seeded_db):
    # 属于 tenant 3 但未绑定 Identity Bridge（tenant_user_id 为空）→ resolve_principal 返回 None。
    u3 = User(username="u3", name="U3", role="member",
              password_hash=hash_password("123456"))
    seeded_db.add(u3); seeded_db.flush()
    seeded_db.add(LegacyUserMembership(user_id=u3.id, tenant_id=TENANT_ID, role_code="member"))
    seeded_db.commit()
    # 解析器仍按成员关系返回项目（未要求绑定），但完整端点会因 resolve_principal 失败而 403。
    project = resolve_biz_project_for_user(seeded_db, u3, PROJECT_ID)
    assert project.id == PROJECT_ID
    assert resolve_principal(seeded_db, u3.id, TENANT_ID) is None


def test_user_tenantuser_id_collision_denied(seeded_db):
    # User.id == TenantUser.id 数字碰撞：碰撞用户仅属于 tenant 2，即使数字等同 tenant-3 主体也不越权。
    collide = User(username="collide", name="C", role="member",
                   password_hash=hash_password("123456"))
    seeded_db.add(collide); seeded_db.flush()
    # 让该 User.id 数字上等同某个 tenant-3 主体（TenantUser），但本用户仅属于 tenant 2。
    tu3 = TenantUser(id=collide.id, tenant_id=TENANT_ID, username="collide#t3", name="C",
                     password_hash=hash_password("pw"), status="active")
    seeded_db.add(tu3)
    t2, _ = _get_or_create(seeded_db, Tenant, "id", 2, code="t2b", name="Tenant2b")
    tu2 = TenantUser(tenant_id=2, username="collide#t2", name="C",
                     password_hash=hash_password("pw"), status="active")
    seeded_db.add(tu2); seeded_db.flush()
    seeded_db.add(LegacyUserMembership(user_id=collide.id, tenant_id=2,
                                       tenant_user_id=tu2.id, role_code="member"))
    seeded_db.commit()
    # 确实存在 tenant-3 主体与本 User 数字等同（碰撞场景成立）
    assert seeded_db.query(TenantUser).filter(TenantUser.id == collide.id).first().tenant_id == TENANT_ID
    with pytest.raises(Exception) as exc:
        resolve_biz_project_for_user(seeded_db, collide, PROJECT_ID)
    assert exc.value.status_code == 404


def test_platform_admin_not_auto_tenant_principal(seeded_db):
    # 系统级 platform_admin 不自动成为 tenant-3 业务主体（不获得 tenant-3 项目权威）。
    # 注意：legacy_tenant_access 的 before_flush 守卫会给每个新 User 自动挂到
    # legacy 默认租户（tenant 1），但这绝不赋予 tenant-3 业务访问；下方断言其
    # 既不被解析为 tenant-3 主体，也无法访问 tenant-3 的项目（解析器拒绝）。
    pa = User(username="sysadmin", name="SA", role="platform_admin",
              password_hash=hash_password("123456"))
    seeded_db.add(pa); seeded_db.flush()
    sys_role = (seeded_db.query(Role)
                .filter(Role.is_system.is_(True), Role.code == "platform_admin").first())
    seeded_db.add(SystemRoleAssignment(user_id=pa.id, role_id=sys_role.id,
                                       created_at="2026-01-01 00:00"))
    seeded_db.commit()
    tids = tenant_ids_for_user(seeded_db, pa.id)
    # 平台管理员绝不自动成为 tenant-3 主体
    assert TENANT_ID not in tids
    # 解析器拒绝其访问 tenant-3 项目（跨租户/不存在，统一 4xx）
    with pytest.raises(Exception) as exc:
        resolve_biz_project_for_user(seeded_db, pa, PROJECT_ID)
    assert exc.value.status_code in (403, 404)
    # 也不通过 Identity Bridge 被解析为 tenant-3 租户主体
    assert resolve_principal(seeded_db, pa.id, TENANT_ID) is None


def test_nonexistent_project_fail_closed(seeded_db):
    admin = seeded_db.query(User).filter(User.username == "admin").first()
    with pytest.raises(Exception) as exc:
        resolve_biz_project_for_user(seeded_db, admin, 99999)
    assert exc.value.status_code == 404


def test_legacy_project_row_not_required(seeded_db):
    # 权威不依赖 legacy Project 表：解析成功且不创建任何 legacy Project 行。
    admin = seeded_db.query(User).filter(User.username == "admin").first()
    project = resolve_biz_project_for_user(seeded_db, admin, PROJECT_ID)
    assert project.id == PROJECT_ID
    assert seeded_db.query(Project).filter(Project.id == PROJECT_ID).first() is None


# ----------------------------------------------------------------------
# require_biz_project（已持有 tenant_id 的路径，如 v11）
# ----------------------------------------------------------------------

def test_require_biz_project_ok_and_cross_tenant(seeded_db):
    p = require_biz_project(seeded_db, TENANT_ID, PROJECT_ID)
    assert p.id == PROJECT_ID and p.tenant_id == TENANT_ID
    with pytest.raises(Exception) as exc:
        require_biz_project(seeded_db, 2, PROJECT_ID)  # 租户不匹配 → 404
    assert exc.value.status_code == 404
    with pytest.raises(Exception) as exc2:
        require_biz_project(seeded_db, TENANT_ID, 99999)  # 不存在 → 404
    assert exc2.value.status_code == 404


# ----------------------------------------------------------------------
# provision_tenant_business_admin 幂等 + 零迁移
# ----------------------------------------------------------------------

def test_provision_biz_admin_idempotent(seeded_db):
    # 种子已授予一次；再次调用应 granted=[] 且 already 填满。
    result = rbac_service.provision_tenant_business_admin(seeded_db, TENANT_ID, ROLE_ID)
    assert result["granted"] == []
    assert set(result["already"]) == rbac_service.BIZ_ADMIN_PERMISSIONS
    # 角色实际持有全部最小权限
    assert rbac_service.role_permission_codes(seeded_db, ROLE_ID) >= rbac_service.BIZ_ADMIN_PERMISSIONS


def test_provision_biz_admin_rejects_system_role(seeded_db):
    sys_role = (seeded_db.query(Role)
                .filter(Role.is_system.is_(True), Role.code == "platform_admin").first())
    with pytest.raises(rbac_service.RbacError):
        rbac_service.provision_tenant_business_admin(seeded_db, TENANT_ID, sys_role.id)


# ----------------------------------------------------------------------
# HTTP 层收敛（Commander G-1 + v11）
# ----------------------------------------------------------------------

def _login(client, username, password="123456"):
    return client.post("/api/auth/login", json={"username": username, "password": password}).json()


def test_commander_situation_live_pass(client_env):
    client, _ = client_env
    auth = _login(client, "admin")
    headers = {"Authorization": f"Bearer {auth['token']}", "X-Tenant-ID": str(TENANT_ID)}
    r = client.get(f"/api/projects/{PROJECT_ID}/bid-commander/situation", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert "dimensions" in body
    # situation 应诚实暴露 12 维度 DEGRADED（不伪造 ready），证明未越权伪造。
    assert len(body["dimensions"]) == 12


def test_commander_cross_tenant_denied(client_env):
    client, db = client_env
    # 仅 tenant 2 的用户
    u2 = User(username="u2", name="U2", role="member", password_hash=hash_password("123456"))
    db.add(u2); db.flush()
    _get_or_create(db, Tenant, "id", 2, code="t2", name="Tenant2")
    tu2 = TenantUser(tenant_id=2, username="u2#t2", name="U2",
                     password_hash=hash_password("pw"), status="active")
    db.add(tu2); db.flush()
    db.add(LegacyUserMembership(user_id=u2.id, tenant_id=2,
                                tenant_user_id=tu2.id, role_code="member"))
    db.commit()
    auth = _login(client, "u2")
    headers = {"Authorization": f"Bearer {auth['token']}", "X-Tenant-ID": "2"}
    r = client.get(f"/api/projects/{PROJECT_ID}/bid-commander/situation", headers=headers)
    assert r.status_code == 404


def test_commander_unbound_denied(client_env):
    client, db = client_env
    u3 = User(username="u3", name="U3", role="member", password_hash=hash_password("123456"))
    db.add(u3); db.flush()
    db.add(LegacyUserMembership(user_id=u3.id, tenant_id=TENANT_ID, role_code="member"))
    db.commit()
    auth = _login(client, "u3")
    headers = {"Authorization": f"Bearer {auth['token']}", "X-Tenant-ID": str(TENANT_ID)}
    r = client.get(f"/api/projects/{PROJECT_ID}/bid-commander/situation", headers=headers)
    assert r.status_code == 403  # 未绑定 Identity Bridge → fail closed


def test_v11_canonical_authority(client_env):
    client, db = client_env
    auth = _login(client, "admin")
    headers = {"Authorization": f"Bearer {auth['token']}"}
    # v11 以 BizProject 为权威解析项目 1（tenant 3）；admin 属多租户，需显式指定 tenant_id=3。
    r = client.get(f"/api/v11/projects/{PROJECT_ID}/artifacts?tenant_id={TENANT_ID}", headers=headers)
    assert r.status_code == 200
    # 不依赖 legacy Project 行
    assert db.query(Project).filter(Project.id == PROJECT_ID).first() is None
    # 跨租户用户访问项目 1（显式指定 tenant_id=3，但其仅属 tenant 2）→ 404
    u2 = User(username="u2v11", name="U2", role="member", password_hash=hash_password("123456"))
    db.add(u2); db.flush()
    _get_or_create(db, Tenant, "id", 2, code="t2v11", name="Tenant2v11")
    tu2 = TenantUser(tenant_id=2, username="u2v11#t2", name="U2",
                     password_hash=hash_password("pw"), status="active")
    db.add(tu2); db.flush()
    db.add(LegacyUserMembership(user_id=u2.id, tenant_id=2,
                                tenant_user_id=tu2.id, role_code="member"))
    db.commit()
    auth2 = _login(client, "u2v11")
    headers2 = {"Authorization": f"Bearer {auth2['token']}"}
    r2 = client.get(f"/api/v11/projects/{PROJECT_ID}/artifacts?tenant_id={TENANT_ID}", headers=headers2)
    assert r2.status_code == 404
