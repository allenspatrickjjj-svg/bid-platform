"""V1.0-15 — Observability（AITrace / AuditLog / Cost 聚合）REST 测试。

覆盖：
- trace 列表（按 agent/provider/model/execution_mode/success 多维过滤）
- trace summary 聚合（总量/token/cost/成功失败/分组）
- 单条 trace 详情（跨租户 404）
- audit 列表（按 entity_type/entity_id 过滤）
- 敏感字段不泄漏（无 api_key/authorization/secret/raw prompt）
- 跨租户隔离、未登录 401
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import tenant as tenant_service
import observability as obs
import main as app_main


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
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _make_tenant(db, code="o1"):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    # BP-SEC-POLICY-12：读端点现要求调用方是目标租户成员（未绑定主体走既有回退）。
    from models import LegacyUserMembership, User
    _admin = db.query(User).filter_by(username="admin").first()
    if _admin is not None and not db.query(LegacyUserMembership).filter_by(
            user_id=_admin.id, tenant_id=t.id).first():
        db.add(LegacyUserMembership(user_id=_admin.id, tenant_id=t.id, role_code="member"))
        db.commit()
    return t


def _trace(db, tid, **kw):
    return obs.trace_ai_call(db, tid, **kw)


class TestTraceApi:

    def test_list_and_summary(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        _trace(db, t.id, agent="bid_doc_parse", capability="doc_parse",
               provider_resolver=lambda: "starsea",
               model_resolver=lambda: "deepseek-v4-flash",
               execution_mode="real", token_usage=100, cost=0.05,
               latency_ms=2000)
        _trace(db, t.id, agent="risk_analysis", capability="risk",
               provider_resolver=lambda: "starsea",
               model_resolver=lambda: "deepseek-v4-flash",
               execution_mode="real", token_usage=300, cost=0.15,
               latency_ms=4000)
        _trace(db, t.id, agent="risk_analysis", capability="risk",
               execution_mode="simulated", token_usage=0, cost=0.0,
               latency_ms=0, failure="boom")

        # 列表 3 条
        r = c.get(f"/api/tenants/{t.id}/traces", headers=auth)
        assert r.status_code == 200, r.text
        assert len(r.json()) == 3

        # 按 agent 过滤
        r = c.get(f"/api/tenants/{t.id}/traces?agent=risk_analysis", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 2

        # 按 execution_mode=real
        r = c.get(f"/api/tenants/{t.id}/traces?execution_mode=real", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 2

        # 按 model 过滤
        r = c.get(f"/api/tenants/{t.id}/traces?model=deepseek-v4-flash", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 2

        # success=true（2 条成功）/ false（1 条失败）
        r = c.get(f"/api/tenants/{t.id}/traces?success=true", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 2
        r = c.get(f"/api/tenants/{t.id}/traces?success=false", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1
        assert r.json()[0]["failure"] == "boom"

        # summary 聚合
        r = c.get(f"/api/tenants/{t.id}/traces/summary", headers=auth)
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["total_traces"] == 3
        assert s["total_tokens"] == 400
        assert s["success_count"] == 2
        assert s["failure_count"] == 1
        assert s["by_provider"]["starsea"]["count"] == 2
        assert s["by_execution_mode"]["simulated"]["count"] == 1

    def test_trace_detail_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "oa")
        t2 = _make_tenant(db, "ob")
        tr = _trace(db, t1.id, agent="a")
        # 本租户可读
        r = c.get(f"/api/traces/{tr.trace_id}?tenant_id={t1.id}", headers=auth)
        assert r.status_code == 200 and r.json()["trace_id"] == tr.trace_id
        # 跨租户 404
        r = c.get(f"/api/traces/{tr.trace_id}?tenant_id={t2.id}", headers=auth)
        assert r.status_code == 404

    def test_no_sensitive_fields(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        _trace(db, t.id, agent="a", result_summary="正文摘要")
        r = c.get(f"/api/tenants/{t.id}/traces", headers=auth)
        body = r.text.lower()
        for leak in ("api_key", "authorization", "secret", "password", "sk-"):
            assert leak not in body, f"trace 输出泄漏敏感字段: {leak}"

    def test_audit_list(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        obs.record_audit(db, t.id, entity_type="solution", entity_id=1,
                         action="accept", detail="人工确认")
        obs.record_audit(db, t.id, entity_type="score_card", entity_id=2,
                         action="modify")
        # 全量
        r = c.get(f"/api/tenants/{t.id}/audits", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 2
        # 按 entity_type
        r = c.get(f"/api/tenants/{t.id}/audits?entity_type=solution", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1
        assert r.json()[0]["action"] == "accept"

    def test_cross_tenant_list_isolated(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "oc")
        t2 = _make_tenant(db, "od")
        _trace(db, t1.id, agent="secret_agent")
        # t2 看不到 t1 的 trace
        r = c.get(f"/api/tenants/{t2.id}/traces", headers=auth)
        assert r.status_code == 200 and r.json() == []
        r = c.get(f"/api/tenants/{t2.id}/traces/summary", headers=auth)
        assert r.json()["total_traces"] == 0

    def test_unauth_401(self, client):
        c, db = client
        t = _make_tenant(db)
        assert c.get(f"/api/tenants/{t.id}/traces").status_code == 401
        assert c.get(f"/api/tenants/{t.id}/audits").status_code == 401
