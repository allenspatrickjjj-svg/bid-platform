"""V1.0-23 — Flywheel / 复盘知识回流 REST（HTTP 面）测试。

服务层测试见 test_flywheel.py；本文件只验证 routers/flywheel.py：
- POST /flywheel/run：飞轮编排（不沉淀知识，knowledge_document_ids 恒空）
- POST /deposit-knowledge：Knowledge Gate
    * confirmed 缺省 / false → 400（绝不提前沉淀）
    * confirmed=true → 沉淀成功（复盘文档进入 RAG 投标经验库）
- GET /knowledge/bases：列出租户知识库（含 retrospective_count）
- GET /knowledge/bases/{id}/documents：跨租户 404
- 未登录 401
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
import main as app_main
from models import KnowledgeBase, KnowledgeDocument, Tender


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


def _auth(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant(db, code):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    # 租户端点要求成员关系；admin 默认只在默认租户内，此处补成员关系（非放宽授权）
    from models import User as _User, LegacyUserMembership as _LUM
    _admin = db.query(_User).filter_by(username="admin").first()
    exists = (db.query(_LUM)
              .filter_by(user_id=_admin.id, tenant_id=t.id).first())
    if exists is None:
        db.add(_LUM(user_id=_admin.id, tenant_id=t.id, role_code="member"))
        db.commit()
    return t


def _tender(db, tid, title="测试招标"):
    return tender_service.create_tender(db, tid, title)


def _retro_count(db):
    return db.query(KnowledgeDocument).filter(
        KnowledgeDocument.source == "flywheel-retrospective").count()


# ----------------------------------------------------------------------
# Knowledge Gate
# ----------------------------------------------------------------------
def test_deposit_requires_explicit_confirmation(client):
    """confirmed 缺省 / false 必须 400，且绝不产生知识文档。"""
    c, db = client
    h = _auth(c)
    t = _tenant(db, "o1")
    tender = _tender(db, t.id)

    r = c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
               json={}, headers=h)
    assert r.status_code == 400, r.text

    r = c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
               json={"confirmed": False}, headers=h)
    assert r.status_code == 400, r.text

    assert _retro_count(db) == 0


def test_deposit_confirmed_writes_retrospective(client):
    """confirmed=true 才沉淀：复盘文档进入租户投标经验库。"""
    c, db = client
    h = _auth(c)
    t = _tenant(db, "o1")
    tender = _tender(db, t.id, title="某智慧园区项目")

    r = c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
               json={"confirmed": True}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deposited"] is True
    assert len(body["knowledge_document_ids"]) == 1

    kb = (db.query(KnowledgeBase)
          .filter(KnowledgeBase.tenant_id == t.id,
                  KnowledgeBase.code == "bid-experience").first())
    assert kb is not None
    docs = db.query(KnowledgeDocument).filter(
        KnowledgeDocument.knowledge_base_id == kb.id).all()
    assert len(docs) == 1
    assert docs[0].source == "flywheel-retrospective"
    assert "复盘" in docs[0].title


def test_deposit_cross_tenant_tender_404(client):
    """招标不属于该租户 → 404（不暴露存在性）。"""
    c, db = client
    h = _auth(c)
    t1 = _tenant(db, "a")
    t2 = _tenant(db, "b")
    tender_b = _tender(db, t2.id, title="租户B的招标")

    r = c.post(f"/api/tenants/{t1.id}/tenders/{tender_b.id}/deposit-knowledge",
               json={"confirmed": True}, headers=h)
    assert r.status_code == 404, r.text
    assert _retro_count(db) == 0


# ----------------------------------------------------------------------
# 飞轮编排
# ----------------------------------------------------------------------
def test_flywheel_run_does_not_deposit(client):
    """run() 编排阶段 1~3，但绝不沉淀知识（Knowledge Gate）。"""
    c, db = client
    h = _auth(c)
    t = _tenant(db, "o1")
    tender = _tender(db, t.id)

    r = c.post(f"/api/tenants/{t.id}/flywheel/run",
               json={"tender_id": tender.id}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tender_id"] == tender.id
    assert "ops_loop" in body
    assert body["knowledge_document_ids"] == []
    assert _retro_count(db) == 0


def test_flywheel_run_missing_tender_id_400(client):
    c, db = client
    h = _auth(c)
    t = _tenant(db, "o1")
    r = c.post(f"/api/tenants/{t.id}/flywheel/run", json={}, headers=h)
    assert r.status_code == 400


# ----------------------------------------------------------------------
# 知识库读取
# ----------------------------------------------------------------------
def test_list_knowledge_bases_with_counts(client):
    c, db = client
    h = _auth(c)
    t = _tenant(db, "o1")
    tender = _tender(db, t.id, title="计数项目")

    r = c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
               json={"confirmed": True}, headers=h)
    assert r.status_code == 200, r.text

    r = c.get(f"/api/tenants/{t.id}/knowledge/bases", headers=h)
    assert r.status_code == 200, r.text
    bases = r.json()
    exp = [b for b in bases if b["code"] == "bid-experience"]
    assert len(exp) == 1
    assert exp[0]["document_count"] >= 1
    assert exp[0]["retrospective_count"] >= 1


def test_kb_documents_cross_tenant_404(client):
    c, db = client
    h = _auth(c)
    t1 = _tenant(db, "a")
    t2 = _tenant(db, "b")
    tender_a = _tender(db, t1.id, title="A项目")
    r = c.post(f"/api/tenants/{t1.id}/tenders/{tender_a.id}/deposit-knowledge",
               json={"confirmed": True}, headers=h)
    assert r.status_code == 200
    kb_a = (db.query(KnowledgeBase)
            .filter(KnowledgeBase.tenant_id == t1.id).first())

    r = c.get(f"/api/tenants/{t2.id}/knowledge/bases/{kb_a.id}/documents",
              headers=h)
    assert r.status_code == 404


def test_flywheel_endpoints_require_auth(client):
    c, db = client
    t = _tenant(db, "o1")
    tender = _tender(db, t.id)
    assert c.post(f"/api/tenants/{t.id}/flywheel/run",
                  json={"tender_id": tender.id}).status_code == 401
    assert c.get(f"/api/tenants/{t.id}/knowledge/bases").status_code == 401
    assert c.post(f"/api/tenants/{t.id}/tenders/{tender.id}/deposit-knowledge",
                  json={"confirmed": True}).status_code == 401
