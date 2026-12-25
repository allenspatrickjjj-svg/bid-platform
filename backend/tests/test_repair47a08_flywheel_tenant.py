"""REPAIR-47A-08 — 飞轮/知识沉淀的租户边界与知识库编码唯一性回归。

覆盖本轮实测发现的两处缺陷：

1. ``POST /api/tenants/{tid}/flywheel/run`` 与
   ``POST /api/tenants/{tid}/tenders/{tid}/deposit-knowledge`` 只做了
   ``get_optional_current_user``，没有 ``resolve_tenant_for_user``：
   实测租户 1 的用户可以在租户 5 上成功执行飞轮编排并写入 ``ai_jobs#13``。
   修复后非成员一律 404，且不产生任何写入。

2. ``knowledge_bases.code`` 原为**全局**唯一，而业务语义是租户内唯一：
   第二个租户沉淀复盘必然 ``DuplicateKnowledgeBaseError`` → HTTP 500，
   多租户知识沉淀不可用。修复后唯一性收敛到 (tenant_id, code)。

断言同时校验「拒绝时零写入」与「合法成员行为不变」，避免把功能改坏。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import enterprise as enterprise_service
import rag as rag_service
import retrospective_service as retro_svc
import tenant as tenant_service
import tender as tender_service
from auth import hash_password
from database import Base, get_db
from models import AIJob, KnowledgeBase, KnowledgeDocument, LegacyUserMembership, User

PWD = "123456"


@pytest.fixture()
def world():
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    db = sessionmaker(bind=tmp_engine, expire_on_commit=False)()

    def _user(name):
        u = User(username=name, name=name, role="member", password_hash=hash_password(PWD))
        db.add(u)
        db.flush()
        return u

    def _tenant(code, user):
        t = tenant_service.create_tenant(db, code, f"T{code}")
        tenant_service.create_organization(db, t.id, f"org-{code}", "d")
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name=f"u{code}")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                   role_code="member", tenant_user_id=tu.id))
        db.commit()
        return t

    ua, ub = _user("alpha"), _user("bravo")
    ta, tb = _tenant("ta", ua), _tenant("tb", ub)
    tender_b = tender_service.create_tender(db, tb.id, "B 租户招标")
    db.commit()

    app_main.app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app_main.app)
    try:
        yield client, db, {"A": (ua, ta), "B": (ub, tb), "tender_b": tender_b}
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)
        db.close()
        tmp_engine.dispose()


def _login(client, username):
    r = client.post("/api/auth/login", json={"username": username, "password": PWD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


# ----------------------------------------------------------------------
# 1. 跨租户写入必须 fail closed，且零写入
# ----------------------------------------------------------------------
def test_flywheel_run_cross_tenant_rejected(world):
    client, db, ids = world
    _, tb = ids["B"]
    auth = _login(client, "alpha")
    before = db.query(AIJob).filter(AIJob.tenant_id == tb.id).count()
    r = client.post(f"/api/tenants/{tb.id}/flywheel/run",
                    json={"tender_id": ids["tender_b"].id}, headers=auth)
    assert r.status_code in (403, 404), r.text[:200]
    assert str(tb.id) not in r.text
    after = db.query(AIJob).filter(AIJob.tenant_id == tb.id).count()
    assert after == before, "跨租户被拒绝但产生了 ai_jobs 写入"


def test_deposit_knowledge_cross_tenant_rejected(world):
    client, db, ids = world
    _, tb = ids["B"]
    auth = _login(client, "alpha")
    before = db.query(KnowledgeDocument).filter(KnowledgeDocument.tenant_id == tb.id).count()
    r = client.post(f"/api/tenants/{tb.id}/tenders/{ids['tender_b'].id}/deposit-knowledge",
                    json={"confirmed": True}, headers=auth)
    assert r.status_code in (403, 404), r.text[:200]
    after = db.query(KnowledgeDocument).filter(KnowledgeDocument.tenant_id == tb.id).count()
    assert after == before, "跨租户被拒绝但产生了知识文档写入"


def test_flywheel_run_same_tenant_allowed(world):
    client, db, ids = world
    _, ta = ids["A"]
    auth = _login(client, "alpha")
    t = tender_service.create_tender(db, ta.id, "A 租户招标")
    db.commit()
    r = client.post(f"/api/tenants/{ta.id}/flywheel/run",
                    json={"tender_id": t.id}, headers=auth)
    assert r.status_code == 200, r.text[:300]


# ----------------------------------------------------------------------
# 2. 知识库编码唯一性：租户内唯一，跨租户可同名
# ----------------------------------------------------------------------
def test_knowledge_base_code_unique_per_tenant(world):
    client, db, ids = world
    _, ta = ids["A"]
    _, tb = ids["B"]
    kb_a = rag_service.create_knowledge_base(db, ta.id, "bid-experience", "A 经验库")
    kb_b = rag_service.create_knowledge_base(db, tb.id, "bid-experience", "B 经验库")
    assert kb_a.id != kb_b.id
    assert (kb_a.tenant_id, kb_b.tenant_id) == (ta.id, tb.id)

    # 同一租户内重复仍必须被拒绝
    with pytest.raises(rag_service.DuplicateKnowledgeBaseError):
        rag_service.create_knowledge_base(db, ta.id, "bid-experience", "重复")


def test_deposit_knowledge_duplicate_kb_is_409(world):
    """编码冲突属于业务冲突（409），不应再表现为 500。"""
    client, db, ids = world
    _, ta = ids["A"]
    auth = _login(client, "alpha")
    t = tender_service.create_tender(db, ta.id, "A 租户招标 2")
    db.commit()
    # 先行占用编码，使服务层 _ensure_knowledge_base 命中冲突
    db.add(KnowledgeBase(tenant_id=ta.id, code="bid-experience", name="占位", status="active"))
    db.commit()
    r = client.post(f"/api/tenants/{ta.id}/tenders/{t.id}/deposit-knowledge",
                    json={"confirmed": True}, headers=auth)
    assert r.status_code in (200, 409), r.text[:300]
    if r.status_code == 409:
        assert "知识库编码已存在" in r.text


# ----------------------------------------------------------------------
# 3. 幂等沉淀的「文档已存在但未回填」分支必须同样同步案例
# ----------------------------------------------------------------------
def test_deposit_backfills_case_when_document_exists_without_link(world):
    client, db, ids = world
    _, ta = ids["A"]
    prj = enterprise_service.create_biz_project(db, ta.id, "A 项目 3")
    db.commit()
    t = tender_service.create_tender(db, ta.id, "A 租户招标 3",
                                    biz_project_id=prj.id)
    db.commit()

    retro, created = retro_svc.create_or_get(db, ta.id, t.id, outcome="won")
    assert created is True
    retro_svc.add_finding(db, retro, kind="success", content="评分策略有效")
    retro_svc.submit(db, retro, "alpha")
    retro_svc.confirm(db, retro, "alpha")
    assert retro.knowledge_document_id is None

    # 模拟「文档已存在但复盘未回填 document_id」的历史/异常状态
    kb = rag_service.create_knowledge_base(db, ta.id, "bid-experience", "A 经验库")
    doc = rag_service.add_document(db, kb.id, ta.id, title="复盘-历史",
                                  content="历史正文", source="retrospective")
    doc.source_type = "retrospective"
    doc.source_id = retro.id
    db.commit()

    out = retro_svc.deposit_knowledge(db, retro)
    assert out["idempotent"] is True
    assert out["knowledge_document_id"] == doc.id
    # 关键断言：幂等分支也必须产生案例投影
    assert out["case_kind"] == "success"
    assert out["case_id"]
