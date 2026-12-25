"""REPAIR-21 — 飞轮回流幂等与知识门禁测试。

覆盖：未确认拒绝（400）、同一招标重复回流只沉淀一份、跨租户拒绝。
隔离：内存 SQLite + StaticPool；RAG 分块/嵌入用轻量替身，避免外部依赖。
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
import flywheel as fw_module
from auth import hash_password
from database import Base, get_db
from models import (BizProject, KnowledgeBase, KnowledgeDocument,
                    LegacyUserMembership, Membership, Organization, Role,
                    Tender, TenantUser, User)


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

    # 替身：跳过真实分块/嵌入，仅写入文档行（内容不影响幂等语义）
    def fake_add_document(db_, kb_id, tenant_id, title, content, source="", commit=True):
        doc = KnowledgeDocument(knowledge_base_id=kb_id, tenant_id=tenant_id,
                                title=title, source=source)
        db_.add(doc)
        db_.commit()
        db_.refresh(doc)
        return doc
    monkeypatch.setattr(fw_module.rag_service, "add_document", fake_add_document)

    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _setup(db, code="r21"):
    import tenant as tenant_service
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    admin = db.query(User).filter(User.username == "admin").first()
    tu = TenantUser(tenant_id=t.id, username=f"u{code}", name="u",
                    password_hash=hash_password("pw"), status="active")
    db.add(tu); db.commit(); db.refresh(tu)
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t.id,
                                role_code="member", tenant_user_id=tu.id))
    org = Organization(tenant_id=t.id, code=f"o{code}", name="o")
    db.add(org); db.commit(); db.refresh(org)
    role = Role(tenant_id=t.id, code=f"r{code}", name="r", is_system=False)
    db.add(role); db.commit(); db.refresh(role)
    db.add(Membership(tenant_id=t.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    proj = BizProject(tenant_id=t.id, name="P21", code=f"P-{code}", status="active")
    db.add(proj); db.commit(); db.refresh(proj)
    tender = Tender(tenant_id=t.id, biz_project_id=proj.id, code=f"T-{code}",
                    title="复盘招标", status="active")
    db.add(tender); db.commit(); db.refresh(tender)
    return t, proj, tender


def _hdr(c, tenant_id):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": str(tenant_id)}


def test_deposit_requires_confirmation(env):
    c, db = env
    t, proj, tender = _setup(db)
    h = _hdr(c, t.id)
    r = c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
               headers=h, json={})
    assert r.status_code == 400
    assert "confirmed" in r.text
    assert db.query(KnowledgeDocument).count() == 0


def test_deposit_is_idempotent_per_tender(env):
    c, db = env
    t, proj, tender = _setup(db, "r21b")
    h = _hdr(c, t.id)
    body = {"confirmed": True, "project_id": proj.id}
    r1 = c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
                headers=h, json=body)
    r2 = c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
                headers=h, json=body)
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert r1.json()["knowledge_document_ids"] == r2.json()["knowledge_document_ids"]

    rows = (db.query(KnowledgeDocument)
            .filter_by(tenant_id=t.id, source_type="flywheel-retrospective",
                       source_id=tender.id).all())
    assert len(rows) == 1, "同一招标重复回流必须只沉淀一份"
    assert db.query(KnowledgeDocument).filter_by(tenant_id=t.id).count() == 1


def test_deposit_rejects_cross_tenant(env):
    c, db = env
    t1, _, tender1 = _setup(db, "r21c")
    t2, _, _ = _setup(db, "r21d")
    h2 = _hdr(c, t2.id)
    # 用 t2 的会话去给 t2 灌 t1 的招标 → 不存在/无权
    r = c.post(f"/api/tenants/{t2.id}/tenders/{tender1.id}/deposit-knowledge",
               headers=h2, json={"confirmed": True})
    assert r.status_code in (403, 404), r.text


def test_repeat_after_failure_still_single(env):
    """先拒绝再由人工确认：只沉淀一次，且经验库唯一。"""
    c, db = env
    t, proj, tender = _setup(db, "r21e")
    h = _hdr(c, t.id)
    assert c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
                  headers=h, json={}).status_code == 400
    assert c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
                  headers=h, json={"confirmed": True}).status_code == 200
    assert db.query(KnowledgeBase).filter_by(tenant_id=t.id).count() == 1
    assert db.query(KnowledgeDocument).filter_by(tenant_id=t.id).count() == 1
