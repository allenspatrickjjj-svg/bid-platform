"""TASK-015 — Scoring System 测试：ScoreCard / ScoreItem / Evidence / Weight / 加权计算 + 隔离。

覆盖：
- ScoreCard 创建（关联 Tender，跨租户绑定拒绝）。
- ScoreItem 添加（含 Weight，关联 Requirement，跨租户绑定拒绝）。
- 权重校验（>1.0 拒绝）。
- 加权得分计算。
- Evidence 添加/列表。
- Tenant Isolation：跨租户访问拒绝。
- 边界：不实现 Strategy（TASK-016）。

服务层测试用独立内存 SQLite（不污染真实库）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import scoring as scoring_service
from tender import CrossTenantError
from scoring import WeightError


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


def _make_tender(db, t, title="某智慧城市项目招标"):
    return tender_service.create_tender(db, t.id, title)


def _make_card(db, t, name="技术评分卡"):
    tdr = _make_tender(db, t)
    return scoring_service.create_score_card(db, t.id, tdr.id, name)


# =====================================================================
# ScoreCard
# =====================================================================

class TestScoreCard:

    def test_create_score_card(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        c = scoring_service.create_score_card(db, t.id, tdr.id, "技术评分卡")
        assert c.tenant_id == t.id and c.tender_id == tdr.id

    def test_cross_tenant_tender_binding_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = _make_tender(db, ta, "招标A")
        with pytest.raises(CrossTenantError):
            scoring_service.create_score_card(db, tb.id, tdr_a.id, "卡")


# =====================================================================
# ScoreItem & Weight
# =====================================================================

class TestScoreItem:

    def test_add_score_item_with_weight(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        r = tender_service.add_requirement(db, t.id, tdr.id, "云资源池", content="≥1200核")
        card = scoring_service.create_score_card(db, t.id, tdr.id, "卡")
        item = scoring_service.add_score_item(db, t.id, card.id, "技术方案",
                                              weight=0.3, max_score=15,
                                              requirement_id=r.id)
        assert item.weight == 0.3 and item.requirement_id == r.id

    def test_invalid_weight_rejected(self, db):
        t = _make_tenant(db)
        card = _make_card(db, t)
        with pytest.raises(WeightError):
            scoring_service.add_score_item(db, t.id, card.id, "项", weight=1.5)

    def test_validate_weights_sum(self, db):
        t = _make_tenant(db)
        card = _make_card(db, t)
        scoring_service.add_score_item(db, t.id, card.id, "A", weight=0.6)
        scoring_service.add_score_item(db, t.id, card.id, "B", weight=0.4)
        scoring_service.validate_weights(scoring_service.list_score_items(db, t.id, card.id))
        # 超重拒绝
        card2 = _make_card(db, t)
        scoring_service.add_score_item(db, t.id, card2.id, "A", weight=0.8)
        scoring_service.add_score_item(db, t.id, card2.id, "B", weight=0.4)
        with pytest.raises(WeightError):
            scoring_service.validate_weights(scoring_service.list_score_items(db, t.id, card2.id))

    def test_cross_tenant_requirement_binding_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = _make_tender(db, ta, "A")
        r_a = tender_service.add_requirement(db, ta.id, tdr_a.id, "要求")
        card_b = scoring_service.create_score_card(db, tb.id,
                                                   _make_tender(db, tb).id, "卡B")
        with pytest.raises(CrossTenantError):
            scoring_service.add_score_item(db, tb.id, card_b.id, "项",
                                           requirement_id=r_a.id)


# =====================================================================
# Weighted Score 计算
# =====================================================================

class TestWeightedScore:

    def test_weighted_total(self, db):
        t = _make_tenant(db)
        card = _make_card(db, t)
        i1 = scoring_service.add_score_item(db, t.id, card.id, "技术", weight=0.6)
        i2 = scoring_service.add_score_item(db, t.id, card.id, "商务", weight=0.4)
        scoring_service.update_score_item(db, i1.id, current_score=8.0)
        scoring_service.update_score_item(db, i2.id, current_score=5.0)
        # 加权总分 = 8*0.6 + 5*0.4 = 4.8 + 2.0 = 6.8
        result = scoring_service.card_weighted_total(db, card.id)
        assert result["weighted_total"] == 6.8
        # 更新 current_score 后重算
        scoring_service.update_score_item(db, i1.id, current_score=9.0)
        result2 = scoring_service.card_weighted_total(db, card.id)
        assert result2["weighted_total"] == round(9.0 * 0.6 + 5.0 * 0.4, 4)


# =====================================================================
# Evidence（证明材料）
# =====================================================================

class TestEvidence:

    def test_add_and_list_evidence(self, db):
        t = _make_tenant(db)
        card = _make_card(db, t)
        item = scoring_service.add_score_item(db, t.id, card.id, "技术方案", weight=0.5)
        e = scoring_service.add_evidence(db, t.id, item.id, "检测报告", content="...")
        assert e.score_item_id == item.id
        assert len(scoring_service.list_evidences(db, t.id, item.id)) == 1


# =====================================================================
# Tenant Isolation & 边界
# =====================================================================

class TestIsolationAndBoundary:

    def test_cross_tenant_card_access_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        card_a = _make_card(db, ta, "卡A")
        with pytest.raises(CrossTenantError):
            scoring_service.add_score_item(db, tb.id, card_a.id, "项")

    def test_no_strategy_domain(self):
        assert not hasattr(scoring_service, "create_strategy")
        assert not hasattr(scoring_service, "Strategy")
