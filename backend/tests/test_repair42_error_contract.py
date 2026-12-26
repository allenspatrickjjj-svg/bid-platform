"""REPAIR-42 — 统一 API 错误契约测试。

断言：成功结构不变；4xx/5xx 均含 error_code + message（保留 detail）；
422 带 field_errors；500 不泄露内部信息。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import routers.traces as traces_router
import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (BizProject, LegacyUserMembership, Membership, Organization,
                    Role, TenantUser, User)


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    # 生产由迁移 144027 建唯一索引；SQLite create_all 不建索引，显式补齐，
    # 否则 409 用例测的是"没有数据库防线"的假场景。
    from sqlalchemy import text
    with tmp_engine.begin() as conn:
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_biz_projects_tenant_code "
                          "ON biz_projects (tenant_id, code)"))
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _hdr(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": "1"}


def _assert_contract(r, status, code):
    assert r.status_code == status, r.text
    body = r.json()
    assert body.get("error_code") == code, body
    assert body.get("message"), body
    assert "detail" in body, body  # 兼容字段保留


def test_401_unauthorized(env):
    c, _ = env
    _assert_contract(c.get("/api/tenants/1/traces"), 401, "UNAUTHORIZED")


def test_404_not_found(env):
    c, _ = env
    _assert_contract(c.get("/api/projects/999999/dashboard", headers=_hdr(c)),
                     404, "NOT_FOUND")


def test_422_validation_has_field_errors(env):
    c, _ = env
    r = c.get("/api/tenants/1/traces?limit=not-a-number", headers=_hdr(c))
    _assert_contract(r, 422, "VALIDATION_ERROR")
    assert r.json()["field_errors"], r.json()
    assert any("limit" in f["field"] for f in r.json()["field_errors"])


def test_409_conflict_keeps_business_semantics(env):
    c, db = env
    db.add(BizProject(tenant_id=1, name="P", code="R42-DUP", status="active"))
    db.commit()
    r = c.post("/api/tenants/1/projects", headers=_hdr(c),
               json={"name": "P2", "code": "R42-DUP"})
    _assert_contract(r, 409, "DUPLICATE_PROJECT_CODE")


def test_403_forbidden(env):
    c, db = env
    import tenant as tenant_service
    t2 = tenant_service.create_tenant(db, "r42t2", "租户2")
    u = User(username="r42user", name="u", password_hash=hash_password("pw"))
    db.add(u); db.commit(); db.refresh(u)
    db.query(LegacyUserMembership).filter_by(user_id=u.id).delete()
    db.commit()
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t2.id, role_code="member"))
    db.commit()
    lr = c.post("/api/auth/login", json={"username": "r42user", "password": "pw"})
    h = {"Authorization": f"Bearer {lr.json()['token']}", "X-Tenant-ID": str(t2.id)}
    r = c.post(f"/api/tenants/{t2.id}/projects", headers=h,
               json={"name": "X", "code": "R42-X"})
    assert r.status_code in (403, 404), r.text
    body = r.json()
    assert body.get("error_code") in ("FORBIDDEN", "NOT_FOUND")


def test_500_sanitized(env, monkeypatch):
    c, _ = env
    monkeypatch.setattr(traces_router, "list_traces",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("DSN postgresql://u:p@h/db select * from t")))
    r = c.get("/api/tenants/1/traces", headers=_hdr(c))
    _assert_contract(r, 500, "INTERNAL_ERROR")
    # REPAIR-47A-16：确定性未捕获异常必须显式 retryable:false。
    # 前端 api.js 缺字段时按 status>=500 默认可重试，省略字段 = 允许重试。
    body = r.json()
    assert body.get("retryable") is False, (
        f"500 未显式标 retryable:false，客户端会盲目重试非幂等写请求：{body}")
    low = r.text.lower()
    for marker in ("postgresql://", "select *", "traceback", "dsn"):
        assert marker not in low, marker


def test_success_shape_unchanged(env):
    c, _ = env
    r = c.get("/api/tenants/1/jobs", headers=_hdr(c))
    assert r.status_code == 200
    assert isinstance(r.json(), list)  # 成功响应结构未被错误契约包装
