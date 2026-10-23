"""Phase 7.2 legacy tenant migration and isolation acceptance tests.

All migration tests use temporary SQLite files.  HTTP/ORM tests use an isolated
in-memory database.  The real ``backend/bid_platform.db`` is never opened here.
"""
from __future__ import annotations

from pathlib import Path
import os
import subprocess
import sys

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
from auth import create_session, hash_password
from database import Base, get_db
from legacy_tenant_access import LegacyTenantDenied, bind_tenant
from legacy_tenant_migration import LEGACY_CODE, MigrationConflict, backfill, verify
from models import (
    BizProject,
    LegacyUserMembership,
    Project,
    Role,
    ScoreItem,
    Tenant,
    TenantUser,
    User,
)


BACKEND_DIR = Path(__file__).resolve().parent.parent


def _cfg(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_importing_main_does_not_create_or_migrate_database(tmp_path):
    target = tmp_path / "must-not-be-created.db"
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{target.as_posix()}"
    env["BID_SKIP_DEMO"] = "1"
    result = subprocess.run(
        [sys.executable, "-c", "import main; print('ok')"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"
    assert not target.exists(), "module import must never initialize a database"


@pytest.fixture()
def migrated_legacy_db(tmp_path):
    """A managed pre-7.2 database with explicit and unowned legacy rows."""
    path = tmp_path / "legacy.db"
    url = f"sqlite:///{path.as_posix()}"
    cfg = _cfg(url)
    command.upgrade(cfg, "3f1c0b7a9d24")
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO tenants (id, code, name, status) "
            "VALUES (10, 'explicit', 'Explicit Tenant', 'active')"
        ))
        conn.execute(sa.text(
            "INSERT INTO users (id, username, password_hash, role, must_change_password) "
            "VALUES (1, 'admin', 'x', 'admin', 0), (2, 'member', 'x', 'member', 0)"
        ))
        conn.execute(sa.text(
            "INSERT INTO roles (id, code, name, tenant_id, is_system) "
            "VALUES (1, 'platform_admin', 'Platform Admin', NULL, 1)"
        ))
        conn.execute(sa.text(
            "INSERT INTO projects (id, name) VALUES (100, 'explicit project'), (200, 'legacy project')"
        ))
        conn.execute(sa.text(
            "INSERT INTO score_items (id, project_id, name) VALUES (101, 100, 'score')"
        ))
        conn.execute(sa.text(
            "INSERT INTO resource_ownership (tenant_id, resource_type, resource_id) "
            "VALUES (10, 'project', 100)"
        ))
    yield cfg, engine
    engine.dispose()


def test_upgrade_backfills_deterministically_without_copying_users(migrated_legacy_db):
    cfg, engine = migrated_legacy_db
    command.upgrade(cfg, "head")

    with engine.begin() as conn:
        default_id = conn.execute(sa.text(
            "SELECT id FROM tenants WHERE code=:code"
        ), {"code": LEGACY_CODE}).scalar_one()
        assert conn.execute(sa.text(
            "SELECT tenant_id FROM projects WHERE id=100"
        )).scalar_one() == 10
        assert conn.execute(sa.text(
            "SELECT tenant_id FROM score_items WHERE id=101"
        )).scalar_one() == 10
        assert conn.execute(sa.text(
            "SELECT tenant_id FROM projects WHERE id=200"
        )).scalar_one() == default_id

        memberships = conn.execute(sa.text(
            "SELECT user_id, tenant_id, role_code FROM legacy_user_memberships ORDER BY user_id"
        )).all()
        assert memberships == [(1, default_id, "member"), (2, default_id, "member")]
        assert conn.execute(sa.text("SELECT count(*) FROM tenant_users")).scalar_one() == 0
        assert conn.execute(sa.text(
            "SELECT tenant_id, is_system FROM roles WHERE code='platform_admin'"
        )).one() == (None, 1)

        second = backfill(conn)
        assert second["memberships_created"] == 0
        assert verify(conn)["unresolved"] == 0
        assert conn.execute(sa.text(
            "SELECT count(*) FROM legacy_user_memberships"
        )).scalar_one() == 2
        assert conn.execute(sa.text(
            "SELECT count(*) FROM tenants WHERE code=:code"
        ), {"code": LEGACY_CODE}).scalar_one() == 1


def test_conflicting_explicit_ownership_aborts_atomically(migrated_legacy_db):
    cfg, engine = migrated_legacy_db
    command.upgrade(cfg, "72a001")
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO tenants (id, code, name, status) VALUES (20, 'other', 'Other', 'active')"
        ))
        conn.execute(sa.text("UPDATE projects SET tenant_id=20 WHERE id=100"))

    with pytest.raises(MigrationConflict, match="MIGRATION CONFLICT"):
        command.upgrade(cfg, "head")

    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one() == "72a001"
        assert conn.execute(sa.text(
            "SELECT count(*) FROM tenants WHERE code=:code"
        ), {"code": LEGACY_CODE}).scalar_one() == 0
        assert conn.execute(sa.text(
            "SELECT count(*) FROM legacy_user_memberships"
        )).scalar_one() == 0
        assert conn.execute(sa.text(
            "SELECT tenant_id FROM projects WHERE id=100"
        )).scalar_one() == 20


def test_enforced_schema_rejects_cross_tenant_child_fk(migrated_legacy_db):
    cfg, engine = migrated_legacy_db
    command.upgrade(cfg, "head")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        default_id = conn.execute(sa.text(
            "SELECT id FROM tenants WHERE code=:code"
        ), {"code": LEGACY_CODE}).scalar_one()
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text(
                "INSERT INTO score_items (id, project_id, tenant_id, name) "
                "VALUES (999, 100, :tenant, 'cross tenant')"
            ), {"tenant": default_id})


@pytest.fixture()
def scoped_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    t1 = Tenant(code="t1", name="Tenant 1", status="active")
    t2 = Tenant(code="t2", name="Tenant 2", status="active")
    db.add_all([t1, t2])
    db.flush()
    user = User(username="legacy", password_hash=hash_password("password"), role="admin")
    db.add_all([user, LegacyUserMembership(user=user, tenant_id=t1.id, role_code="member")])
    db.add_all([
        Project(name="tenant one", tenant_id=t1.id),
        Project(name="tenant two", tenant_id=t2.id),
    ])
    # V1.0-42 canonical 收敛：/api/projects 列表唯一权威 = canonical BizProject
    # （未桥接的 legacy Project 不投影，Phase 32 SPEC §3）。HTTP 层用例断言
    # 列表内容，故按 canonical 权威播种同名 BizProject；legacy Project 行保留
    # 供 ORM 层 scoped-session 用例（test_scoped_session_*）使用，两表互不干扰。
    db.add_all([
        BizProject(name="tenant one", tenant_id=t1.id, status="active", code="BP-t1-one"),
        BizProject(name="tenant two", tenant_id=t2.id, status="active", code="BP-t2-two"),
    ])
    db.commit()
    yield db, engine, t1, t2, user
    db.close()
    engine.dispose()


def test_scoped_session_filters_reads_and_validates_writes(scoped_db):
    db, _engine, t1, t2, _user = scoped_db
    bind_tenant(db, t1.id)
    assert [p.name for p in db.query(Project).order_by(Project.id)] == ["tenant one"]
    assert db.query(Project).filter(Project.tenant_id == t2.id).first() is None

    child = ScoreItem(project_id=db.query(Project).one().id, name="same tenant")
    db.add(child)
    db.commit()
    assert child.tenant_id == t1.id

    db.add(Project(name="forbidden", tenant_id=t2.id))
    with pytest.raises(LegacyTenantDenied, match="Cross-tenant"):
        db.commit()
    db.rollback()


def test_http_tenant_membership_selects_scope_and_denies_other_tenant(scoped_db):
    # V1.0-42 canonical 收敛：列表权威 = canonical BizProject（fixture 已播种
    # 同名 BizProject）。本用例验证的租户选择/隔离不变量不变：单成员自动定向、
    # 多成员须显式选择、非成员 404、歧义 403。
    db, _engine, t1, t2, user = scoped_db
    token = create_session(db, user.id)
    app_main.app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app_main.app)
        auth = {"Authorization": f"Bearer {token}"}
        response = client.get("/api/projects", headers=auth)
        assert response.status_code == 200, response.text
        assert [row["name"] for row in response.json()] == ["tenant one"]

        denied = client.get("/api/projects", headers={**auth, "X-Tenant-ID": str(t2.id)})
        assert denied.status_code == 404

        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t2.id, role_code="member"))
        db.commit()
        ambiguous = client.get("/api/projects", headers=auth)
        assert ambiguous.status_code == 403
        selected = client.get("/api/projects", headers={**auth, "X-Tenant-ID": str(t2.id)})
        assert selected.status_code == 200
        assert [row["name"] for row in selected.json()] == ["tenant two"]
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)


def test_new_legacy_user_gets_one_member_membership_not_tenant_user(scoped_db):
    db, _engine, _t1, _t2, _user = scoped_db
    created = User(username="new-user", password_hash="x", role="member")
    db.add(created)
    db.commit()
    db.refresh(created)
    assert db.query(LegacyUserMembership).filter_by(user_id=created.id).count() == 1
    assert db.query(LegacyUserMembership).filter_by(user_id=created.id).one().role_code == "member"
    assert db.query(TenantUser).filter_by(username="new-user").count() == 0

    created.name = "updated"
    db.commit()
    assert db.query(LegacyUserMembership).filter_by(user_id=created.id).count() == 1
