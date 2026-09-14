"""TASK-020 — Score Simulation 测试：expected_score/score_range/loss/risk/improvements / Re-score / 隔离。

覆盖：
- simulate_scores 输出 expected_score、score_range、loss_items、risk_items、improvements。
- 绑定 tenant/tender/solution/solution_version。
- Re-score 生成新记录，不覆盖历史模拟。
- 基于 Review 问题推导失分/高风险项。
- 跨租户拒绝。
- 边界：不实现 TASK-021 AI Task Package。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import scoring as scoring_service
import solution as solution_service
import review as review_service
import simulation as sim_service
import strategy as strategy_service
from models import BizScoreItem
from enterprise import CrossTenantError


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_full(db, t):
    """构造 方案 + 招标 + 评分项(含 current_score) + 映射 + 内容。返回上下文。"""
    tdr = tender_service.create_tender(db, t.id, "某智慧城市项目招标")
    card = scoring_service.create_score_card(db, t.id, tdr.id, "技术卡")
    item1 = scoring_service.add_score_item(db, t.id, card.id, "技术方案", weight=0.6, max_score=15.0)
    item2 = scoring_service.add_score_item(db, t.id, card.id, "商务报价", weight=0.4, max_score=10.0)
    scoring_service.update_score_item(db, item1.id, current_score=12.0)
    scoring_service.update_score_item(db, item2.id, current_score=8.0)
    req = tender_service.add_requirement(db, t.id, tdr.id, "云资源池")
    sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
    ch = solution_service.add_chapter(db, t.id, sol.id, "章")
    sec = solution_service.add_section(db, t.id, ch.id, "节")
    solution_service.map_requirement(db, t.id, sol.id, sec.id, req.id, score_item_id=item1.id)
    solution_service.write_content(db, t.id, sol.id, sec.id,
                                   "本方案采用云资源池架构，满足要求。", "ai_draft", source="ai")
    return tdr, sol


# =====================================================================
# 模拟输出
# =====================================================================

class TestSimulate:

    def test_simulate_outputs_expected_and_range(self, db):
        t = _make_tenant(db)
        tdr, sol = _make_full(db, t)
        sim = sim_service.simulate_scores(db, t.id, sol.id)
        assert sim.expected_score > 0
        assert sim.score_range_min <= sim.expected_score <= sim.score_range_max
        assert sim.tender_id == tdr.id and sim.solution_id == sol.id
        assert sim.solution_version == sol.current_version
        assert sim.execution_mode == "simulated"

    def test_simulate_with_review_derives_loss_and_risk(self, db):
        t = _make_tenant(db)
        tdr, sol = _make_full(db, t)
        # 生成含 critical 问题的 Review
        rv = review_service.analyze_solution(db, t.id, sol.id)
        sim = sim_service.simulate_scores(db, t.id, sol.id, review_id=rv.id)
        detail = sim_service.simulation_detail(db, sim.id)
        assert isinstance(detail["loss_items"], list)
        assert isinstance(detail["risk_items"], list)
        assert isinstance(detail["improvements"], list)
        # improvements 由 loss 推导
        assert len(detail["improvements"]) == len(detail["loss_items"])

    def test_re_score_does_not_overwrite(self, db):
        """Re-score 生成新记录，不覆盖历史模拟。"""
        t = _make_tenant(db)
        tdr, sol = _make_full(db, t)
        s1 = sim_service.simulate_scores(db, t.id, sol.id)
        s2 = sim_service.re_score(db, t.id, sol.id)
        assert s1.id != s2.id
        assert len(sim_service.list_simulations(db, t.id, sol.id)) == 2

    def test_score_bounds_are_consistent(self, db):
        t = _make_tenant(db)
        tdr, sol = _make_full(db, t)
        sim = sim_service.simulate_scores(db, t.id, sol.id)
        assert sim.score_range_min < sim.score_range_max

    def test_approved_strategy_produces_non_final_before_after_estimate(self, db):
        t = _make_tenant(db)
        tdr, sol = _make_full(db, t)
        items = db.query(BizScoreItem).filter(BizScoreItem.tenant_id == t.id).all()
        for item in items:
            scoring_service.update_score_item(
                db, item.id, target_score=float(item.max_score or 0.0))
        strategy = strategy_service.create_strategy(
            db, t.id, tdr.id, "approved strategy",
            competitive_strategy="differentiation")
        strategy_service.add_strength(
            db, t.id, strategy.id, "technical differentiation",
            score_item_id=items[0].id)
        strategy_service.submit_strategy(
            db, t.id, strategy.id, created_by="author")
        strategy_service.approve_strategy(
            db, t.id, strategy.id, created_by="approver")
        sol.strategy_id = strategy.id
        db.commit()

        sim = sim_service.simulate_scores(db, t.id, sol.id)
        detail = sim_service.simulation_detail(db, sim.id)
        impact = detail["strategy_impact"]
        assert impact["approved_version_no"] == 2
        assert impact["before_score"] == sim.expected_score
        assert impact["after_score"] >= impact["before_score"]
        assert impact["estimated_delta"] > 0
        assert impact["basis"] == "approved_strategy_snapshot"
        assert impact["is_final"] is False

    def test_unapproved_strategy_is_excluded_from_simulation(self, db):
        t = _make_tenant(db)
        tdr, sol = _make_full(db, t)
        strategy = strategy_service.create_strategy(
            db, t.id, tdr.id, "draft strategy", competitive_strategy="aggressive")
        sol.strategy_id = strategy.id
        db.commit()

        sim = sim_service.simulate_scores(db, t.id, sol.id)
        assert sim.strategy_impact is None
        assert sim_service.simulation_detail(db, sim.id)["strategy_impact"] is None

# =====================================================================
# Tenant Isolation & 边界
# =====================================================================

class TestIsolationAndBoundary:

    def test_cross_tenant_simulation_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, sol_a = _make_full(db, ta)
        with pytest.raises(CrossTenantError):
            sim_service.simulate_scores(db, tb.id, sol_a.id)

    def test_cross_tenant_review_rejected(self, db):
        """用 B 租户方案的 Review 配 A 租户的方案 → 拒绝。"""
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, sol_a = _make_full(db, ta)
        _, sol_b = _make_full(db, tb)
        rv_b = review_service.analyze_solution(db, tb.id, sol_b.id)   # B 租户的 review
        with pytest.raises(CrossTenantError):
            sim_service.simulate_scores(db, ta.id, sol_a.id, review_id=rv_b.id)  # review 不属于 A 的方案

    def test_no_task_package(self):
        """【边界】不实现 TASK-021 AI Task Package。"""
        assert not hasattr(sim_service, "TaskPackage")
        assert not hasattr(sim_service, "create_task_package")
        assert not hasattr(sim_service, "task_package")
