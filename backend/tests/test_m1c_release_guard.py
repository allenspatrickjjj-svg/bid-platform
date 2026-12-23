"""M1C 发布兼容（COMPAT-03）：启动建表旁路 + 质量整改功能闸门。

覆盖两条 P0：
1. 发布模式下 ``BID_AUTO_MIGRATE=0`` 不得执行 ``Base.metadata.create_all``，
   否则迁移链已排除的表（remediation_tasks）会被启动过程隐式建出来。
2. 质量整改功能未纳入发布时，相关 API 必须返回结构化 503，且不泄漏 SQL；
   判断依据是显式功能开关，与数据库里是否残留该表无关。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import main as app_main
from auth import require_password_current
from database import Base, get_db
from legacy_tenant_http import require_legacy_tenant
from models import Tenant

DISABLED = "QUALITY_REMEDIATION_NOT_INCLUDED"
STORAGE = "QUALITY_REMEDIATION_STORAGE_UNAVAILABLE"


# ------------------------------------------------------------------ 启动建表

def _fresh_sqlite(tmp_path, name="db.sqlite"):
    return create_engine(f"sqlite:///{tmp_path / name}", future=True)


def test_release_mode_never_runs_create_all(tmp_path, monkeypatch):
    """发布模式 + 关闭自动迁移 → 一张表都不建，结构交给 alembic。"""
    monkeypatch.setenv("BID_AUTO_MIGRATE", "0")
    monkeypatch.setenv("BID_RELEASE_MODE", "1")
    from config import get_settings
    get_settings.cache_clear()

    engine = _fresh_sqlite(tmp_path)
    action = database.init_db(target_engine=engine)
    tables = inspect(engine).get_table_names()

    assert action == "skipped"
    assert tables == [], f"发布模式不得建表，实际建了 {tables[:5]}"
    assert not inspect(engine).has_table("remediation_tasks")
    assert not inspect(engine).has_table("alembic_version")
    engine.dispose()


def test_release_mode_via_app_env_prod(tmp_path, monkeypatch):
    """APP_ENV=prod 等价于发布模式，同样不得 create_all。"""
    monkeypatch.setenv("BID_AUTO_MIGRATE", "0")
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    monkeypatch.setenv("BID_SYSTEM_BOOTSTRAP_TOKEN", "y" * 40)
    from config import get_settings
    get_settings.cache_clear()

    engine = _fresh_sqlite(tmp_path)
    assert database.init_db(target_engine=engine) == "skipped"
    assert inspect(engine).get_table_names() == []
    engine.dispose()


def test_dev_auto_migrate_off_keeps_create_all(tmp_path, monkeypatch):
    """非发布模式保留既有能力：auto=0 仍然 create_all（dev/测试不回归）。"""
    monkeypatch.setenv("BID_AUTO_MIGRATE", "0")
    monkeypatch.delenv("BID_RELEASE_MODE", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    from config import get_settings
    get_settings.cache_clear()

    engine = _fresh_sqlite(tmp_path)
    assert database.init_db(target_engine=engine) == "skipped"
    assert inspect(engine).has_table("biz_projects")
    assert not inspect(engine).has_table("alembic_version")
    engine.dispose()


def test_schema_create_all_can_be_disabled_explicitly(tmp_path, monkeypatch):
    """非发布模式也可用 BID_SCHEMA_CREATE_ALL=0 显式关闭建表。"""
    monkeypatch.setenv("BID_AUTO_MIGRATE", "0")
    monkeypatch.setenv("BID_SCHEMA_CREATE_ALL", "0")
    monkeypatch.delenv("BID_RELEASE_MODE", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    from config import get_settings
    get_settings.cache_clear()

    engine = _fresh_sqlite(tmp_path)
    assert database.init_db(target_engine=engine) == "skipped"
    assert inspect(engine).get_table_names() == []
    engine.dispose()


# -------------------------------------------------------------- 质量整改闸门

def _client(*, feature: str, with_table: bool):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    if not with_table:
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE remediation_tasks")
    db = sessionmaker(bind=engine)()
    t = Tenant(code="guard-t1", name="闸门租户", status="active")
    db.add(t); db.commit(); db.refresh(t)

    uid = _bridge(db, t.id)
    app_main.app.dependency_overrides[get_db] = lambda: db
    app_main.app.dependency_overrides[require_legacy_tenant] = lambda: t.id
    app_main.app.dependency_overrides[require_password_current] = lambda: _User(uid)
    c = TestClient(app_main.app)
    return c, db, engine, t


class _User:
    def __init__(self, uid):
        self.id = uid
        self.username = "tester"
        self.role = "admin"


def _bridge(db, tenant_id: int) -> int:
    """建立最小可信身份：legacy user → tenant_user → membership(project.read)。"""
    import rbac as rbac_service
    from auth import hash_password
    from models import (LegacyUserMembership, Membership, Organization, Role,
                        TenantUser, User)

    rbac_service.ensure_system_rbac(db)   # 先落权限字典，否则 project.read 不存在
    user = User(username="tester", name="tester", role="member",
                password_hash=hash_password("pw"), created_at="2026-12-04 00:00")
    db.add(user); db.commit(); db.refresh(user)
    tu = TenantUser(tenant_id=tenant_id, username="tester", name="tester",
                    password_hash=hash_password("pw"), status="active")
    db.add(tu); db.commit(); db.refresh(tu)
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant_id,
                                tenant_user_id=tu.id, role_code="member"))
    org = Organization(tenant_id=tenant_id, code="guard-org", name="org")
    db.add(org); db.commit(); db.refresh(org)
    role = Role(tenant_id=tenant_id, code="guard-role", name="guard-role", is_system=False)
    db.add(role); db.commit(); db.refresh(role)
    rbac_service.assign_permission_to_role(db, role.id, "project.read")
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    db.commit()
    return user.id


@pytest.fixture()
def _env_clean():
    yield
    app_main.app.dependency_overrides.clear()


def _detail(resp):
    body = resp.json()
    return body.get("detail") if isinstance(body.get("detail"), dict) else body


def test_feature_off_returns_503_even_when_table_exists(monkeypatch, _env_clean):
    """功能关闭时，库里残留 remediation_tasks 也不得开放。"""
    monkeypatch.setenv("BID_FEATURE_QUALITY_REMEDIATION", "0")
    c, db, engine, t = _client(feature="0", with_table=True)
    for path, method in (("/api/quality/remediations", "get"),
                         ("/api/quality/alerts", "get")):
        r = getattr(c, method)(path, headers={"X-Tenant-ID": str(t.id)})
        assert r.status_code == 503, (path, r.status_code, r.text[:200])
        assert _detail(r)["code"] == DISABLED
    # 写端点同样被闸门拦住
    r = c.post("/api/quality/remediations", json={"task_id": 1, "alert_key": "k"},
               headers={"X-Tenant-ID": str(t.id)})
    assert r.status_code == 503 and _detail(r)["code"] == DISABLED
    db.close(); engine.dispose()


def test_feature_off_response_has_no_sql_or_traceback(monkeypatch, _env_clean):
    monkeypatch.setenv("BID_FEATURE_QUALITY_REMEDIATION", "0")
    c, db, engine, t = _client(feature="0", with_table=False)
    r = c.get("/api/quality/remediations", headers={"X-Tenant-ID": str(t.id)})
    text = r.text
    assert r.status_code == 503
    for leak in ("SELECT", "psycopg2", "Traceback", "remediation_tasks", "UndefinedTable"):
        assert leak not in text, f"响应泄漏了 {leak}: {text[:200]}"
    db.close(); engine.dispose()


def test_feature_on_with_table_works(monkeypatch, _env_clean):
    """显式开启且表存在时功能正常（证明闸门不是简单砍掉接口）。"""
    monkeypatch.setenv("BID_FEATURE_QUALITY_REMEDIATION", "1")
    c, db, engine, t = _client(feature="1", with_table=True)
    r = c.get("/api/quality/remediations", headers={"X-Tenant-ID": str(t.id)})
    assert r.status_code == 200, r.text
    assert "items" in r.json()
    db.close(); engine.dispose()


def test_feature_on_table_missing_returns_storage_503_without_sql(monkeypatch, _env_clean):
    """开关打开但表缺失：503 + 结构化码，且不得回显 SQL。"""
    monkeypatch.setenv("BID_FEATURE_QUALITY_REMEDIATION", "1")
    c, db, engine, t = _client(feature="1", with_table=False)
    r = c.get("/api/quality/remediations", headers={"X-Tenant-ID": str(t.id)})
    assert r.status_code == 503, r.text[:200]
    assert _detail(r)["code"] == STORAGE
    for leak in ("SELECT", "psycopg2", "Traceback", "UndefinedTable"):
        assert leak not in r.text, r.text[:200]
    db.close(); engine.dispose()


def test_non_quality_endpoints_unaffected(monkeypatch, _env_clean):
    """闸门只作用于质量整改路由，健康检查等不受影响。"""
    monkeypatch.setenv("BID_FEATURE_QUALITY_REMEDIATION", "0")
    c, db, engine, t = _client(feature="0", with_table=False)
    assert c.get("/api/ready").status_code == 200
    db.close(); engine.dispose()
