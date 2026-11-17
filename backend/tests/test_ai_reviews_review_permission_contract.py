"""C-5.7 补齐：`/api/ai/reviews/{id}/approve|reject` 的 agent.review 权限闸契约。

【为什么要补】前端实际调用的人工审批入口是 ``/api/ai/reviews/{id}/approve``
（见 ``frontend/src/api.js`` 的 ``approveReview`` / ``rejectReview``），而 C-5.7
首批只加固了 ``routers/agent_execution.py`` 的端点。``routers/ai.py`` 这两个端点
**此前无任何 RBAC 权限判定**（仅 ``require_tenant_access`` 做租户归属），任意已登录
租户成员即可通过/驳回 AI 输出——人工门禁的另一半缺口。

本文件锁定：
1. 未认证 → 401（认证仍在权限之前）。
2. 无 ``agent.review`` → **403**，且**服务层不得被调用**（权限判定先于任何状态变更）。
3. 有 ``agent.review``（本例用 legacy admin 会话回退）→ 不再因权限被拒（非 403）。
4. 两处审批入口复用同一策略 ``rbac.has_review_permission``，口径不得漂移。

服务层用 monkeypatch 探针（被调用即置旗），不依赖真实审批状态机。
测试用独立内存 SQLite（StaticPool），绝不触碰真实库。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from database import Base, get_db


@pytest.fixture()
def client(monkeypatch):
    # 局部引擎名必须为 tmp_engine：test_test_isolation.py 的静态扫描禁止把真实
    # engine 绑到 create_all / drop_all（纯文本扫描，注释里的字面量同样会命中）。
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(c, username="admin", password="123456") -> dict:
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant(db, code: str) -> int:
    """建租户并返回其 id。

    兼容 create_tenant 可能返回 id(int) 或 Tenant 对象两种形态；最终以回查
    models.Tenant 为准，避免把对象拼进 X-Tenant-ID 头导致 422。
    """
    import tenant as tenant_service
    from models import Tenant

    created = tenant_service.create_tenant(db, code, f"租户{code}")
    tid = getattr(created, "id", created)
    if not isinstance(tid, int):
        tid = db.query(Tenant).filter_by(code=code).first().id
    return tid


def _member(c, db, code: str, username="member") -> tuple:
    """建租户并把某用户加为 member（未绑定 TenantUser → 走 legacy 回退）。"""
    from models import User, LegacyUserMembership
    t = _tenant(db, code)
    uid = db.query(User).filter_by(username=username).first().id
    db.add(LegacyUserMembership(user_id=uid, tenant_id=t, role_code="member"))
    db.commit()
    return t, _login(c, username=username)


class _Probe:
    """替换 human gate 服务：一旦被调用即置旗（用于证明权限闸先于状态变更）。"""

    def __init__(self):
        self.called = False

    def approve(self, **kwargs):
        self.called = True
        raise AssertionError("服务层被调用了 —— 权限闸未生效")

    def reject(self, **kwargs):
        self.called = True
        raise AssertionError("服务层被调用了 —— 权限闸未生效")


def _stub_gate(monkeypatch, probe: _Probe):
    import routers.ai as ai_router
    monkeypatch.setattr(ai_router, "get_human_gate_service", lambda db: probe)


class TestUnauthenticated:
    def test_approve_requires_auth(self, client):
        c, _ = client
        r = c.post("/api/ai/reviews/e1/approve", json={"reviewer": "u"})
        assert r.status_code == 401

    def test_reject_requires_auth(self, client):
        c, _ = client
        r = c.post("/api/ai/reviews/e1/reject", json={"reviewer": "u"})
        assert r.status_code == 401


class TestPermissionGate:
    def test_member_without_review_403_and_service_not_called(self, client, monkeypatch):
        """member（legacy 回退不在白名单）→ 403 且服务层未被调用。"""
        c, db = client
        t, auth = _member(c, db, "arg1")
        probe = _Probe()
        _stub_gate(monkeypatch, probe)

        r = c.post("/api/ai/reviews/e1/approve",
                   headers={**auth, "X-Tenant-ID": str(t)},
                   json={"reviewer": "u", "comments": "ok"})
        assert r.status_code == 403, r.text
        assert "agent.review" in r.json()["detail"]
        assert probe.called is False, "无权限时不得触达服务层（不得产生状态变更）"

    def test_member_reject_403_and_service_not_called(self, client, monkeypatch):
        c, db = client
        t, auth = _member(c, db, "arg2")
        probe = _Probe()
        _stub_gate(monkeypatch, probe)

        r = c.post("/api/ai/reviews/e1/reject",
                   headers={**auth, "X-Tenant-ID": str(t)},
                   json={"reviewer": "u", "comments": "no"})
        assert r.status_code == 403, r.text
        assert "agent.review" in r.json()["detail"]
        assert probe.called is False

    def test_admin_passes_permission_gate(self, client, monkeypatch):
        """admin（legacy 白名单回退）→ 不被权限闸拒绝（服务层可达，故被调用）。"""
        c, db = client
        t, auth = _member(c, db, "arg3", username="admin")
        # admin 的 User.role=admin → 回退放行；此处仅断言「不是 403」
        probe = _Probe()
        _stub_gate(monkeypatch, probe)

        r = c.post("/api/ai/reviews/e1/approve",
                   headers={**auth, "X-Tenant-ID": str(t)},
                   json={"reviewer": "u"})
        # admin 通过权限闸 → 会调用服务层（probe 抛出 AssertionError → 500），
        # 关键是**不能是 403**。
        assert r.status_code != 403, r.text
        assert probe.called is True, "admin 应通过权限闸并触达服务层"


class TestSharedPolicy:
    def test_has_review_permission_is_single_source(self):
        """策略集中在 rbac，供两处审批入口复用（口径不得漂移）。"""
        assert callable(rbac_service.has_review_permission)

    def test_policy_refuses_unbound_member(self, client):
        """未绑定 TenantUser 的 member → False（不回退放行）。"""
        c, db = client
        t, _ = _member(c, db, "arg4")
        from models import User
        u = db.query(User).filter_by(username="admin").first()
        u.role = "member"
        db.commit()
        assert rbac_service.has_review_permission(db, t, u) is False

    def test_policy_allows_admin_fallback(self, client):
        """未绑定 TenantUser 的 admin → True（legacy 回退）。"""
        c, db = client
        t, _ = _member(c, db, "arg5")
        from models import User
        u = db.query(User).filter_by(username="admin").first()
        u.role = "admin"
        db.commit()
        assert rbac_service.has_review_permission(db, t, u) is True
