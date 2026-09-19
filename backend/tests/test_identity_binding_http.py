"""身份桥绑定 HTTP 面测试（收口 V1.0-51/52：服务层早已有，缺的是 HTTP 暴露面）。

背景：``identity_binding.py`` 此前零生产调用方 → 真实部署 ``tenant_user_id`` 恒 NULL
→ ``resolve_principal`` 恒 None → ``/api/agents/*`` 恒 403，Agent 链路不可启用。
本测试既覆盖新端点，也**验证收口效果**：绑定后主体可解析、``/api/agents`` 可用；
撤销后立即 fail closed。

覆盖：
- 未登录 401；非管理员 403；操作者口令错误 403；自我签发 403；
- 成功签发 → ``resolve_principal`` 返回 TenantUser，且 ``/api/agents/{id}/tools`` 由 403 变 200；
- 重复签发 409；跨租户路径 404；请求体非对象 400；
- 撤销 → 主体立即失效（``/api/agents`` 回到 403），审计事件 append-only 保留两条。

隔离：独立内存 SQLite engine + StaticPool + monkeypatch，绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
from identity_bridge import resolve_principal
import main as app_main
from models import Tenant, User
import seed as seed_mod
import tenant as tenant_mod

AGENT_ID = "bid-assistant"
ADMIN_PASSWORD = "123456"


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _auth(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant_id(db) -> int:
    row = db.query(Tenant).first()
    assert row is not None, "测试前置：应存在默认租户"
    return row.id


def _mk_tenant_user(db, tenant_id: int, name: str):
    return tenant_mod.create_tenant_user(
        db, tenant_id, username=name, password="tu-pass-123", name=name)


def _user_id(db, username: str) -> int:
    u = db.query(User).filter(User.username == username).first()
    assert u is not None, f"测试前置：seed 应创建 {username}"
    return u.id


def _bind(c, tenant_id: int, user_id: int, tenant_user_id: int,
          actor_password=ADMIN_PASSWORD, reason="unit-test"):
    return c.post(
        f"/api/tenants/{tenant_id}/identity-bindings",
        headers=_auth(c),
        json={"user_id": user_id, "tenant_user_id": tenant_user_id,
              "actor_password": actor_password, "reason": reason},
    )


# --------------------------------------------------------------------------- #
# 授权与输入校验（fail closed）
# --------------------------------------------------------------------------- #

def test_bind_requires_auth(client):
    c, db = client
    tid = _tenant_id(db)
    tu = _mk_tenant_user(db, tid, "tu-auth")
    r = c.post(f"/api/tenants/{tid}/identity-bindings",
               json={"user_id": _user_id(db, "member"),
                     "tenant_user_id": tu.id,
                     "actor_password": ADMIN_PASSWORD})
    assert r.status_code == 401


def test_bind_rejects_non_admin_actor(client):
    c, db = client
    tid = _tenant_id(db)
    tu = _mk_tenant_user(db, tid, "tu-nonadmin")
    # 以 manager 身份签发（非 admin）
    r = c.post(
        f"/api/tenants/{tid}/identity-bindings",
        headers=_auth(c, "manager"),
        json={"user_id": _user_id(db, "member"),
              "tenant_user_id": tu.id,
              "actor_password": ADMIN_PASSWORD},
    )
    assert r.status_code == 403
    assert "仅管理员" in r.json()["detail"]


def test_bind_rejects_wrong_actor_password(client):
    c, db = client
    tid = _tenant_id(db)
    tu = _mk_tenant_user(db, tid, "tu-badpw")
    r = _bind(c, tid, _user_id(db, "member"), tu.id, actor_password="wrong-password")
    assert r.status_code == 403
    assert "口令校验失败" in r.json()["detail"]


def test_bind_rejects_self_issuance(client):
    c, db = client
    tid = _tenant_id(db)
    tu = _mk_tenant_user(db, tid, "tu-self")
    r = _bind(c, tid, _user_id(db, "admin"), tu.id)
    assert r.status_code == 403
    assert "禁止自我签发" in r.json()["detail"]


def test_bind_rejects_non_object_body(client):
    c, db = client
    tid = _tenant_id(db)
    r = c.post(f"/api/tenants/{tid}/identity-bindings",
               headers=_auth(c), json=["not-an-object"])
    assert r.status_code == 400


def test_bind_rejects_cross_tenant_path(client):
    c, db = client
    tid = _tenant_id(db)
    tu = _mk_tenant_user(db, tid, "tu-crosstenant")
    r = _bind(c, tid + 9999, _user_id(db, "member"), tu.id)
    assert r.status_code == 404


# --------------------------------------------------------------------------- #
# 收口效果：绑定 → 主体可解析 → /api/agents 可用
# --------------------------------------------------------------------------- #

def test_bind_enables_principal_and_agent_endpoints(client):
    c, db = client
    tid = _tenant_id(db)
    member_id = _user_id(db, "member")
    tu = _mk_tenant_user(db, tid, "tu-enable")

    # 绑定前：主体不可解析，/assistant 依赖的 Agent 端点 403（fail closed）
    assert resolve_principal(db, member_id, tid) is None
    before = c.get(f"/api/agents/{AGENT_ID}/tools", headers=_auth(c, "member"))
    assert before.status_code == 403

    # 管理员签发绑定（重新认证）
    r = _bind(c, tid, member_id, tu.id, reason="收口 Agent 链路")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["action"] == "bind"
    assert body["user_id"] == member_id
    assert body["tenant_user_id"] == tu.id

    # 绑定后：主体可解析，Agent 端点可用（/assistant 正向路径解锁）
    principal = resolve_principal(db, member_id, tid)
    assert principal is not None and principal.id == tu.id
    after = c.get(f"/api/agents/{AGENT_ID}/tools", headers=_auth(c, "member"))
    assert after.status_code == 200, after.text
    assert after.json()["tool_count"] >= 1


def test_bind_conflict_when_already_bound(client):
    c, db = client
    tid = _tenant_id(db)
    member_id = _user_id(db, "member")
    tu = _mk_tenant_user(db, tid, "tu-conflict")
    assert _bind(c, tid, member_id, tu.id).status_code == 200
    r = _bind(c, tid, member_id, tu.id)
    assert r.status_code == 409
    assert "已绑定" in r.json()["detail"]


def test_revoke_disables_principal_and_keeps_audit(client):
    c, db = client
    tid = _tenant_id(db)
    member_id = _user_id(db, "member")
    tu = _mk_tenant_user(db, tid, "tu-revoke")
    assert _bind(c, tid, member_id, tu.id).status_code == 200
    assert resolve_principal(db, member_id, tid) is not None

    r = c.post(
        f"/api/tenants/{tid}/identity-bindings/revoke",
        headers=_auth(c),
        json={"user_id": member_id, "actor_password": ADMIN_PASSWORD,
              "reason": "收口测试撤销"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["action"] == "revoke"

    # 撤销后立即 fail closed
    assert resolve_principal(db, member_id, tid) is None
    after = c.get(f"/api/agents/{AGENT_ID}/tools", headers=_auth(c, "member"))
    assert after.status_code == 403

    # 审计 append-only：bind + revoke 两条事件均保留
    ev = c.get(f"/api/tenants/{tid}/identity-bindings/events", headers=_auth(c))
    assert ev.status_code == 200, ev.text
    actions = [e["action"] for e in ev.json()["events"]]
    assert actions == ["bind", "revoke"]


def test_events_endpoint_rejects_cross_tenant(client):
    c, db = client
    tid = _tenant_id(db)
    r = c.get(f"/api/tenants/{tid + 9999}/identity-bindings/events", headers=_auth(c))
    assert r.status_code == 404


def test_list_bindings_reports_current_state(client):
    c, db = client
    tid = _tenant_id(db)
    member_id = _user_id(db, "member")
    tu = _mk_tenant_user(db, tid, "tu-list")

    # 绑定前：member 在状态列表中 tenant_user_id 为 None
    r0 = c.get(f"/api/tenants/{tid}/identity-bindings", headers=_auth(c))
    assert r0.status_code == 200, r0.text
    b0 = next(b for b in r0.json()["bindings"] if b["user_id"] == member_id)
    assert b0["tenant_user_id"] is None
    assert b0["tenant_user_username"] is None

    # 管理员签发绑定
    assert _bind(c, tid, member_id, tu.id).status_code == 200

    # 绑定后：状态列表实时反映绑定（含 TenantUser 用户名）
    r1 = c.get(f"/api/tenants/{tid}/identity-bindings", headers=_auth(c))
    assert r1.status_code == 200, r1.text
    b1 = next(b for b in r1.json()["bindings"] if b["user_id"] == member_id)
    assert b1["tenant_user_id"] == tu.id
    assert b1["tenant_user_username"] == tu.username
    assert b1["bound_at"] is not None
    assert b1["bound_by"] == _user_id(db, "admin")


def test_list_bindings_rejects_cross_tenant(client):
    c, db = client
    tid = _tenant_id(db)
    r = c.get(f"/api/tenants/{tid + 9999}/identity-bindings", headers=_auth(c))
    assert r.status_code == 404


def test_list_tenant_users_endpoint(client):
    c, db = client
    tid = _tenant_id(db)
    tu = _mk_tenant_user(db, tid, "tu-listing")

    # 需要认证
    anon = c.get(f"/api/tenants/{tid}/users")
    assert anon.status_code == 401

    r = c.get(f"/api/tenants/{tid}/users", headers=_auth(c))
    assert r.status_code == 200, r.text
    ids = [u["id"] for u in r.json()]
    assert tu.id in ids
    entry = next(u for u in r.json() if u["id"] == tu.id)
    assert entry["username"] == "tu-listing"
    assert entry["tenant_id"] == tid
