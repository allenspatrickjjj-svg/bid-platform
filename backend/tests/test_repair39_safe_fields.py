"""REPAIR-39 — SAFE_EXTRA_FIELDS 与可观测性响应安全测试。

覆盖：白名单输出、未知字段过滤、凭据脱敏、500 不回显内部异常、
跨租户/跨项目隔离、NULL/空字段、历史日志兼容。
"""
from __future__ import annotations

import io
import json
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import routers.traces as traces_router
import rbac as rbac_service
import seed as seed_mod
import structured_logging as slog
from auth import hash_password
from database import Base, get_db
from models import (AITrace, BizProject, LegacyUserMembership, Membership,
                    Organization, Role, TenantUser, User)


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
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


def _hdr(c, t=1):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": str(t)}


def _record(**extra):
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    for k, v in extra.items():
        setattr(rec, k, v)
    return rec


def format_record(rec):
    return json.loads(slog.JSONLogFormatter().format(rec))


def test_whitelisted_fields_are_emitted():
    out = format_record(_record(event="x", provider_id="p1", model_id="m1",
                                count=3, role_id=7, tenant_id=1))
    for k in ("event", "provider_id", "model_id", "count", "role_id", "tenant_id"):
        assert out[k] in (3, 7, 1) if k in ("count", "role_id", "tenant_id") else out[k]


def test_unknown_sensitive_extra_is_not_serialized():
    out = format_record(_record(api_key="sk-abcdefgh1234", password="hunter2",
                                sql="select * from users", token="secret"))
    for k in ("api_key", "password", "sql", "token"):
        assert k not in out
    assert "sk-abcdefgh1234" not in json.dumps(out)
    assert "hunter2" not in json.dumps(out)


def test_message_redactions():
    out = format_record(_record(message=None))
    rec = logging.LogRecord("t", logging.INFO, __file__, 1,
                            "Authorization: Bearer abc.def-ghi", (), None)
    out = format_record(rec)
    assert "abc.def-ghi" not in json.dumps(out)
    assert "[REDACTED]" in out["message"]


def test_null_and_empty_fields_skipped():
    out = format_record(_record(event="x", provider_id="", model_id=None, count=0))
    assert out["event"] == "x"
    assert "model_id" not in out and "provider_id" not in out
    assert out["count"] == 0  # 0 是合法业务值，不能被当成空丢掉


def test_legacy_record_without_new_fields():
    out = format_record(_record())
    assert "event" not in out
    assert out["message"] == "hello world"


def test_internal_error_is_sanitized(env, monkeypatch):
    c, db = env
    secret = "psycopg2 DSN postgresql://bid:pwd@10.0.0.1/bid select * from secrets"

    def boom(*args, **kwargs):
        raise RuntimeError(secret)
    monkeypatch.setattr(traces_router, "list_traces", boom)

    r = c.get("/api/tenants/1/traces", headers=_hdr(c))
    assert r.status_code == 500, r.text
    body = r.text.lower()
    for marker in ("psycopg2", "postgresql://", "select *", "pwd", "10.0.0.1", "traceback"):
        assert marker not in body, marker
    assert r.json()["detail"] == "服务暂时不可用"


def _seed_trace(db, tenant_id, project_id, trace_id):
    db.add(AITrace(tenant_id=tenant_id, project_id=project_id, trace_id=trace_id,
                   agent="a", provider="p", model="m", execution_mode="simulated",
                   token_usage=1, cost=0.1, latency_ms=5))
    db.commit()


def _seed_tenant2(db):
    import tenant as tenant_service
    t2 = tenant_service.create_tenant(db, "r39t2", "租户2")
    admin = db.query(User).filter(User.username == "admin").first()
    tu = TenantUser(tenant_id=t2.id, username="u2", name="u",
                    password_hash=hash_password("pw"), status="active")
    db.add(tu); db.commit(); db.refresh(tu)
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t2.id,
                                role_code="member", tenant_user_id=tu.id))
    db.commit()
    return t2


def test_trace_isolation_by_tenant_and_project(env):
    c, db = env
    p1 = BizProject(tenant_id=1, name="P1", code="R39P1", status="active")
    p2 = BizProject(tenant_id=1, name="P2", code="R39P2", status="active")
    db.add_all([p1, p2]); db.commit()
    _seed_trace(db, 1, p1.id, "tr-a")
    _seed_trace(db, 1, p2.id, "tr-b")
    t2 = _seed_tenant2(db)
    _seed_trace(db, t2.id, p1.id, "tr-c")

    r = c.get("/api/tenants/1/traces", headers=_hdr(c))
    rows = r.json()
    assert {x["trace_id"] for x in rows} == {"tr-a", "tr-b"}
    for row in rows:
        for k in row:
            assert k.lower() not in ("api_key", "apikey", "token", "password",
                                     "secret", "authorization", "credential")
    r = c.get(f"/api/tenants/1/traces?project_id={p1.id}", headers=_hdr(c))
    assert [x["trace_id"] for x in r.json()] == ["tr-a"]
    r = c.get("/api/tenants/2/traces", headers=_hdr(c, t2.id))
    assert [x["trace_id"] for x in r.json()] == ["tr-c"]
    # admin 同时是租户 1/2 的成员，用它测不出越权；另建一个只属于租户 2 的用户。
    outsider = User(username="r39outsider", name="outsider",
                    password_hash=hash_password("pw123"))
    db.add(outsider); db.commit(); db.refresh(outsider)
    # User 创建会触发 legacy 默认租户成员关系；测试里显式移除，制造"只属于租户2"。
    db.query(LegacyUserMembership).filter_by(user_id=outsider.id).delete()
    db.commit()
    db.add(LegacyUserMembership(user_id=outsider.id, tenant_id=t2.id,
                                role_code="member", tenant_user_id=None))
    db.commit()
    lr = c.post("/api/auth/login",
                json={"username": "r39outsider", "password": "pw123"})
    h2 = {"Authorization": f"Bearer {lr.json()['token']}", "X-Tenant-ID": str(t2.id)}
    r = c.get("/api/tenants/1/traces", headers=h2)
    assert r.status_code in (403, 404), r.text
