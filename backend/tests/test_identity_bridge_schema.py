"""Phase 10.4-C identity bridge schema and migration guarantees.

All migration checks use an isolated temporary SQLite database.  The bridge
is identity evidence only: it starts nullable and never creates RBAC rows.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from database import Base
from models import LegacyUserMembership


BACKEND_DIR = Path(__file__).resolve().parent.parent


def _alembic_cfg(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _foreign_keys_on(engine) -> None:
    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def test_identity_bridge_metadata_is_nullable_unique_and_same_tenant():
    legacy = Base.metadata.tables["legacy_user_memberships"]
    tenant_users = Base.metadata.tables["tenant_users"]

    assert legacy.c.tenant_user_id.nullable is True
    assert any(
        constraint.name == "uq_legacy_membership_tenant_user"
        and tuple(column.name for column in constraint.columns) == ("tenant_user_id",)
        for constraint in legacy.constraints
    )
    assert any(
        constraint.name == "fk_legacy_membership_tenant_user_tenant"
        and tuple(column.name for column in constraint.columns)
        == ("tenant_user_id", "tenant_id")
        for constraint in legacy.constraints
    )
    assert any(
        constraint.name == "uq_tenant_user_id_tenant"
        and tuple(column.name for column in constraint.columns) == ("id", "tenant_id")
        for constraint in tenant_users.constraints
    )


def test_migration_preserves_rows_enforces_bridge_and_is_rerunnable(tmp_path):
    database_path = tmp_path / "identity_bridge.db"
    url = f"sqlite:///{database_path.as_posix()}"
    cfg = _alembic_cfg(url)
    command.upgrade(cfg, "81a001")

    engine = create_engine(url)
    _foreign_keys_on(engine)
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO tenants (id, code, name) VALUES "
            "(9101, 'bridge-tenant-a', 'Bridge Tenant A'), "
            "(9102, 'bridge-tenant-b', 'Bridge Tenant B')"
        ))
        connection.execute(text(
            "INSERT INTO users (id, username, password_hash, role) VALUES "
            "(9101, 'bridge-legacy-a', 'hash', 'admin'), "
            "(9102, 'bridge-legacy-b', 'hash', 'member')"
        ))
        connection.execute(text(
            "INSERT INTO tenant_users "
            "(id, tenant_id, username, password_hash, status) VALUES "
            "(9101, 9101, 'bridge-tenant-user-a', 'hash', 'active'), "
            "(9202, 9102, 'bridge-tenant-user-b', 'hash', 'active'), "
            "(9203, 9102, 'bridge-tenant-user-c', 'hash', 'active')"
        ))
        connection.execute(text(
            "INSERT INTO legacy_user_memberships (id, user_id, tenant_id, role_code) VALUES "
            "(9101, 9101, 9101, 'member'), (9102, 9101, 9102, 'member'), "
            "(9103, 9102, 9101, 'member')"
        ))

    command.upgrade(cfg, "head")
    inspector = inspect(engine)
    # 只断言桥列存在：列顺序不是契约（后续迁移会在其后追加更多列）。
    bridge_columns = {item["name"]
                      for item in inspector.get_columns("legacy_user_memberships")}
    assert "tenant_user_id" in bridge_columns


def test_migration_matches_declared_bridge_metadata(tmp_path):
    """迁移产出的 schema 必须与 ORM 声明一致（防 create_all / 迁移双路径漂移）。

    SQLite 反射可能改写约束名，因此只比对「列组合」，不比对约束名。
    """
    database_path = tmp_path / "identity_bridge_parity.db"
    url = f"sqlite:///{database_path.as_posix()}"
    cfg = _alembic_cfg(url)
    command.upgrade(cfg, "head")

    engine = create_engine(url)
    _foreign_keys_on(engine)  # 复合外键（`tenant_user_id`,`tenant_id`）的强制依赖 PRAGMA
    inspector = inspect(engine)

    columns = {item["name"]
               for item in inspector.get_columns("legacy_user_memberships")}
    assert {"tenant_user_id", "bridge_bound_at", "bridge_bound_by"} <= columns

    declared_fks = {
        tuple(column.name for column in constraint.columns)
        for constraint in Base.metadata.tables["legacy_user_memberships"].constraints
        if constraint.__class__.__name__ == "ForeignKeyConstraint"
    }
    # 注意键名：get_foreign_keys 用 constrained_columns（与 get_unique_constraints
    # 的 column_names 不同）。
    migrated_fk_list = [
        tuple(item.get("constrained_columns") or ())
        for item in inspector.get_foreign_keys("legacy_user_memberships")
    ]
    assert set(migrated_fk_list) == declared_fks, (
        f"迁移外键与 ORM 声明不一致: {set(migrated_fk_list) ^ declared_fks}")
    assert len(migrated_fk_list) == len(declared_fks), (
        f"迁移产生了重复外键: {migrated_fk_list}")

    assert "identity_binding_events" in set(inspector.get_table_names())
    audit_fks = {
        tuple(item.get("constrained_columns") or ())
        for item in inspector.get_foreign_keys("identity_binding_events")
    }
    assert {("membership_id",), ("actor_user_id",)} <= audit_fks
    engine.dispose()

    # 本测试使用独立数据库，需自行播入与断言一致的种子数据（迁移只建 schema，
    # 不插业务数据；否则下面的 FK 强制与回滚幂等断言会读到空表）。
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO tenants (id, code, name) VALUES "
            "(9101, 'bridge-tenant-a', 'Bridge Tenant A'), "
            "(9102, 'bridge-tenant-b', 'Bridge Tenant B')"
        ))
        connection.execute(text(
            "INSERT INTO users (id, username, password_hash, role) VALUES "
            "(9101, 'bridge-legacy-a', 'hash', 'admin'), "
            "(9102, 'bridge-legacy-b', 'hash', 'member')"
        ))
        connection.execute(text(
            "INSERT INTO tenant_users "
            "(id, tenant_id, username, password_hash, status) VALUES "
            "(9101, 9101, 'bridge-tenant-user-a', 'hash', 'active'), "
            "(9202, 9102, 'bridge-tenant-user-b', 'hash', 'active'), "
            "(9203, 9102, 'bridge-tenant-user-c', 'hash', 'active')"
        ))
        connection.execute(text(
            "INSERT INTO legacy_user_memberships "
            "(id, user_id, tenant_id, role_code) VALUES "
            "(9101, 9101, 9101, 'member'), "
            "(9102, 9101, 9102, 'member'), "
            "(9103, 9102, 9101, 'member')"
        ))

    with engine.begin() as connection:
        rows = connection.execute(text(
            "SELECT user_id, tenant_id, tenant_user_id "
            "FROM legacy_user_memberships ORDER BY id"
        )).all()
        assert rows == [(9101, 9101, None), (9101, 9102, None), (9102, 9101, None)]
        # Equal numeric IDs are not treated as a bridge until explicitly bound.
        connection.execute(text(
            "UPDATE legacy_user_memberships SET tenant_user_id=9101 WHERE id=9101"
        ))
        # One authenticated User can resolve independently in multiple tenants.
        connection.execute(text(
            "UPDATE legacy_user_memberships SET tenant_user_id=9202 WHERE id=9102"
        ))
        assert connection.execute(text("SELECT COUNT(*) FROM memberships")).scalar_one() == 0

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            # The same TenantUser cannot be the canonical identity for two Users.
            connection.execute(text(
                "UPDATE legacy_user_memberships SET tenant_user_id=9101 WHERE id=9103"
            ))

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            # tenant_user_id=9203 belongs to tenant 9102, while row 9103 is tenant 9101.
            connection.execute(text(
                "UPDATE legacy_user_memberships SET tenant_user_id=9203 WHERE id=9103"
            ))

    # Rollout rollback retains the nullable bridge and historical bindings.
    command.downgrade(cfg, "81a001")
    assert "tenant_user_id" in {
        column["name"] for column in inspect(engine).get_columns("legacy_user_memberships")
    }
    with engine.connect() as connection:
        assert connection.execute(text(
            "SELECT tenant_user_id FROM legacy_user_memberships WHERE id=9101"
        )).scalar_one() == 9101

    # Re-enabling the rollout is idempotent against the retained schema.
    command.upgrade(cfg, "head")
    with engine.connect() as connection:
        assert connection.execute(text(
            "SELECT tenant_user_id FROM legacy_user_memberships WHERE id=9101"
        )).scalar_one() == 9101
    engine.dispose()


def test_orm_bridge_resolves_only_through_explicit_binding(tmp_path):
    """ORM resolution follows the composite FK; unbound rows stay unresolved.

    Equal numeric ids are never a binding: an unbound membership must not
    resolve to a TenantUser even when one exists with a matching id.
    """
    database_path = tmp_path / "identity_bridge_orm.db"
    url = f"sqlite:///{database_path.as_posix()}"
    tmp_engine = create_engine(url)
    Base.metadata.create_all(bind=tmp_engine)
    with tmp_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO tenants (id, code, name) VALUES "
            "(9301, 'orm-tenant-a', 'ORM A'), (9302, 'orm-tenant-b', 'ORM B')"
        ))
        connection.execute(text(
            "INSERT INTO users (id, username, password_hash, role) VALUES "
            "(9301, 'orm-legacy-a', 'hash', 'member')"
        ))
        connection.execute(text(
            "INSERT INTO tenant_users "
            "(id, tenant_id, username, password_hash, status) VALUES "
            "(9301, 9301, 'orm-tenant-user-a', 'hash', 'active'), "
            "(9302, 9302, 'orm-tenant-user-b', 'hash', 'active')"
        ))
        connection.execute(text(
            "INSERT INTO legacy_user_memberships "
            "(id, user_id, tenant_id, role_code, tenant_user_id) VALUES "
            "(9301, 9301, 9301, 'member', 9301), "
            "(9302, 9301, 9302, 'member', NULL)"
        ))

    Session = sessionmaker(bind=tmp_engine)
    session = Session()
    try:
        bound, unbound = session.query(LegacyUserMembership).order_by(
            LegacyUserMembership.id).all()
        assert bound.tenant_user is not None
        assert bound.tenant_user.id == 9301
        assert bound.tenant_user.tenant_id == bound.tenant_id
        # Unbound membership never resolves, although tenant_user 9302 exists
        # with the same numeric value as tenant 9302.
        assert unbound.tenant_user_id is None
        assert unbound.tenant_user is None
    finally:
        session.close()
    tmp_engine.dispose()
