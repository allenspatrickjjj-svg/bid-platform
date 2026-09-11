"""Phase 10.4-D — 服务端身份桥解析器（fail closed）。

解析只依据服务端已认证的 User 与已校验的租户；未绑定、跨租户残留、
已停用或非法入参一律解析失败。解析成功**不代表获得任何权限**。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from database import Base
from identity_bridge import (
    IdentityNotBoundError,
    principal_id,
    require_principal,
    resolve_principal,
)
from models import TenantUser


TENANT_A = 71
TENANT_B = 72
USER_A = 71
USER_B = 72
TU_A_ACTIVE = 7101
TU_A_DISABLED = 7102
TU_B_ACTIVE = 7201


def _seed(connection) -> None:
    connection.execute(text(
        "INSERT INTO tenants (id, code, name) VALUES "
        "(71, 'bridge-resolve-a', 'Resolve A'), (72, 'bridge-resolve-b', 'Resolve B')"
    ))
    connection.execute(text(
        "INSERT INTO users (id, username, password_hash, role) VALUES "
        "(71, 'resolve-legacy-a', 'hash', 'member'), "
        "(72, 'resolve-legacy-b', 'hash', 'member')"
    ))
    connection.execute(text(
        "INSERT INTO tenant_users "
        "(id, tenant_id, username, password_hash, status) VALUES "
        "(7101, 71, 'resolve-tu-a', 'hash', 'active'), "
        "(7102, 71, 'resolve-tu-disabled', 'hash', 'disabled'), "
        "(7201, 72, 'resolve-tu-b', 'hash', 'active')"
    ))
    connection.execute(text(
        "INSERT INTO legacy_user_memberships "
        "(id, user_id, tenant_id, role_code, tenant_user_id) VALUES "
        "(1, 71, 71, 'member', 7101), "
        "(2, 71, 72, 'member', NULL), "
        "(3, 72, 71, 'member', 7102), "
        "(4, 72, 72, 'member', 7201)"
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


def test_bound_active_membership_resolves_to_tenant_user(db):
    principal = resolve_principal(db, USER_A, TENANT_A)
    assert isinstance(principal, TenantUser)
    assert principal.id == TU_A_ACTIVE
    assert principal.tenant_id == TENANT_A


def test_unbound_membership_resolves_to_none(db):
    assert resolve_principal(db, USER_A, TENANT_B) is None


def test_missing_membership_resolves_to_none(db):
    assert resolve_principal(db, 9999, TENANT_A) is None
    assert resolve_principal(db, USER_A, 9999) is None


def test_disabled_principal_resolves_to_none(db):
    # Bound, but the TenantUser is disabled: fail closed.
    assert resolve_principal(db, USER_B, TENANT_A) is None


@pytest.mark.parametrize("user_id", [0, -1, None, "x", 1.5])
def test_invalid_user_id_resolves_to_none(db, user_id):
    assert resolve_principal(db, user_id, TENANT_A) is None


@pytest.mark.parametrize("tenant_id", [0, -1, None, "x"])
def test_invalid_tenant_id_resolves_to_none(db, tenant_id):
    assert resolve_principal(db, USER_A, tenant_id) is None


def test_same_user_resolves_independently_per_tenant(db):
    # User 72 is bound to a disabled principal in tenant 71 and an active one
    # in tenant 72; each tenant resolves on its own.
    assert resolve_principal(db, USER_B, TENANT_A) is None
    assert resolve_principal(db, USER_B, TENANT_B).id == TU_B_ACTIVE


def test_require_principal_returns_or_fails_closed(db):
    assert require_principal(db, USER_A, TENANT_A).id == TU_A_ACTIVE
    for user_id, tenant_id in ((USER_A, TENANT_B), (9999, TENANT_A), (0, 0)):
        with pytest.raises(IdentityNotBoundError):
            require_principal(db, user_id, tenant_id)


def test_principal_id_matches_resolution(db):
    assert principal_id(db, USER_A, TENANT_A) == TU_A_ACTIVE
    assert principal_id(db, USER_A, TENANT_B) is None


def test_resolution_grants_no_role_and_has_no_side_effects(db):
    before = db.execute(text("SELECT COUNT(*) FROM memberships")).scalar_one()
    resolve_principal(db, USER_A, TENANT_A)
    require_principal(db, USER_A, TENANT_A)
    # 解析是纯读取：不创建 Membership / 角色，也不产生待 flush 的变更。
    assert db.execute(text("SELECT COUNT(*) FROM memberships")).scalar_one() == before
    assert db.execute(text("SELECT COUNT(*) FROM tenant_users")).scalar_one() == 3
    assert not db.new and not db.dirty


def test_cross_tenant_residue_fails_closed():
    """复合外键建立前的历史库可能残留跨租户绑定；解析必须再次判定。

    该用例刻意关闭 SQLite 外键强制，写入一条跨租户残留行。
    """
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    with tmp_engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        connection.execute(text(
            "INSERT INTO tenants (id, code, name) VALUES "
            "(81, 'residue-a', 'A'), (82, 'residue-b', 'B')"
        ))
        connection.execute(text(
            "INSERT INTO users (id, username, password_hash, role) VALUES "
            "(81, 'residue-user', 'hash', 'member')"
        ))
        connection.execute(text(
            "INSERT INTO tenant_users "
            "(id, tenant_id, username, password_hash, status) VALUES "
            "(8101, 82, 'residue-tu', 'hash', 'active')"
        ))
        # tenant_user 8101 属于租户 82，却绑到租户 81 的成员关系上。
        connection.execute(text(
            "INSERT INTO legacy_user_memberships "
            "(id, user_id, tenant_id, role_code, tenant_user_id) VALUES "
            "(1, 81, 81, 'member', 8101)"
        ))
    session = sessionmaker(bind=tmp_engine)()
    try:
        assert resolve_principal(session, 81, 81) is None
    finally:
        session.close()
    tmp_engine.dispose()
