"""Phase 10.4-D — 身份绑定签发 / 撤销与审计。

覆盖：特权管理动作授权、口令重新认证、租户作用域、禁止自我签发、
跨租户与已停用拒绝、冲突拒绝、撤销后 fail closed、append-only 审计，
以及「绑定不授予任何角色」。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from auth import hash_password
from database import Base
from identity_bridge import resolve_principal
from identity_binding import (
    IdentityBindingError,
    IdentityBindingConflictError,
    IdentityBindingNotAllowedError,
    IdentityBindingNotFoundError,
    bind_principal,
    binding_events,
    revoke_binding,
)


TENANT_A = 61
TENANT_B = 62
ADMIN_A = 61          # admin，仅属于租户 61
MEMBER_A = 62         # 普通成员，属于租户 61
OTHER_ADMIN = 63      # 另一个 admin，属于租户 61
OUTSIDER = 99         # 不属于任何租户
TU_A = 6101
TU_A_SPARE = 6102
TU_A_DISABLED = 6103
TU_B = 6201
PASSWORD = "admin-pw-123"


def _seed(connection) -> None:
    pw = hash_password(PASSWORD)
    connection.execute(text(
        "INSERT INTO tenants (id, code, name) VALUES "
        "(61, 'bind-tenant-a', 'Bind A'), (62, 'bind-tenant-b', 'Bind B')"
    ))
    connection.execute(text(
        "INSERT INTO users (id, username, password_hash, role) VALUES "
        "(61, 'bind-admin-a', :pw, 'admin'), "
        "(62, 'bind-member-a', :pw, 'member'), "
        "(63, 'bind-admin-b', :pw, 'admin'), "
        "(99, 'bind-outsider', :pw, 'admin')"
    ), {"pw": pw})
    connection.execute(text(
        "INSERT INTO tenant_users "
        "(id, tenant_id, username, password_hash, status) VALUES "
        "(6101, 61, 'bind-tu-a', 'hash', 'active'), "
        "(6102, 61, 'bind-tu-spare', 'hash', 'active'), "
        "(6103, 61, 'bind-tu-disabled', 'hash', 'disabled'), "
        "(6201, 62, 'bind-tu-b', 'hash', 'active')"
    ))
    connection.execute(text(
        "INSERT INTO legacy_user_memberships "
        "(id, user_id, tenant_id, role_code) VALUES "
        "(1, 61, 61, 'member'), "
        "(2, 62, 61, 'member'), "
        "(3, 63, 61, 'member'), "
        "(4, 61, 62, 'member')"
    ))


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    with tmp_engine.begin() as connection:
        _seed(connection)
    session = sessionmaker(bind=tmp_engine)()
    yield session
    session.close()
    tmp_engine.dispose()


def _bind(db, **overrides):
    values = {
        "user_id": MEMBER_A,
        "tenant_id": TENANT_A,
        "tenant_user_id": TU_A,
        "actor_user_id": ADMIN_A,
        "actor_password": PASSWORD,
    }
    values.update(overrides)
    return bind_principal(db, **values)


# ---------------------------------------------------------------- 签发


def test_admin_can_bind_member_and_resolver_then_resolves(db):
    result = _bind(db, reason="入职授权")
    assert result["action"] == "bind"
    assert result["tenant_user_id"] == TU_A
    assert result["bound_by"] == ADMIN_A

    principal = resolve_principal(db, MEMBER_A, TENANT_A)
    assert principal is not None and principal.id == TU_A


def test_bind_records_provenance_on_membership(db):
    _bind(db)
    row = db.execute(text(
        "SELECT tenant_user_id, bridge_bound_at, bridge_bound_by "
        "FROM legacy_user_memberships WHERE id=2"
    )).first()
    assert row[0] == TU_A
    assert row[1] and row[2] == ADMIN_A


def test_non_admin_cannot_bind(db):
    with pytest.raises(IdentityBindingNotAllowedError):
        _bind(db, actor_user_id=MEMBER_A)


def test_wrong_password_is_rejected(db):
    with pytest.raises(IdentityBindingNotAllowedError):
        _bind(db, actor_password="wrong-password")


def test_missing_password_is_rejected(db):
    with pytest.raises(IdentityBindingNotAllowedError):
        _bind(db, actor_password="")


def test_actor_must_belong_to_target_tenant(db):
    # 管理员 61 在租户 62 没有成员关系（成员关系 4 属于用户 61/租户 62，
    # 这里改用外部管理员 99 演示跨租户拒绝）。
    with pytest.raises(IdentityBindingNotAllowedError):
        _bind(db, actor_user_id=OUTSIDER)


def test_self_binding_is_forbidden(db):
    with pytest.raises(IdentityBindingNotAllowedError):
        _bind(db, user_id=ADMIN_A)


def test_cross_tenant_tenant_user_is_rejected(db):
    with pytest.raises(IdentityBindingNotAllowedError):
        _bind(db, tenant_user_id=TU_B)


def test_disabled_tenant_user_is_rejected(db):
    with pytest.raises(IdentityBindingNotAllowedError):
        _bind(db, tenant_user_id=TU_A_DISABLED)


def test_missing_tenant_user_is_rejected(db):
    with pytest.raises(IdentityBindingNotFoundError):
        _bind(db, tenant_user_id=999999)


def test_target_outside_tenant_is_rejected(db):
    with pytest.raises(IdentityBindingNotFoundError):
        _bind(db, user_id=OUTSIDER)


def test_rebinding_without_revoke_is_conflict(db):
    _bind(db)
    with pytest.raises(IdentityBindingConflictError):
        _bind(db, tenant_user_id=TU_A_SPARE)


def test_same_tenant_user_cannot_bind_two_identities(db):
    _bind(db)
    with pytest.raises(IdentityBindingConflictError):
        _bind(db, user_id=OTHER_ADMIN)


@pytest.mark.parametrize("value", [0, -1, None, "x"])
def test_invalid_identifiers_are_rejected(db, value):
    with pytest.raises(IdentityBindingError):
        _bind(db, user_id=value)
    with pytest.raises(IdentityBindingError):
        _bind(db, tenant_user_id=value)


def test_overlong_reason_is_rejected(db):
    with pytest.raises(IdentityBindingError):
        _bind(db, reason="x" * 501)


def test_binding_grants_no_role(db):
    _bind(db)
    # 绑定只证明身份对应：不写 RBAC 成员关系、不建角色。
    assert db.execute(text("SELECT COUNT(*) FROM memberships")).scalar_one() == 0
    assert db.execute(text("SELECT COUNT(*) FROM roles WHERE is_system=0")).scalar_one() == 0


# ---------------------------------------------------------------- 撤销


def test_revoke_clears_binding_and_resolver_fails_closed(db):
    _bind(db)
    assert resolve_principal(db, MEMBER_A, TENANT_A) is not None

    result = revoke_binding(
        db, user_id=MEMBER_A, tenant_id=TENANT_A,
        actor_user_id=ADMIN_A, actor_password=PASSWORD, reason="离职")
    assert result["action"] == "revoke"
    assert result["tenant_user_id"] == TU_A

    assert resolve_principal(db, MEMBER_A, TENANT_A) is None
    row = db.execute(text(
        "SELECT tenant_user_id, bridge_bound_at, bridge_bound_by "
        "FROM legacy_user_memberships WHERE id=2"
    )).first()
    assert row == (None, None, None)


def test_revoke_requires_admin_and_password(db):
    _bind(db)
    with pytest.raises(IdentityBindingNotAllowedError):
        revoke_binding(db, user_id=MEMBER_A, tenant_id=TENANT_A,
                       actor_user_id=MEMBER_A, actor_password=PASSWORD)
    with pytest.raises(IdentityBindingNotAllowedError):
        revoke_binding(db, user_id=MEMBER_A, tenant_id=TENANT_A,
                       actor_user_id=ADMIN_A, actor_password="bad")


def test_revoke_when_unbound_is_not_found(db):
    with pytest.raises(IdentityBindingNotFoundError):
        revoke_binding(db, user_id=MEMBER_A, tenant_id=TENANT_A,
                       actor_user_id=ADMIN_A, actor_password=PASSWORD)


def test_revoked_tenant_user_can_be_rebound(db):
    _bind(db)
    revoke_binding(db, user_id=MEMBER_A, tenant_id=TENANT_A,
                   actor_user_id=ADMIN_A, actor_password=PASSWORD)
    _bind(db, tenant_user_id=TU_A_SPARE)
    assert resolve_principal(db, MEMBER_A, TENANT_A).id == TU_A_SPARE


# ---------------------------------------------------------------- 审计


def test_events_are_append_only_and_survive_revoke(db):
    _bind(db, reason="first")
    revoke_binding(db, user_id=MEMBER_A, tenant_id=TENANT_A,
                   actor_user_id=ADMIN_A, actor_password=PASSWORD, reason="second")

    rows = binding_events(db, user_id=MEMBER_A, tenant_id=TENANT_A)
    assert [row["action"] for row in rows] == ["bind", "revoke"]
    assert rows[0]["tenant_user_id"] == TU_A
    assert rows[0]["actor_user_id"] == ADMIN_A
    assert rows[0]["reason"] == "first"
    # 撤销事件保留被解绑的对象，历史不因撤销而丢失。
    assert rows[1]["tenant_user_id"] == TU_A
    assert rows[1]["reason"] == "second"


def test_events_filter_by_tenant_and_user(db):
    _bind(db)
    assert binding_events(db, tenant_id=TENANT_B) == []
    assert len(binding_events(db, tenant_id=TENANT_A)) == 1
    assert len(binding_events(db, user_id=MEMBER_A)) == 1
    assert len(binding_events(db, user_id=OTHER_ADMIN)) == 0


def test_events_limit_is_bounded(db):
    _bind(db)
    assert len(binding_events(db, limit=0)) == 1   # 非法 limit 回落默认
    assert len(binding_events(db, limit=1)) == 1
