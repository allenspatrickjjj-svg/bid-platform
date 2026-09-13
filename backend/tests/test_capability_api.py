"""Phase 12.4 — Capability Matching REST 测试（企业能力 → 策略）。

覆盖：能力登记 CRUD 语义、事实/推断分界（400）、列表过滤、
由能力生成优势（provenance=capability）、跨租户 404、认证保护。

隔离纪律：内存 SQLite + StaticPool + dependency_overrides，不触碰真实库。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import tenant as tenant_service
import tender as tender_service
import enterprise as enterprise_service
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
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_enterprise(db, t, code="e1"):
    return enterprise_service.create_enterprise(db, t.id, code, f"企业{code}")


class TestCapabilityApi:

    def test_create_and_list_capabilities(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)

        r = c.post(f"/api/tenants/{t.id}/capabilities",
                   json={"enterprise_id": ent.id, "name": "CMMI5",
                         "category": "qualification", "level": "五级",
                         "evidence_ref": "证书 001", "verified_by": "张三"},
                   headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["evidence_type"] == "human_fact"
        assert r.json()["verified_by"] == "张三"

        c.post(f"/api/tenants/{t.id}/capabilities",
               json={"enterprise_id": ent.id, "name": "疑似大模型能力",
                     "category": "technical", "evidence_type": "ai_inference"},
               headers=auth)

        lst = c.get(f"/api/tenants/{t.id}/capabilities", headers=auth).json()
        assert len(lst) == 2
        facts = c.get(f"/api/tenants/{t.id}/capabilities?evidence_type=human_fact",
                      headers=auth).json()
        assert len(facts) == 1 and facts[0]["name"] == "CMMI5"

    def test_human_fact_without_verifier_400(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        r = c.post(f"/api/tenants/{t.id}/capabilities",
                   json={"enterprise_id": ent.id, "name": "未核实资质"},
                   headers=auth)
        assert r.status_code == 400

    def test_generate_strengths_from_capabilities(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        tdr = tender_service.create_tender(db, t.id, "招标A")
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "策略"},
                     headers=auth).json()["id"]
        c.post(f"/api/tenants/{t.id}/capabilities",
               json={"enterprise_id": ent.id, "name": "CMMI5", "level": "五级",
                     "verified_by": "张三"}, headers=auth)
        c.post(f"/api/tenants/{t.id}/capabilities",
               json={"enterprise_id": ent.id, "name": "推断能力",
                     "category": "technical", "evidence_type": "ai_inference"},
               headers=auth)

        r = c.post(f"/api/strategies/{sid}/swot/from-capabilities",
                   json={"tenant_id": t.id, "enterprise_id": ent.id,
                         "created_by": "user-1"}, headers=auth)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["created_count"] == 1 and body["skipped_inference"] == 1

        swot = c.get(f"/api/strategies/{sid}/swot?tenant_id={t.id}", headers=auth).json()
        assert len(swot["strengths"]) == 1
        assert swot["strengths"][0]["source_type"] == "capability"
        assert swot["strengths"][0]["source_ref"].startswith("能力#")

    def test_generate_is_idempotent(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        ent = _make_enterprise(db, t)
        tdr = tender_service.create_tender(db, t.id, "招标A")
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "策略"},
                     headers=auth).json()["id"]
        c.post(f"/api/tenants/{t.id}/capabilities",
               json={"enterprise_id": ent.id, "name": "ISO27001",
                     "verified_by": "李四"}, headers=auth)
        url = f"/api/strategies/{sid}/swot/from-capabilities"
        payload = {"tenant_id": t.id, "enterprise_id": ent.id}
        r1 = c.post(url, json=payload, headers=auth)
        r2 = c.post(url, json=payload, headers=auth)
        assert r1.json()["created_count"] == 1
        assert r2.json()["created_count"] == 0 and r2.json()["skipped_existing"] == 1

    def test_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "ca")
        t2 = _make_tenant(db, "cb")
        ent1 = _make_enterprise(db, t1, "ea")
        # 用租户 B 登记租户 A 企业的能力 → 404
        r = c.post(f"/api/tenants/{t2.id}/capabilities",
                   json={"enterprise_id": ent1.id, "name": "x",
                         "verified_by": "张三"}, headers=auth)
        assert r.status_code == 404
        # 用租户 B 的策略消费租户 A 企业能力 → 404
        tdr2 = tender_service.create_tender(db, t2.id, "B 招标")
        sid2 = c.post(f"/api/tenants/{t2.id}/strategies",
                      json={"tender_id": tdr2.id, "name": "s"},
                      headers=auth).json()["id"]
        r2 = c.post(f"/api/strategies/{sid2}/swot/from-capabilities",
                    json={"tenant_id": t2.id, "enterprise_id": ent1.id},
                    headers=auth)
        assert r2.status_code == 404

    def test_unauthenticated_401(self, client):
        c, _db = client
        r = c.get("/api/tenants/1/capabilities")
        assert r.status_code == 401
