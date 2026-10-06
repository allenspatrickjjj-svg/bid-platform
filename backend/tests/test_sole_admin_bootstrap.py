"""§12 安全测试 — 部署控制「唯一管理员身份引导恢复」。

核心不变量：

* 常规身份绑定保持双人治理：``uid == actor.id`` → 禁止自我签发身份绑定；
* 引导恢复只能由部署/运维 CLI 触发，且不在常规 REST 面上开后门；
* 引导恢复**不授予任何权限**（不建角色/权限/治理主体/项目权限/跨租户权限）；
* 全部前置条件 fail closed，重复同绑定幂等，冲突绑定失败。
"""
from __future__ import annotations

import inspect

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from auth import hash_password
from database import Base
from identity_binding import (
    IdentityBindingConflictError,
    IdentityBindingError,
    IdentityBindingNotAllowedError,
    bind_principal,
    bind_principal_sole_admin_bootstrap,
)
from identity_bridge import resolve_principal

# ---- 场景 ID ----
TENANT = 71              # 业务租户
OTHER_TENANT = 72        # 另一个租户（跨租户用例）
ADMIN = 71               # 唯一系统治理主体（admin）
SECOND_ADMIN = 72        # 第二个 admin（用于「存在第二签发主体」用例）
MEMBER = 73              # 非系统治理主体（普通成员）
TU = 7101                # 目标 TenantUser（同租户、已授权）
TU_SPARE = 7102          # 同租户备用 TenantUser
TU_OTHER_TENANT = 7201   # 跨租户 TenantUser
PASSWORD = "admin-pw-123"
REASON = "sole-admin recovery test"


def _seed(connection) -> None:
    pw = hash_password(PASSWORD)
    connection.execute(text(
        "INSERT INTO tenants (id, code, name) VALUES "
        "(71, 'bootstrap-tenant', 'Bootstrap Tenant'), "
        "(72, 'other-tenant', 'Other Tenant')"))
    connection.execute(text(
        "INSERT INTO users (id, username, password_hash, role) VALUES "
        "(71, 'bootstrap-admin', :pw, 'admin'), "
        "(72, 'bootstrap-admin-2', :pw, 'admin'), "
        "(73, 'bootstrap-member', :pw, 'member')"), {"pw": pw})
    connection.execute(text(
        "INSERT INTO tenant_users (id, tenant_id, username, password_hash, status) VALUES "
        "(7101, 71, 'tu-main', 'hash', 'active'), "
        "(7102, 71, 'tu-spare', 'hash', 'active'), "
        "(7201, 72, 'tu-other', 'hash', 'active')"))
    # 系统级 platform_admin（is_system=1, tenant_id=NULL）+ 管理员分配
    connection.execute(text(
        "INSERT INTO roles (id, code, name, is_system, tenant_id) VALUES "
        "(1, 'platform_admin', '平台管理员', 1, NULL)"))
    connection.execute(text(
        "INSERT INTO system_role_assignments (id, user_id, role_id, created_at) VALUES "
        "(1, 71, 1, '2026-01-01T00:00:00')"))
    # 租户级 biz_admin 角色 + 权限
    connection.execute(text(
        "INSERT INTO roles (id, code, name, is_system, tenant_id) VALUES "
        "(2, 'biz_admin', '业务租户管理员', 0, 71)"))
    connection.execute(text(
        "INSERT INTO permissions (id, code, name) VALUES "
        "(1, 'project.read', 'r'), (2, 'project.write', 'w')"))
    connection.execute(text(
        "INSERT INTO role_permissions (id, role_id, permission_id) VALUES "
        "(1, 2, 1), (2, 2, 2)"))
    # 组织 + TenantUser 组织成员关系（租户 RBAC 载体）
    connection.execute(text(
        "INSERT INTO organizations (id, tenant_id, code, name) VALUES "
        "(1, 71, 'tenant-71-governance', 'Tenant Governance')"))
    connection.execute(text(
        "INSERT INTO memberships (id, tenant_id, organization_id, user_id, role_code) VALUES "
        "(1, 71, 1, 7101, 'biz_admin')"))
    # 管理员租户成员关系（未绑定）+ 治理主体资格
    # 注意：第二个 admin(72) 在本租户**没有**成员关系，
    # 因此默认场景下不存在第二合法签发主体（满足引导前置 N）。
    connection.execute(text(
        "INSERT INTO legacy_user_memberships (id, user_id, tenant_id, role_code) VALUES "
        "(1, 71, 71, 'member'), (2, 73, 71, 'member')"))
    connection.execute(text(
        "INSERT INTO tenant_governance_grants (id, tenant_id, user_id, created_at) VALUES "
        "(1, 71, 71, '2026-01-01T00:00:00')"))


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        _seed(conn)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _bootstrap(db, **kw):
    payload = dict(user_id=ADMIN, tenant_id=TENANT, tenant_user_id=TU,
                   operator_password=PASSWORD, reason=REASON, confirm=True)
    payload.update(kw)
    return bind_principal_sole_admin_bootstrap(db, **payload)


# --------------------------------------------------------------- 常规规则不变

def test_normal_self_binding_denied(db):
    """NORMAL SELF BINDING = DENIED（引导前后都必须拒绝）。"""
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        bind_principal(db, user_id=ADMIN, tenant_id=TENANT, tenant_user_id=TU,
                       actor_user_id=ADMIN, actor_password=PASSWORD,
                       reason="self bind attempt")
    assert "禁止自我签发身份绑定" in str(ei.value)


def test_normal_api_security_not_weakened():
    """NORMAL API SECURITY WEAKENED = 0：源码仍含自我签发禁令，无 allow_self 旁路。"""
    src = inspect.getsource(bind_principal)
    assert "uid == actor.id" in src
    assert "禁止自我签发身份绑定" in src
    assert "allow_self" not in src


def test_no_rest_endpoint_added():
    """引导恢复不在常规 REST/浏览器面上开放：源码无路由注册。"""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "identity_binding.py").read_text(
        encoding="utf-8")
    assert "APIRouter" not in src
    assert "@app." not in src
    assert "@router." not in src


# --------------------------------------------------------------- 失败前置条件

def test_invalid_operator_password_denied(db):
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db, operator_password="wrong-password")
    assert "口令校验失败" in str(ei.value)


def test_missing_operator_password_denied(db):
    with pytest.raises(IdentityBindingNotAllowedError):
        _bootstrap(db, operator_password="")


def test_without_confirmation_denied(db):
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db, confirm=False)
    assert "缺少显式" in str(ei.value)


def test_non_system_admin_target_denied(db):
    """MEMBER 不是系统治理主体 → 拒绝。"""
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db, user_id=MEMBER)
    assert "系统治理主体" in str(ei.value)


def test_wrong_tenant_denied(db):
    """目标租户与 TenantUser 所属租户不一致 → 拒绝（跨租户）。"""
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db, tenant_id=OTHER_TENANT)
    assert "治理主体" in str(ei.value) or "不存在" in str(ei.value)


def test_cross_tenant_tenantuser_denied(db):
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db, tenant_user_id=TU_OTHER_TENANT)
    assert "跨租户" in str(ei.value)


def test_tenantuser_already_bound_to_other_user_denied(db):
    """TU_SPARE 已被另一个 User 占用 → 拒绝。"""
    db.execute(text(
        "UPDATE legacy_user_memberships SET tenant_user_id=7102 WHERE id=2"))
    db.commit()
    with pytest.raises(IdentityBindingConflictError) as ei:
        _bootstrap(db, tenant_user_id=TU_SPARE)
    assert "已绑定到其他身份" in str(ei.value)


def test_membership_already_conflicting_denied(db):
    """目标成员关系已绑定到「另一个」TenantUser → 拒绝。"""
    db.execute(text(
        "UPDATE legacy_user_memberships SET tenant_user_id=7102 WHERE id=1"))
    db.commit()
    with pytest.raises(IdentityBindingConflictError) as ei:
        _bootstrap(db)
    assert "已绑定到其他租户身份" in str(ei.value)


def test_second_legitimate_binder_exists_denied(db):
    """存在第二合法签发主体（租户治理主体或 admin 且属该租户）→ 拒绝，改用常规流程。"""
    db.execute(text(
        "INSERT INTO tenant_governance_grants (id, tenant_id, user_id, created_at) VALUES "
        "(2, 71, 72, '2026-01-01T00:00:00')"))
    db.execute(text(
        "INSERT INTO legacy_user_memberships (id, user_id, tenant_id, role_code) VALUES "
        "(3, 72, 71, 'member')"))
    db.commit()
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db)
    assert "第二合法签发主体" in str(ei.value)


def test_missing_tenant_rbac_denied(db):
    """TenantUser 尚无租户 RBAC → 拒绝（引导不得补授权限）。"""
    db.execute(text("DELETE FROM memberships WHERE id=1"))
    db.commit()
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db)
    assert "租户 RBAC" in str(ei.value) or "组织成员关系" in str(ei.value)


def test_missing_governance_grant_denied(db):
    """目标用户不是该租户治理主体 → 拒绝。"""
    db.execute(text("DELETE FROM tenant_governance_grants WHERE id=1"))
    db.commit()
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db)
    assert "治理主体" in str(ei.value)


def test_tenant_scoped_platform_admin_role_denied(db):
    """platform_admin 若被改为租户级（非系统级）→ 拒绝引导。"""
    db.execute(text("UPDATE roles SET is_system=0, tenant_id=71 WHERE id=1"))
    db.commit()
    # platform_admin 被降级为租户级后，目标不再具备系统治理主体资格 → 必须 fail closed
    # （可能在 C 或 D 任一前置条件被拒绝，两者都是 DENIED）
    with pytest.raises(IdentityBindingNotAllowedError) as ei:
        _bootstrap(db)
    assert ("系统级" in str(ei.value)) or ("系统治理主体" in str(ei.value))


# --------------------------------------------------------------- 成功与幂等

def test_valid_sole_admin_recovery_pass(db):
    result = _bootstrap(db)
    assert result["status"] == "BOUND"
    assert result["user_id"] == ADMIN
    assert result["tenant_id"] == TENANT
    assert result["tenant_user_id"] == TU
    assert result["bootstrap"] is True
    # 审计真实可区分，且不伪造第二操作者
    assert "DEPLOYMENT-SOLE-ADMIN-BOOTSTRAP" in result["audit_reason"]
    assert result["actor_user_id"] == ADMIN

    # 绑定后身份桥可用
    assert resolve_principal(db, ADMIN, TENANT) is not None

    # 常规自我绑定依旧被拒绝
    with pytest.raises(IdentityBindingNotAllowedError):
        bind_principal(db, user_id=ADMIN, tenant_id=TENANT, tenant_user_id=TU_SPARE,
                       actor_user_id=ADMIN, actor_password=PASSWORD, reason="x")


def test_duplicate_same_binding_is_idempotent(db):
    first = _bootstrap(db)
    assert first["status"] == "BOUND"
    events_after_first = db.execute(
        text("SELECT count(*) FROM identity_binding_events")).scalar()

    second = _bootstrap(db)
    assert second["status"] == "ALREADY_BOUND"
    assert second["tenant_user_id"] == TU
    events_after_second = db.execute(
        text("SELECT count(*) FROM identity_binding_events")).scalar()
    # 幂等：不产生重复事件/重复授权状态
    assert events_after_second == events_after_first


def test_bootstrap_grants_no_authority(db):
    """引导不得创建任何权限：角色/权限/治理主体/系统角色数量不变。"""
    before = {
        "roles": db.execute(text("SELECT count(*) FROM roles")).scalar(),
        "permissions": db.execute(text("SELECT count(*) FROM permissions")).scalar(),
        "role_permissions": db.execute(text("SELECT count(*) FROM role_permissions")).scalar(),
        "grants": db.execute(text("SELECT count(*) FROM tenant_governance_grants")).scalar(),
        "sys_assign": db.execute(text("SELECT count(*) FROM system_role_assignments")).scalar(),
        "memberships": db.execute(text("SELECT count(*) FROM memberships")).scalar(),
        "users": db.execute(text("SELECT count(*) FROM users")).scalar(),
        "tenant_users": db.execute(text("SELECT count(*) FROM tenant_users")).scalar(),
    }
    _bootstrap(db)
    after = {
        "roles": db.execute(text("SELECT count(*) FROM roles")).scalar(),
        "permissions": db.execute(text("SELECT count(*) FROM permissions")).scalar(),
        "role_permissions": db.execute(text("SELECT count(*) FROM role_permissions")).scalar(),
        "grants": db.execute(text("SELECT count(*) FROM tenant_governance_grants")).scalar(),
        "sys_assign": db.execute(text("SELECT count(*) FROM system_role_assignments")).scalar(),
        "memberships": db.execute(text("SELECT count(*) FROM memberships")).scalar(),
        "users": db.execute(text("SELECT count(*) FROM users")).scalar(),
        "tenant_users": db.execute(text("SELECT count(*) FROM tenant_users")).scalar(),
    }
    assert before == after


def test_no_platform_admin_leak_to_tenant_role(db):
    """SYSTEM PLATFORM_ADMIN LEAK TO TENANT ROLE = 0。"""
    _bootstrap(db)
    # platform_admin 仍为系统级（tenant_id 为空）
    row = db.execute(text(
        "SELECT is_system, tenant_id FROM roles WHERE code='platform_admin'")).fetchone()
    assert row[0] == 1
    assert row[1] is None
    # 没有任何租户级角色被命名为 platform_admin
    assert db.execute(text(
        "SELECT count(*) FROM roles WHERE tenant_id IS NOT NULL "
        "AND code='platform_admin'")).scalar() == 0


def test_no_cross_tenant_authority_created(db):
    """CROSS_TENANT_AUTHORITY_CREATED = 0：仅写入本租户绑定与审计。"""
    _bootstrap(db)
    assert db.execute(text(
        "SELECT count(*) FROM identity_binding_events WHERE tenant_id<>71")).scalar() == 0
    assert db.execute(text(
        "SELECT count(*) FROM legacy_user_memberships "
        "WHERE user_id=71 AND tenant_id<>71 AND tenant_user_id IS NOT NULL")).scalar() == 0
    # 另一个租户的身份不受影响
    assert resolve_principal(db, ADMIN, OTHER_TENANT) is None
