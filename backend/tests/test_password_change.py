"""V1.0-35 — 首登强制改密测试。

覆盖：
- 登录态 /me 始终可达；处于 must_change_password=True 时业务 API 一律 403；
- POST /api/auth/change-password：原密码校验、≥8 位、新旧不同、成功清标记并轮换 token；
- admin 新建用户（POST /users）、重置他人密码（PATCH /users/{id}）后置强制标记；
- seed 分支：dev 演示三账号不强制；prod admin 强制。

全部用例使用独立内存 SQLite + StaticPool，并 override get_db，绝不触碰真实库
（V1.0-05 测试隔离红线）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import main as app_main
import seed as seed_mod
from models import User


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


def _login(c, username, password):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _set_flag(db, username, value):
    u = db.query(User).filter(User.username == username).first()
    u.must_change_password = value
    db.commit()


# ----------------------------------------------------------------- 正常态不受影响

def test_demo_user_not_forced_can_access_business(client):
    c, _ = client
    r = _login(c, "admin", "123456")
    assert r["user"]["must_change_password"] is False
    # 业务 API 正常可达（非 403）
    resp = c.get("/api/home", headers=_h(r["token"]))
    assert resp.status_code == 200, resp.text
    # /me 带出标记
    assert c.get("/api/auth/me", headers=_h(r["token"])).json()["must_change_password"] is False


# ----------------------------------------------------------------- 强制态门禁

def test_forced_user_blocked_from_business_but_me_and_change_reachable(client):
    c, db = client
    _set_flag(db, "member", True)
    tok = _login(c, "member", "123456")["token"]

    # /me 始终可达（前端据此分流到强制改密界面）
    assert c.get("/api/auth/me", headers=_h(tok)).status_code == 200
    # 业务 API 一律 403（不是 401，避免前端死循环）
    resp = c.get("/api/home", headers=_h(tok))
    assert resp.status_code == 403, resp.text


def test_forced_user_can_still_logout(client):
    c, db = client
    _set_flag(db, "member", True)
    tok = _login(c, "member", "123456")["token"]
    assert c.post("/api/auth/logout", headers=_h(tok)).status_code == 200


# ----------------------------------------------------------------- 自助改密校验

def test_change_password_wrong_old_rejected(client):
    c, db = client
    _set_flag(db, "member", True)
    tok = _login(c, "member", "123456")["token"]
    r = c.post("/api/auth/change-password", headers=_h(tok),
               json={"current_password": "wrong-old", "new_password": "NewPass123"})
    assert r.status_code == 400


def test_change_password_too_short_rejected(client):
    c, db = client
    _set_flag(db, "member", True)
    tok = _login(c, "member", "123456")["token"]
    r = c.post("/api/auth/change-password", headers=_h(tok),
               json={"current_password": "123456", "new_password": "Ab1"})
    assert r.status_code == 400


def test_change_password_same_as_old_rejected(client):
    c, db = client
    _set_flag(db, "member", True)
    tok = _login(c, "member", "123456")["token"]
    r = c.post("/api/auth/change-password", headers=_h(tok),
               json={"current_password": "123456", "new_password": "123456"})
    assert r.status_code == 400


def test_change_password_success_clears_flag_and_rotates_token(client):
    c, db = client
    _set_flag(db, "member", True)
    old = _login(c, "member", "123456")["token"]
    # 改密前业务被挡
    assert c.get("/api/home", headers=_h(old)).status_code == 403

    r = c.post("/api/auth/change-password", headers=_h(old),
               json={"current_password": "123456", "new_password": "BrandNew99"})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["must_change_password"] is False
    new = r.json()["token"]
    assert new != old

    # 旧 token 已失效（被踢出全部会话）
    assert c.get("/api/auth/me", headers=_h(old)).status_code == 401
    # 新 token 可访问业务
    assert c.get("/api/home", headers=_h(new)).status_code == 200
    # 能用新密码登录
    assert _login(c, "member", "BrandNew99")["user"]["must_change_password"] is False


# ----------------------------------------------------------------- 新建 / 重置联动

def test_admin_created_user_is_forced(client):
    c, _ = client
    admin = _login(c, "admin", "123456")["token"]
    r = c.post("/api/auth/users", headers=_h(admin),
               json={"username": "newhire", "password": "TempPass1", "role": "member"})
    assert r.status_code == 200, r.text
    assert r.json()["must_change_password"] is True

    # 新用户被业务门禁挡住，改密后放行
    tok = _login(c, "newhire", "TempPass1")["token"]
    assert c.get("/api/home", headers=_h(tok)).status_code == 403


def test_admin_reset_password_sets_force_flag(client):
    c, db = client
    admin = _login(c, "admin", "123456")["token"]
    # member 原本不强制
    assert _login(c, "member", "123456")["user"]["must_change_password"] is False
    # admin 重置 member 密码
    member_id = db.query(User).filter(User.username == "member").first().id
    r = c.patch(f"/api/auth/users/{member_id}", headers=_h(admin),
                json={"password": "ResetByAdmin1"})
    assert r.status_code == 200, r.text
    assert r.json()["must_change_password"] is True
    # 被重置后必须用新口令登录、且处于强制态
    tok = _login(c, "member", "ResetByAdmin1")["token"]
    assert c.get("/api/home", headers=_h(tok)).status_code == 403


# ----------------------------------------------------------------- seed 分支

def test_prod_seed_admin_is_forced_and_no_demo_accounts(client, monkeypatch):
    c, db = client
    # 清空 dev seed，切到 prod 分支重建
    from models import LegacyUserMembership
    db.query(LegacyUserMembership).delete()
    db.query(User).delete()
    db.commit()
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("SECRET_KEY", "test-only-production-secret")
    monkeypatch.setenv("BID_SYSTEM_BOOTSTRAP_TOKEN",
                       "test-bootstrap-token-32-chars-minimum-length-required-ok")
    monkeypatch.setenv("ADMIN_PASSWORD", "InitProdPass1")
    from config import reload_settings
    reload_settings()
    seed_mod.ensure_default_users()

    users = {u.username: u for u in db.query(User).all()}
    assert set(users) == {"admin"}           # 不建 manager/member
    assert users["admin"].must_change_password is True
    # 能用注入口令登录，且业务被挡直到改密
    tok = _login(c, "admin", "InitProdPass1")["token"]
    assert c.get("/api/home", headers=_h(tok)).status_code == 403
