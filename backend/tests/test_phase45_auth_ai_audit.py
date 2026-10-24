"""Phase 45 — 账号/会话与 AI 配置的审计覆盖（含**脱敏**硬断言）。

设计要点：
- 账号/会话事件写 `GovernanceEvent`（tenant_id 为空，append-only security event）：
  登录/续期/登出/改密/建号/改号/删号都发生在租户上下文之前，AuditLog 的
  非空 tenant_id 不适用。
- AI 引擎配置写入同样写 `GovernanceEvent`，且 **detail 只允许出现字段名**；
  密钥值一经写入即视为缺陷 → 测试直接断言「明文不得出现在任何事件里」。
- AI 审核决策（approve/reject）有租户上下文 → 写 `AuditLog`。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import llm
import main as app_main
import rbac as rbac_service
import seed as seed_mod
from database import Base, get_db
from models import AuditLog, GovernanceEvent


@pytest.fixture()
def client(monkeypatch):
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


def _db_of(client_db):
    return client_db


def _login(c, username="admin", password="123456") -> dict:
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _events(db, action: str):
    return db.query(GovernanceEvent).filter_by(action=action).all()


class TestAccountSecurityEvents:

    def test_login_writes_event_without_secret(self, client):
        c, db = client
        _login(c, "admin", "123456")
        rows = _events(db, "auth.login")
        assert len(rows) == 1
        reason = rows[0].reason or ""
        assert "ip=" in reason
        assert "123456" not in reason, "登录事件不得包含口令"

    def test_logout_and_refresh_write_events(self, client):
        c, db = client
        auth = _login(c)
        assert c.post("/api/auth/refresh", headers=auth).status_code == 200
        assert c.post("/api/auth/logout", headers=auth).status_code == 200
        assert len(_events(db, "auth.refresh")) == 1
        assert len(_events(db, "auth.logout")) == 1

    def test_change_password_event_is_masked(self, client):
        c, db = client
        auth = _login(c)
        new_pwd = "NewPwd-9f3a2b1c"
        r = c.post("/api/auth/change-password", headers=auth,
                   json={"current_password": "123456", "new_password": new_pwd})
        assert r.status_code == 200, r.text
        rows = _events(db, "auth.password_changed")
        assert len(rows) == 1
        assert rows[0].reason == "sessions_revoked=all"
        assert new_pwd not in (rows[0].reason or "")

    def test_user_crud_events_never_leak_password(self, client):
        c, db = client
        auth = _login(c)
        created = c.post("/api/auth/users", headers=auth,
                         json={"username": "p45user", "password": "Init-9f3a2b1c",
                               "name": "P45", "role": "member"})
        assert created.status_code == 200, created.text
        uid = created.json()["id"]

        patched = c.patch(f"/api/auth/users/{uid}", headers=auth,
                          json={"password": "Reset-9f3a2b1c", "title": "工程师"})
        assert patched.status_code == 200, patched.text

        deleted = c.delete(f"/api/auth/users/{uid}", headers=auth)
        assert deleted.status_code == 200, deleted.text

        assert len(_events(db, "auth.user_created")) == 1
        upd = _events(db, "auth.user_updated")
        assert len(upd) == 1
        assert "password:reset" in (upd[0].reason or "")
        assert "title" in (upd[0].reason or "")
        assert len(_events(db, "auth.user_deleted")) == 1

        blob = " ".join((e.reason or "") for e in db.query(GovernanceEvent).all())
        for secret in ("Init-9f3a2b1c", "Reset-9f3a2b1c", "123456"):
            assert secret not in blob, f"事件中出现明文敏感值：{secret}"


class TestAiConfigAudit:

    def test_config_update_records_field_names_only(self, client, monkeypatch):
        c, db = client
        # 隔离文件 I/O：只验证审计行为，不写真实 llm_config.json
        monkeypatch.setattr(llm, "save_config", lambda payload: None)
        auth = _login(c)
        secret = "sk-SECRET-9f3a2b1c"
        r = c.put("/api/ai/config", headers=auth,
                  json={"api_key": secret, "provider": "deepseek"})
        assert r.status_code == 200, r.text

        rows = _events(db, "ai.config_updated")
        assert len(rows) == 1
        reason = rows[0].reason or ""
        assert "api_key:changed" in reason and "provider" in reason
        assert secret not in reason, "配置审计不得包含密钥值"


class TestAiReviewDecisionAudit:
    """审批/驳回决策必须留痕。

    用桩替换 Human Gate 服务：本测试只验证「路由层决策动作是否落审计」，
    不重复覆盖 Human Gate 自身的状态机（那由 test_review / test_human_* 负责）。
    """

    def _stub(self, monkeypatch, *, status="approved", state="APPROVED", action="approve"):
        import types
        import routers.ai as ai_router

        class _Stub:
            def approve(self, **kw):
                # 路由返回体引用 execution_id/state/action/reviewed_at → 桩需齐备
                return types.SimpleNamespace(execution_id=kw.get("execution_id"),
                                             status=status, state="APPROVED",
                                             action="approve",
                                             reviewer=kw.get("reviewer"),
                                             reviewed_at=None,
                                             comments=kw.get("comments"), applied=False,
                                             applied_at=None)

            def reject(self, **kw):
                return types.SimpleNamespace(execution_id=kw.get("execution_id"),
                                             state=state, action=action, reviewer=kw.get("reviewer"),
                                             reviewed_at=None, comments=kw.get("comments"))

        monkeypatch.setattr(ai_router, "get_human_gate_service", lambda db: _Stub())

    def test_approve_writes_audit_log(self, client, monkeypatch):
        c, db = client
        import tenant as tenant_service
        from models import User, LegacyUserMembership
        t = tenant_service.create_tenant(db, "p45t", "租户P45")
        uid = db.query(User).filter_by(username="admin").first().id
        db.add(LegacyUserMembership(user_id=uid, tenant_id=t.id, role_code="member"))
        db.commit()
        self._stub(monkeypatch)

        auth = _login(c)
        r = c.post("/api/ai/reviews/ext-p45-1/approve",
                   headers={**auth, "X-Tenant-ID": str(t.id)},
                   json={"reviewer": "冒名者", "comments": "ok"})
        assert r.status_code == 200, r.text
        rows = (db.query(AuditLog)
                .filter_by(tenant_id=t.id, entity_type="ai_review",
                           action="approve").all())
        assert len(rows) == 1
        assert "ext-p45-1" in (rows[0].detail or "")

    def test_reject_writes_audit_log(self, client, monkeypatch):
        c, db = client
        import tenant as tenant_service
        from models import User, LegacyUserMembership
        t = tenant_service.create_tenant(db, "p45t2", "租户P45b")
        uid = db.query(User).filter_by(username="admin").first().id
        db.add(LegacyUserMembership(user_id=uid, tenant_id=t.id, role_code="member"))
        db.commit()
        self._stub(monkeypatch, status="rejected", state="REJECTED", action="reject")

        auth = _login(c)
        r = c.post("/api/ai/reviews/ext-p45-2/reject",
                   headers={**auth, "X-Tenant-ID": str(t.id)},
                   json={"reviewer": "冒名者", "comments": "不合规"})
        assert r.status_code == 200, r.text
        rows = (db.query(AuditLog)
                .filter_by(tenant_id=t.id, entity_type="ai_review",
                           action="reject").all())
        assert len(rows) == 1
        assert "ext-p45-2" in (rows[0].detail or "")
