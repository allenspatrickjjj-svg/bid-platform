"""V1.0-36 — 会话过期与刷新（roadmap 4.5）测试。

覆盖：
- 登录签发 expires_at；TTL 内可用、过期即 401 且会话被物理删除；
- 历史会话（expires_at 为空）按 created_at + TTL 兜底判过期；
- 滑动续期：剩余寿命不足半个 TTL 时顺延，充足时不改（节流，避免每次请求写库）；
- SESSION_TTL_HOURS=0 表示不限制（长时演示 / 自动化脚本）；
- POST /api/auth/refresh 显式续期；已过期会话 401；
- 过期（401）优先于首登强制改密（403）；
- purge_expired_sessions 只清理已过期会话；
- 极小 TTL 下的真实时间过期（非仅改数据）。

全部用例使用独立内存 SQLite + StaticPool，并 override get_db，绝不触碰真实库
（V1.0-05 测试隔离红线）。
"""
from __future__ import annotations

import datetime
import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from auth import purge_expired_sessions
from database import Base, get_db
import main as app_main
import seed as seed_mod
from models import SessionToken, User


TTL_1H = "1"


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    monkeypatch.delenv("APP_ENV", raising=False)
    seed_mod.ensure_default_users()
    db = TmpSession()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(c, username="admin", password="123456"):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _row(db, token):
    return db.query(SessionToken).filter(SessionToken.token == token).first()


def _iso(dt: datetime.datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _set_expiry(db, token, moment: datetime.datetime):
    st = _row(db, token)
    st.expires_at = _iso(moment)
    db.commit()


# ---------------------------------------------------------------- 签发与过期

def test_login_returns_expiry(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", TTL_1H)
    from config import reload_settings
    reload_settings()
    c, db = client
    j = _login(c)
    assert j["expires_at"], "登录响应应回传 expires_at"
    delta = datetime.datetime.fromisoformat(j["expires_at"]) - datetime.datetime.now()
    assert datetime.timedelta(minutes=55) < delta <= datetime.timedelta(hours=1, minutes=1)


def test_valid_session_ok_then_expired_401_and_purged(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", TTL_1H)
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    assert c.get("/api/home", headers=_h(tok)).status_code == 200

    _set_expiry(db, tok, datetime.datetime.now() - datetime.timedelta(minutes=1))
    r = c.get("/api/home", headers=_h(tok))
    assert r.status_code == 401
    assert "过期" in r.json()["detail"]
    assert _row(db, tok) is None, "过期会话应被立即删除"


def test_legacy_session_created_at_fallback(client, monkeypatch):
    """历史会话（expires_at 为空）按 created_at + TTL 兜底，而不是永久有效。"""
    monkeypatch.setenv("SESSION_TTL_HOURS", TTL_1H)
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    st = _row(db, tok)
    st.expires_at = None
    st.created_at = (datetime.datetime.now() - datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M")
    db.commit()
    r = c.get("/api/home", headers=_h(tok))
    assert r.status_code == 401
    assert "过期" in r.json()["detail"]


def test_real_time_expiry_with_tiny_ttl(client, monkeypatch):
    """极小 TTL（≈2.2s）下真实等待过期，验证时间维度而非仅改数据。"""
    monkeypatch.setenv("SESSION_TTL_HOURS", "0.0006")
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    assert c.get("/api/home", headers=_h(tok)).status_code == 200
    time.sleep(2.5)
    assert c.get("/api/home", headers=_h(tok)).status_code == 401


# ---------------------------------------------------------------- 滑动续期

def test_sliding_renewal_when_half_life_left(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", "2")
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    _set_expiry(db, tok, datetime.datetime.now() + datetime.timedelta(minutes=10))  # < TTL/2 = 1h
    assert c.get("/api/home", headers=_h(tok)).status_code == 200
    new_exp = datetime.datetime.fromisoformat(_row(db, tok).expires_at)
    assert new_exp - datetime.datetime.now() > datetime.timedelta(hours=1, minutes=50)


def test_no_rewrite_when_enough_life_left(client, monkeypatch):
    """剩余寿命超过半个 TTL 时不动 expires_at（写库节流）。"""
    monkeypatch.setenv("SESSION_TTL_HOURS", "2")
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    moment = datetime.datetime.now() + datetime.timedelta(minutes=90)          # > TTL/2 = 1h
    _set_expiry(db, tok, moment)
    assert c.get("/api/home", headers=_h(tok)).status_code == 200
    assert _row(db, tok).expires_at == _iso(moment)
    assert _row(db, tok).last_seen_at, "last_seen_at 应被刷新"


# ---------------------------------------------------------------- TTL=0 不限制

def test_ttl_zero_never_expires(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", "0")
    from config import reload_settings
    reload_settings()
    c, db = client
    j = _login(c)
    assert j["expires_at"] is None
    st = _row(db, j["token"])
    st.created_at = (datetime.datetime.now() - datetime.timedelta(days=100)).strftime("%Y-%m-%d %H:%M")
    db.commit()
    assert c.get("/api/home", headers=_h(j["token"])).status_code == 200


# ---------------------------------------------------------------- refresh 端点

def test_refresh_extends_session(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", TTL_1H)
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    _set_expiry(db, tok, datetime.datetime.now() + datetime.timedelta(minutes=2))
    r = c.post("/api/auth/refresh", headers=_h(tok))
    assert r.status_code == 200 and r.json()["ok"] is True
    new_exp = datetime.datetime.fromisoformat(r.json()["expires_at"])
    assert new_exp - datetime.datetime.now() > datetime.timedelta(minutes=50)


def test_refresh_requires_valid_session(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", TTL_1H)
    from config import reload_settings
    reload_settings()
    c, db = client
    assert c.post("/api/auth/refresh").status_code == 401          # 无凭证
    tok = _login(c)["token"]
    _set_expiry(db, tok, datetime.datetime.now() - datetime.timedelta(minutes=1))
    assert c.post("/api/auth/refresh", headers=_h(tok)).status_code == 401   # 已过期


# ---------------------------------------------------------------- 与首登强制改密的优先级

def test_expiry_401_precedes_must_change_403(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", TTL_1H)
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    u = db.query(User).filter(User.username == "admin").first()
    u.must_change_password = True
    db.commit()
    assert c.get("/api/home", headers=_h(tok)).status_code == 403     # 仅强制改密 → 403

    _set_expiry(db, tok, datetime.datetime.now() - datetime.timedelta(minutes=1))
    assert c.get("/api/home", headers=_h(tok)).status_code == 401     # 又过期 → 401 优先


# ---------------------------------------------------------------- 清理

def test_purge_expired_sessions(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", TTL_1H)
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    now = datetime.datetime.now()
    db.add(SessionToken(token="old1", user_id=1, expires_at=_iso(now - datetime.timedelta(hours=2))))
    db.add(SessionToken(token="old2", user_id=1, expires_at=_iso(now - datetime.timedelta(minutes=1))))
    db.add(SessionToken(token="fresh1", user_id=1, expires_at=_iso(now + datetime.timedelta(minutes=30))))
    db.commit()
    assert purge_expired_sessions(db) == 2
    assert _row(db, "old1") is None and _row(db, "old2") is None
    assert _row(db, "fresh1") is not None and _row(db, tok) is not None


# ---------------------------------------------------------------- 既有语义回归

def test_logout_still_invalidates(client, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", TTL_1H)
    from config import reload_settings
    reload_settings()
    c, db = client
    tok = _login(c)["token"]
    assert c.post("/api/auth/logout", headers=_h(tok)).status_code == 200
    assert c.get("/api/home", headers=_h(tok)).status_code == 401
