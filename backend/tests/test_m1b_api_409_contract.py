"""M1B：API 409 冲突契约（走真实 Router，不直接调 Service）。

只覆盖本模块契约，故对认证/租户依赖做最小替换；409 映射逻辑在路由内部，
未被打桩，属于被测对象。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import seed as seed_mod
from auth import require_password_current
from database import Base, get_db
from legacy_tenant_http import require_legacy_tenant
from models import BizProject, ImportField, ImportSession, ImportSource, Tenant


@pytest.fixture()
def client(monkeypatch):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    t = Tenant(code="api-t1", name="T", status="active")
    db.add(t); db.commit(); db.refresh(t)

    class _U:
        id = 1
        username = "tester"
        role = "admin"

    # 隔离：TestClient 触发的 lifespan 会调用 seed.ensure_default_users()；
    # 会话级临时库在 full 回归中可能被其它测试遗留的 seed.SessionLocal 覆盖，
    # 这里显式把启动种子绑定到本夹具的独立内存库（monkeypatch 自动还原）。
    monkeypatch.setattr(seed_mod, "SessionLocal", sessionmaker(bind=engine))
    app_main.app.dependency_overrides[get_db] = lambda: db
    app_main.app.dependency_overrides[require_legacy_tenant] = lambda: t.id
    app_main.app.dependency_overrides[require_password_current] = lambda: _U()
    with TestClient(app_main.app) as c:
        yield c, db, t
    app_main.app.dependency_overrides.clear()
    db.close(); engine.dispose()


def _seed(db, tenant_id, code, name, sha):
    s = ImportSession(tenant_id=tenant_id, status="parsed", created_by="tester")
    db.add(s); db.commit(); db.refresh(s)
    src = ImportSource(tenant_id=tenant_id, session_id=s.id, filename="招标.docx",
                       kind="docx", sha256=sha)
    db.add(src); db.commit(); db.refresh(src)
    for f, v in (("project_name", name), ("project_code", code),
                 ("tenderer", "采购单位"), ("combined_text", "正文")):
        db.add(ImportField(tenant_id=tenant_id, session_id=s.id, field=f, value=v,
                           source_id=src.id, status="auto", confidence=0.9))
    db.commit()
    return s.id


def test_409_contract_fields_and_side_effects(client, monkeypatch):
    import routers.import_intel as mod
    monkeypatch.setattr(mod, "_authz", lambda *a, **k: None)   # 仅打桩授权，409 映射仍走真实路由
    c, db, t = client
    first = _seed(db, t.id, "API-001", "首次项目", "a" * 64)
    r1 = c.post(f"/api/import/sessions/{first}/commit", json={})
    assert r1.status_code == 200, r1.text
    created = r1.json()["project_id"]

    second = _seed(db, t.id, "API-001", "重复项目", "b" * 64)
    r2 = c.post(f"/api/import/sessions/{second}/commit", json={})

    assert r2.status_code == 409, r2.text          # 不是 500
    body = r2.json()
    d = body.get("detail") if isinstance(body.get("detail"), dict) else body
    assert d["code"] == "DUPLICATE_PROJECT_CODE"
    assert d["message"]
    assert d["project_code"] == "API-001"
    assert d["existing_project_id"] == created      # 真实 ID，非占位 0
    assert d["existing_project_name"] == "首次项目"
    assert d["session_id"] == second

    assert db.query(BizProject).filter_by(tenant_id=t.id, code="API-001").count() == 1
    assert db.get(ImportSession, second) is not None
    src = db.query(ImportSource).filter_by(session_id=second).first()
    assert src is not None and src.sha256 == "b" * 64
