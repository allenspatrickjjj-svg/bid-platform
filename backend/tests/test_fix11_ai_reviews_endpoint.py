"""BP-SEC-FIX-11 — GET /api/ai/reviews 回归（真实路由 + 真实 DB，不 mock 授权）。

红线段：路由使用 require_tenant_access（会话派生租户），客户端无法传 tenant_id。
本文件验证：500 消除、空列表、同租户可见、跨租户不可见、state 过滤、分页、未认证拒绝。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import seed as seed_mod
import tenant as tenant_service
from database import Base, get_db
from models import LegacyUserMembership, User


@pytest.fixture()
def env(monkeypatch):
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    TmpSession = sessionmaker(bind=eng, expire_on_commit=False)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    # require_tenant_access(=require_legacy_tenant) 需要唯一 LegacyUserMembership；
    # ensure_default_users 不建成员关系，这里补一个（真实单租户用户场景）。
    from models import User as _U
    _admin = db.query(_U).filter(_U.username == "admin").first()
    if _admin is not None and db.query(LegacyUserMembership).filter(
            LegacyUserMembership.user_id == _admin.id).first() is None:
        _t = tenant_service.create_tenant(db, "fx", "FX")
        _tu = tenant_service.create_tenant_user(db, _t.id, "fx-u", "pw", name="fx-u")
        db.add(LegacyUserMembership(user_id=_admin.id, tenant_id=_t.id,
                                    role_code="member", tenant_user_id=_tu.id))
        db.commit()
    # 每请求一个独立 session：复用同一 session 会让登录写入的 last_login 滞留为
    # pending change，触发 bind_tenant 的 "Cannot switch tenant with pending changes"（fail-closed）。
    def _override():
        s = TmpSession()
        try:
            yield s
        finally:
            s.close()
    app_main.app.dependency_overrides[get_db] = _override
    c = TestClient(app_main.app)
    try:
        yield c, db
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)
        db.close(); eng.dispose()


def _login(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _admin_tenant(db):
    u = db.query(User).filter(User.username == "admin").first()
    m = db.query(LegacyUserMembership).filter(LegacyUserMembership.user_id == u.id).first()
    return (m.tenant_id if m else 1), u.id


def _seed(db, tenant_id, request_id, state="WAITING_HUMAN", created="2026-11-19T10:00:00"):
    from models import AIExecutionReviewRecord as R
    db.add(R(tenant_id=tenant_id, execution_id=abs(hash(request_id)) % 100000,
             request_id=request_id, output_type="solution", content_hash="h",
             state=state, version=1, created_at=created, updated_at=created))
    db.commit()


def test_empty_returns_200_not_500(env):
    c, db = env
    r = c.get("/api/ai/reviews", headers=_login(c))
    assert r.status_code == 200, r.text[:300]
    assert r.json()["total"] == 0 and r.json()["reviews"] == []


def test_same_tenant_lists_own_rows(env):
    c, db = env
    tid, _ = _admin_tenant(db)
    _seed(db, tid, "req-a1"); _seed(db, tid, "req-a2")
    r = c.get("/api/ai/reviews", headers=_login(c))
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert body["total"] == 2
    assert {x["request_id"] for x in body["reviews"]} == {"req-a1", "req-a2"}
    assert all(x["tenant_id"] == tid for x in body["reviews"])


def test_cross_tenant_rows_never_leak(env):
    c, db = env
    tid, _ = _admin_tenant(db)
    other = tenant_service.create_tenant(db, "zz-other", "ZZ")
    db.commit()
    _seed(db, tid, "req-mine"); _seed(db, other.id, "req-theirs")
    r = c.get("/api/ai/reviews", headers=_login(c))
    assert r.status_code == 200
    assert "req-theirs" not in r.text
    assert all(x["tenant_id"] == tid for x in r.json()["reviews"])


def test_state_filter(env):
    c, db = env
    tid, _ = _admin_tenant(db)
    _seed(db, tid, "req-1", state="WAITING_HUMAN"); _seed(db, tid, "req-2", state="APPROVED")
    r = c.get("/api/ai/reviews", params={"state": "APPROVED"}, headers=_login(c))
    assert r.status_code == 200 and r.json()["total"] == 1
    assert r.json()["reviews"][0]["request_id"] == "req-2"


def test_pagination(env):
    c, db = env
    tid, _ = _admin_tenant(db)
    for i in range(3):
        _seed(db, tid, f"req-p{i}")
    r = c.get("/api/ai/reviews", params={"skip": 1, "limit": 1}, headers=_login(c))
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3 and len(body["reviews"]) == 1


def test_unauthenticated_rejected(env):
    c, _ = env
    r = c.get("/api/ai/reviews")
    assert r.status_code in (401, 403), r.status_code
