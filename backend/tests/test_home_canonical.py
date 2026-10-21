"""首页总指挥台 /api/home — canonical 收敛与租户隔离。

此前读 legacy Project / BidResult / BidTask，canonical 交付库中为空 → KPI 恒 0。
本测试锁定收敛后的语义：
- 项目/招标/结果分别取自 BizProject / Tender / SubmissionEvidence；
- 严格按服务端解析租户过滤（跨租户不可见）；
- canonical 无对应语义的 legacy 字段（stage/completion/score/risk/owner）留空，
  且响应带 canonical_note 说明，**绝不伪造**。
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
import tenant as tenant_service
from database import Base, get_db
from models import (
    BizProject,
    LegacyUserMembership,
    SubmissionEvidence,
    Tender,
)


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _member(db, tenant_id):
    from models import User

    u = db.query(User).filter_by(username="admin").first()
    if not db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == u.id,
        LegacyUserMembership.tenant_id == tenant_id,
    ).first():
        db.add(LegacyUserMembership(
            user_id=u.id, tenant_id=tenant_id, tenant_user_id=None, role_code="member"))
        db.commit()


def _biz_project(db, tenant_id, name, status="active"):
    p = BizProject(tenant_id=tenant_id, name=name, status=status,
                   code=f"BP-{tenant_id}-{name}")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _home(client, tenant_id):
    return client.get("/api/home", headers={**_login(client), "X-Tenant-ID": str(tenant_id)})


def test_home_reads_canonical_projects_and_tenders(env):
    client, db = env
    ta = tenant_service.create_tenant(db, "ha", "HA")
    _member(db, ta.id)
    p = _biz_project(db, ta.id, "智慧政务云")
    db.add(Tender(tenant_id=ta.id, biz_project_id=p.id, title="T1", code="T1",
                  tenderer="某招标单位", status="draft"))
    db.commit()

    r = _home(client, ta.id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kpis"]["active_count"] == 1
    assert body["kpis"]["month_bids"] == 1
    assert len(body["projects"]) == 1
    assert body["projects"][0]["name"] == "智慧政务云"
    assert body["projects"][0]["tenderer"] == "某招标单位"


def test_home_win_stats_from_canonical_evidence(env):
    """中标金额/中标率取自 canonical SubmissionEvidence（won）。"""
    client, db = env
    ta = tenant_service.create_tenant(db, "hb", "HB")
    _member(db, ta.id)
    _biz_project(db, ta.id, "P1")
    db.add(SubmissionEvidence(tenant_id=ta.id, project_id=1, evidence_type="result",
                              result="won", bid_amount=100.0, award_amount=90.0,
                              recorded_by="tester",
                              recorded_at="2026-01-02 00:00:00"))
    db.commit()

    body = _home(client, ta.id).json()
    assert body["kpis"]["won_amount"] == 90.0
    assert body["kpis"]["win_rate"] == 100.0


def test_home_cross_tenant_not_visible(env):
    client, db = env
    ta = tenant_service.create_tenant(db, "hc", "HC")
    tb = tenant_service.create_tenant(db, "hd", "HD")
    _member(db, ta.id)
    _biz_project(db, ta.id, "A")
    _biz_project(db, tb.id, "B")
    db.commit()

    body = _home(client, ta.id).json()
    assert [p["name"] for p in body["projects"]] == ["A"]
    assert body["kpis"]["active_count"] == 1


def test_home_does_not_fabricate_legacy_fields(env):
    """canonical 无 stage/完成度/得分/风险/负责人语义 → 留空并给出说明。"""
    client, db = env
    ta = tenant_service.create_tenant(db, "he", "HE")
    _member(db, ta.id)
    _biz_project(db, ta.id, "P1")
    db.commit()

    body = _home(client, ta.id).json()
    p = body["projects"][0]
    assert p["stage"] == "" and p["completion"] is None
    assert p["score"] is None and p["risk"] is None and p["owner"] == ""
    assert body["risks"] == [] and body["suggestions"] == []
    assert body["canonical_note"]


def test_home_string_deadline_due_7d(env):
    """Tender.bid_deadline 在 canonical 中是字符串列；直接与 date 比较会 500。

    回归锁定：字符串截止日必须被正确解析（7 天内计入 due_7d，远期不计入）。
    """
    from datetime import date, timedelta

    client, db = env
    ta = tenant_service.create_tenant(db, "hf", "HF")
    _member(db, ta.id)
    p = _biz_project(db, ta.id, "P1")
    soon = (date.today() + timedelta(days=3)).isoformat() + " 09:30:00"
    far = (date.today() + timedelta(days=120)).isoformat() + " 09:30:00"
    db.add(Tender(tenant_id=ta.id, biz_project_id=p.id, title="近", code="T-SOON",
                  bid_deadline=soon, status="draft"))
    db.add(Tender(tenant_id=ta.id, biz_project_id=p.id, title="远", code="T-FAR",
                  bid_deadline=far, status="draft"))
    db.commit()

    body = _home(client, ta.id).json()
    assert body["kpis"]["due_7d"] == 1
    assert body["kpis"]["month_bids"] == 2
