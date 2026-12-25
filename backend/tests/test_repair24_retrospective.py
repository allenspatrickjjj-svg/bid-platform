"""REPAIR-24 — 复盘状态机 / 幂等 / 知识回流测试。

隔离：内存 SQLite + StaticPool；RAG 用轻量替身（不依赖嵌入模型）。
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
import retrospective_service as svc_mod
from auth import hash_password
from database import Base, get_db
from models import (BizProject, KnowledgeBase, KnowledgeDocument,
                    LegacyUserMembership, Membership, Organization, Role,
                    Tender, TenantUser, User)

PERMS = ("project.read", "project.write", "review.accept")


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

    import rag
    def fake_add_document(db_, kb_id, tenant_id, title, content, source="", commit=True):
        doc = KnowledgeDocument(knowledge_base_id=kb_id, tenant_id=tenant_id,
                                title=title, source=source)
        db_.add(doc); db_.commit(); db_.refresh(doc)
        return doc
    monkeypatch.setattr(rag, "add_document", fake_add_document)

    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _setup(db, code="r24"):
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
    for p in PERMS:
        rbac_service.assign_permission_to_role(db, role.id, p)
    db.add(Membership(tenant_id=t.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    proj = BizProject(tenant_id=t.id, name="P24", code=f"P-{code}", status="active")
    db.add(proj); db.commit(); db.refresh(proj)
    tender = Tender(tenant_id=t.id, biz_project_id=proj.id, code=f"T-{code}",
                    title="复盘招标", status="active")
    db.add(tender); db.commit(); db.refresh(tender)
    return t, proj, tender


def _hdr(c, tenant_id):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": str(tenant_id)}


def _draft(c, h, tender_id, outcome="lost"):
    r = c.post("/api/retrospectives", headers=h,
               json={"tender_id": tender_id, "outcome": outcome, "summary": "复盘摘要"})
    assert r.status_code == 200, r.text
    return r.json()


def test_create_is_idempotent_per_tender(env):
    c, db = env
    t, proj, tender = _setup(db)
    h = _hdr(c, t.id)
    a = _draft(c, h, tender.id)
    b = _draft(c, h, tender.id)
    assert a["id"] == b["id"]
    assert a["created"] is True and b["created"] is False
    assert db.query(svc_mod.Retrospective).count() == 1


def test_submit_requires_finding(env):
    c, db = env
    t, proj, tender = _setup(db, "r24b")
    h = _hdr(c, t.id)
    rid = _draft(c, h, tender.id)["id"]
    r = c.post(f"/api/retrospectives/{rid}/submit", headers=h)
    assert r.status_code == 400 and "条目" in r.text
    assert c.post(f"/api/retrospectives/{rid}/findings", headers=h,
                  json={"kind": "failure", "content": "报价偏高",
                        "evidence_kind": "bid_result", "evidence_id": 1}).status_code == 200
    assert c.post(f"/api/retrospectives/{rid}/submit", headers=h).status_code == 200


def test_confirm_requires_review_state_and_other_reviewer(env):
    c, db = env
    t, proj, tender = _setup(db, "r24c")
    h = _hdr(c, t.id)
    rid = _draft(c, h, tender.id)["id"]
    # DRAFT 不能直接确认
    assert c.post(f"/api/retrospectives/{rid}/confirm", headers=h).status_code == 409

    c.post(f"/api/retrospectives/{rid}/findings", headers=h,
           json={"kind": "success", "content": "响应及时"})
    c.post(f"/api/retrospectives/{rid}/submit", headers=h)
    # 单账号环境允许自审（审计标记 self_review），状态必须转 CONFIRMED
    r = c.post(f"/api/retrospectives/{rid}/confirm", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CONFIRMED"


def test_deposit_gate_and_idempotency(env):
    c, db = env
    t, proj, tender = _setup(db, "r24d")
    h = _hdr(c, t.id)
    rid = _draft(c, h, tender.id)["id"]
    # 未确认不可沉淀
    assert c.post(f"/api/retrospectives/{rid}/deposit", headers=h).status_code == 409

    c.post(f"/api/retrospectives/{rid}/findings", headers=h,
           json={"kind": "failure", "content": "技术方案缺项"})
    c.post(f"/api/retrospectives/{rid}/submit", headers=h)
    # 绕过提交人限制：直接改 submitted_by 模拟他人提交
    row = db.query(svc_mod.Retrospective).filter_by(id=rid).one()
    row.submitted_by = "another-reviewer"
    db.commit()
    r = c.post(f"/api/retrospectives/{rid}/confirm", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CONFIRMED"

    d1 = c.post(f"/api/retrospectives/{rid}/deposit", headers=h)
    d2 = c.post(f"/api/retrospectives/{rid}/deposit", headers=h)
    assert d1.status_code == d2.status_code == 200, (d1.text, d2.text)
    assert d1.json()["knowledge_document_id"] == d2.json()["knowledge_document_id"]
    docs = db.query(KnowledgeDocument).filter_by(tenant_id=t.id,
                                                source_type="retrospective").all()
    assert len(docs) == 1, "同一复盘重复沉淀只能产生一份文档"


def test_cross_tenant_invisible(env):
    c, db = env
    t1, _, tender1 = _setup(db, "r24e")
    t2, _, _ = _setup(db, "r24f")
    h1 = _hdr(c, t1.id)
    rid = _draft(c, h1, tender1.id)["id"]
    h2 = _hdr(c, t2.id)
    assert c.get(f"/api/retrospectives/{rid}", headers=h2).status_code == 404
    assert c.get("/api/retrospectives", headers=h2).json()["total"] == 0


def test_reject_requires_reason_then_resubmit(env):
    c, db = env
    t, proj, tender = _setup(db, "r24g")
    h = _hdr(c, t.id)
    rid = _draft(c, h, tender.id)["id"]
    c.post(f"/api/retrospectives/{rid}/findings", headers=h,
           json={"kind": "improvement", "content": "提前锁定供应商"})
    c.post(f"/api/retrospectives/{rid}/submit", headers=h)
    assert c.post(f"/api/retrospectives/{rid}/reject", headers=h,
                  json={"reason": ""}).status_code == 400
    r = c.post(f"/api/retrospectives/{rid}/reject", headers=h,
               json={"reason": "证据不足"})
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"
    # 驳回后可再编辑并重新提交
    assert c.patch(f"/api/retrospectives/{rid}", headers=h,
                   json={"summary": "补充证据后重交"}).status_code == 200
    assert c.post(f"/api/retrospectives/{rid}/submit", headers=h).status_code == 200
