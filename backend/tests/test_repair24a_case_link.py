"""REPAIR-24A — 复盘 → 案例中心联动测试。

覆盖：成功/失败分流、未确认不生成、幂等、跨项目/跨租户隔离、详情可追溯。
隔离：内存 SQLite + StaticPool；RAG 用替身。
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
from models import (BizProject, KnowledgeDocument, LegacyUserMembership,
                    Membership, Organization, Retrospective, Role, Tender,
                    TenantUser, User)
from models_bid_knowledge import BidCase, FailureCase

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
        db_.add(doc); db_.flush()
        return doc
    monkeypatch.setattr(rag, "add_document", fake_add_document)

    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _setup(db, code="r24a"):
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
    proj = BizProject(tenant_id=t.id, name="P24A", code=f"P-{code}", status="active")
    db.add(proj); db.commit(); db.refresh(proj)
    tender = Tender(tenant_id=t.id, biz_project_id=proj.id, code=f"T-{code}",
                    title="联动招标", tenderer="某单位", status="active")
    db.add(tender); db.commit(); db.refresh(tender)
    return t, proj, tender


def _hdr(c, tenant_id):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": str(tenant_id)}


def _confirmed_retro(c, h, tender_id, outcome, findings):
    r = c.post("/api/retrospectives", headers=h,
               json={"tender_id": tender_id, "outcome": outcome, "summary": "摘要"})
    rid = r.json()["id"]
    for kind, content in findings:
        assert c.post(f"/api/retrospectives/{rid}/findings", headers=h,
                      json={"kind": kind, "content": content}).status_code == 200
    assert c.post(f"/api/retrospectives/{rid}/submit", headers=h).status_code == 200
    assert c.post(f"/api/retrospectives/{rid}/confirm", headers=h).status_code == 200
    return rid


def test_won_retro_creates_success_case(env):
    c, db = env
    t, proj, tender = _setup(db)
    h = _hdr(c, t.id)
    rid = _confirmed_retro(c, h, tender.id, "won",
                           [("success", "响应速度快"), ("improvement", "可提前备货")])
    d = c.post(f"/api/retrospectives/{rid}/deposit", headers=h)
    assert d.status_code == 200, d.text
    assert d.json()["case_kind"] == "success"

    case = db.query(BidCase).filter_by(source_retrospective_id=rid).one()
    assert case.biz_project_id == proj.id and case.tender_id == tender.id
    assert case.human_approval_state == "APPROVED"

    # 案例中心可见 + 详情可回溯
    lst = c.get(f"/api/cases?kind=success&project_id={proj.id}", headers=h).json()
    assert lst["total"] == 1 and lst["items"][0]["retrospective_id"] == rid
    detail = c.get(f"/api/cases/success/{case.id}", headers=h).json()
    assert detail["retrospective"]["id"] == rid
    assert detail["retrospective"]["status"] == "CONFIRMED"
    assert len(detail["retrospective"]["findings"]) == 2


def test_lost_retro_creates_failure_case(env):
    c, db = env
    t, proj, tender = _setup(db, "r24ab")
    h = _hdr(c, t.id)
    rid = _confirmed_retro(c, h, tender.id, "lost",
                           [("failure", "报价高出 8%"),
                            ("improvement", "引入第二供应商"),
                            ("risk", "交付周期紧")])
    d = c.post(f"/api/retrospectives/{rid}/deposit", headers=h)
    assert d.status_code == 200, d.text
    assert d.json()["case_kind"] == "failure"

    case = db.query(FailureCase).filter_by(source_retrospective_id=rid).one()
    assert "报价高出" in (case.failure_reasons or "")
    assert "第二供应商" in (case.improvement_suggestions or "")
    assert "交付周期" in (case.competition_analysis or "")
    assert case.human_approval_state == "APPROVED"


def test_unconfirmed_retro_cannot_enter_cases(env):
    c, db = env
    t, proj, tender = _setup(db, "r24ac")
    h = _hdr(c, t.id)
    rid = c.post("/api/retrospectives", headers=h,
                 json={"tender_id": tender.id, "outcome": "won"}).json()["id"]
    c.post(f"/api/retrospectives/{rid}/findings", headers=h,
           json={"kind": "success", "content": "暂未确认"})
    r = c.post(f"/api/retrospectives/{rid}/deposit", headers=h)
    assert r.status_code == 409
    assert db.query(BidCase).filter_by(source_retrospective_id=rid).count() == 0


def test_repeat_deposit_keeps_single_case(env):
    c, db = env
    t, proj, tender = _setup(db, "r24ad")
    h = _hdr(c, t.id)
    rid = _confirmed_retro(c, h, tender.id, "won", [("success", "一次成功")])
    a = c.post(f"/api/retrospectives/{rid}/deposit", headers=h).json()
    b = c.post(f"/api/retrospectives/{rid}/deposit", headers=h).json()
    assert a["case_id"] == b["case_id"]
    assert db.query(BidCase).filter_by(source_retrospective_id=rid).count() == 1


def test_case_isolation_by_project_and_tenant(env):
    c, db = env
    t1, proj1, tender1 = _setup(db, "r24ae")
    t1b, proj1b, tender1b = _setup(db, "r24af")
    h1 = _hdr(c, t1.id)

    rid = _confirmed_retro(c, h1, tender1.id, "won", [("success", "项目A经验")])
    c.post(f"/api/retrospectives/{rid}/deposit", headers=h1)

    # 同租户不同项目 → 按项目过滤不可见
    lst = c.get(f"/api/cases?project_id={proj1b.id}", headers=h1).json()
    assert lst["total"] == 0
    # 跨租户 → 空
    t2 = _setup(db, "r24ag")[0]
    h2 = _hdr(c, t2.id)
    assert c.get("/api/cases", headers=h2).json()["total"] == 0
    case = db.query(BidCase).filter_by(source_retrospective_id=rid).one()
    assert c.get(f"/api/cases/success/{case.id}", headers=h2).status_code == 404


def test_unknown_outcome_skips_case(env):
    c, db = env
    t, proj, tender = _setup(db, "r24ah")
    h = _hdr(c, t.id)
    rid = _confirmed_retro(c, h, tender.id, "unknown", [("risk", "结果未回传")])
    d = c.post(f"/api/retrospectives/{rid}/deposit", headers=h).json()
    assert d["case_id"] is None
    assert db.query(BidCase).filter_by(source_retrospective_id=rid).count() == 0
    assert db.query(FailureCase).filter_by(source_retrospective_id=rid).count() == 0


def test_failure_case_asset_uses_real_project_name(env):
    """案例中心应显示失败案例的真实项目名，而非 FailureCase-{id}。"""
    from models_bid_knowledge import FailureCase
    from bid_knowledge_service import BidKnowledgeService

    svc = BidKnowledgeService(env[1], 1, None)
    asset = FailureCase(id=7, tenant_id=1, project_name="R30 失败案例",
                        human_approval_state="APPROVED")
    out = svc._serialize_asset(asset)
    assert out["name"] == "R30 失败案例"
