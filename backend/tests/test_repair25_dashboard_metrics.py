"""REPAIR-25 / 25A — 三台指标口径统一与风险信号（驾驶舱 + 首页）。

锁定服务端返回结构（前端依赖）：
- 首页 tasks_open 读取 wb_tasks（canonical 项目维度）并提供 metrics_meta 口径；
- 驾驶舱 scores 优先读 V2 评分卡（score_cards_v2），V2 无数据时才回落 legacy 桥接；
- metrics 无法计算时显式 null + null_reason；
- risk_signals 返回 9 项事实值，缺模型的两项给 null + 原因，不编造等级或数值。
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from auth import hash_password
from database import Base
from identity_binding import bootstrap_principal
from models import (AnalysisItem, BizProject, BizScoreItem, CanonicalEntityLink,
                    LegacyUserMembership, Membership, Organization, Project,
                    Retrospective, RetrospectiveFinding, ScoreCard, ScoreItem,
                    Tenant, TenantUser, Tender, TenderAnalysis,
                    TenderAnalysisVersion, User, WorkbenchTask)
from rbac import assign_permission_to_role, create_role, ensure_system_rbac
from routers.home import home_dashboard
from routers.projects import project_dashboard


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    ensure_system_rbac(db)
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t")
    db.add(t)
    db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="manager",
             password_hash=hash_password("x"))
    db.add(u)
    db.flush()
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
    db.commit()
    bootstrap_principal(db, user=u, tenant_id=t.id)
    principal = db.query(TenantUser).filter_by(username=f"legacy:{u.username}").one()
    org = Organization(tenant_id=t.id, code=f"O{uuid.uuid4().hex[:4]}", name="O")
    db.add(org)
    db.flush()
    role = create_role(db, t.id, f"r{uuid.uuid4().hex[:6]}", "R")
    db.commit()
    assign_permission_to_role(db, role.id, "project.read")
    db.commit()
    db.add(Membership(tenant_id=t.id, organization_id=org.id,
                      user_id=principal.id, role_code=role.code))
    db.commit()
    yield db, t, u
    db.close()
    eng.dispose()


def _biz_project(db, t, name="P", status="active"):
    bp = BizProject(tenant_id=t.id, code=f"{name}-{uuid.uuid4().hex[:4]}",
                    name=name, status=status)
    db.add(bp)
    db.commit()
    db.refresh(bp)
    return bp


def _seed_dashboard(db, t):
    bp = _biz_project(db, t, "D")
    tender = Tender(tenant_id=t.id, biz_project_id=bp.id, title="T",
                    bid_deadline="2099-12-31 09:00:00")
    db.add(tender)
    db.flush()
    card = ScoreCard(tenant_id=t.id, tender_id=tender.id, name="卡", total_score=100)
    db.add(card)
    db.flush()
    db.add_all([
        BizScoreItem(tenant_id=t.id, score_card_id=card.id, category="technical",
                     name="技术1", max_score=10, target_score=10, current_score=3),
        BizScoreItem(tenant_id=t.id, score_card_id=card.id, category="price",
                     name="价格1", max_score=5, target_score=5, current_score=7),
    ])
    db.add_all([
        WorkbenchTask(tenant_id=t.id, biz_project_id=bp.id, title="t1", status="done"),
        WorkbenchTask(tenant_id=t.id, biz_project_id=bp.id, title="t2", status="draft"),
    ])
    ta = TenderAnalysis(tenant_id=t.id, tender_id=tender.id)
    db.add(ta)
    db.flush()
    tv = TenderAnalysisVersion(tenant_id=t.id, tender_analysis_id=ta.id, version_no=1,
                               status="DRAFT", created_by="test")
    db.add(tv)
    db.flush()
    db.add(AnalysisItem(tenant_id=t.id, analysis_version_id=tv.id,
                        domain="TECHNICAL", requirement="r", status="PENDING_REVIEW"))
    retro = Retrospective(tenant_id=t.id, biz_project_id=bp.id, tender_id=tender.id,
                          outcome="lost", status="DRAFT")
    db.add(retro)
    db.flush()
    db.add(RetrospectiveFinding(tenant_id=t.id, retrospective_id=retro.id,
                                kind="risk", content="风险X"))
    db.commit()
    return bp, tender


def test_home_tasks_open_counts_only_active_project_workbench_tasks(env):
    db, t, _ = env
    active = _biz_project(db, t, "active")
    archived = _biz_project(db, t, "archived", status="archived")
    db.add_all([
        WorkbenchTask(tenant_id=t.id, biz_project_id=active.id, title="a", status="draft"),
        WorkbenchTask(tenant_id=t.id, biz_project_id=active.id, title="b", status="done"),
        WorkbenchTask(tenant_id=t.id, biz_project_id=archived.id, title="c", status="draft"),
    ])
    db.commit()
    res = home_dashboard(session_tenant=t.id, db=db)
    assert res["kpis"]["tasks_open"] == 1
    meta = res["metrics_meta"]
    assert {"active_count", "due_7d", "tasks_open", "month_bids", "win_rate"} <= set(meta)
    assert meta["tasks_open"]["source"] == "wb_tasks(status!=done)"
    assert meta["month_bids"]["note"]  # 显式说明是租户内招标总数，非"本月新增"


def test_home_tasks_open_zero_without_tasks(env):
    db, t, _ = env
    _biz_project(db, t, "no-task")
    assert home_dashboard(session_tenant=t.id, db=db)["kpis"]["tasks_open"] == 0


def test_project_dashboard_metrics_v2_scores_and_risk_signals(env):
    db, t, u = env
    bp, _ = _seed_dashboard(db, t)
    res = project_dashboard(bp.id, db=db, user=u)
    assert res["scores_source"] == "score_cards_v2"
    assert len(res["scores"]) == 2
    assert all(s["source"] == "score_cards_v2" for s in res["scores"])
    assert res["scores"][0]["requirement"] is None  # V2 无内联需求文本时不编造
    m = res["metrics"]
    assert m["completion"]["value"] == 50.0
    assert m["expected_score"]["value"] == 15.0
    assert m["risk_level"]["value"] is None
    assert "ADR-G" in m["risk_level"]["null_reason"]
    assert m["time_window"]["value"] == "all_time"
    sig = {s["key"]: s for s in res["risk_signals"]}
    assert len(res["risk_signals"]) == 9
    assert sig["deadline_coverage"]["value"] == "1/1"
    assert sig["pending_analysis_items"]["value"] == 1
    assert sig["score_target_missing"]["value"] == 0
    assert sig["score_below_target"]["value"] == 1
    assert sig["open_tasks"]["value"] == 1
    assert sig["historical_failures"]["value"] == 1
    assert sig["retro_risk_findings"]["value"] == 1
    assert sig["document_completeness"]["value"] is None
    assert sig["document_completeness"]["note"]
    assert sig["quote_anomaly"]["value"] is None
    assert sig["quote_anomaly"]["note"]


def test_project_dashboard_empty_state_reports_null_with_reason(env):
    db, t, u = env
    bp = _biz_project(db, t, "empty")
    res = project_dashboard(bp.id, db=db, user=u)
    assert res["scores_source"] == "empty"
    assert res["scores"] == []
    assert res["metrics"]["completion"]["value"] is None
    assert res["metrics"]["completion"]["null_reason"]
    assert res["metrics"]["expected_score"]["value"] is None
    assert res["metrics"]["expected_score"]["null_reason"]
    sig = {s["key"]: s for s in res["risk_signals"]}
    assert sig["deadline_coverage"]["value"] == "0/0"
    assert sig["open_tasks"]["value"] == 0
    assert sig["historical_failures"]["value"] == 0


def test_project_dashboard_legacy_fallback_keeps_source_label(env):
    db, t, u = env
    bp = _biz_project(db, t, "legacy")
    lp = Project(tenant_id=t.id, name="legacy", tenderer="x", description="d")
    db.add(lp)
    db.flush()
    db.add(ScoreItem(tenant_id=t.id, project_id=lp.id, category="技术", name="旧项",
                     max_score=10, target_score=8, current_score=5, strategy=None, version=2))
    db.add(CanonicalEntityLink(
        tenant_id=t.id, legacy_type="project", legacy_id=lp.id,
        canonical_type="biz_project", canonical_id=bp.id,
        link_source="manual", evidence="test", created_by="test",
        created_at="2026-01-01", voided_at=None))
    db.commit()
    res = project_dashboard(bp.id, db=db, user=u)
    assert res["scores_source"] == "score_items_legacy"
    assert res["scores"][0]["name"] == "旧项"
    assert res["scores"][0]["source"] == "score_items_legacy"
