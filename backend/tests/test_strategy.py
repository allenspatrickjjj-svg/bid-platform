"""TASK-016 — Tender Strategy 测试：Opportunity/Risk/Strength/Weakness + Strategy + 衔接 + 边界。

覆盖：
- TenderStrategy 创建（关联 Tender，含 competitive_strategy，跨租户绑定拒绝）。
- SWOT 要素（Opportunity/Risk/Strength/Weakness）添加与 get_strategy_swot 聚合。
- 承接 TASK-013/014/015：策略关联 Tender；SWOT 要素关联 BizScoreItem。
- Tenant Isolation：跨租户拒绝。
- 边界：不实现 TASK-017 Solution Workspace（无 Solution/Chapter/Section/AI Draft）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import scoring as scoring_service
import strategy as strategy_service
from tender import CrossTenantError
from strategy import StrategyError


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


def _make_strategy(db, t, name="策略A"):
    tdr = _make_tender(db, t)
    return strategy_service.create_strategy(db, t.id, tdr.id, name)


# =====================================================================
# TenderStrategy
# =====================================================================

class TestTenderStrategy:

    def test_create_strategy(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        s = strategy_service.create_strategy(db, t.id, tdr.id, "综合策略",
                                             competitive_strategy="balanced")
        assert s.tenant_id == t.id and s.tender_id == tdr.id
        assert s.competitive_strategy == "balanced"

    def test_invalid_competitive_strategy_rejected(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        with pytest.raises(StrategyError):
            strategy_service.create_strategy(db, t.id, tdr.id, "策略",
                                             competitive_strategy="bogus")

    def test_cross_tenant_tender_binding_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = _make_tender(db, ta, "招标A")
        with pytest.raises(CrossTenantError):
            strategy_service.create_strategy(db, tb.id, tdr_a.id, "策略")


# =====================================================================
# SWOT 要素
# =====================================================================

class TestSwot:

    def test_add_all_swot_and_aggregate(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        strategy_service.add_opportunity(db, t.id, s.id, "市场机会")
        strategy_service.add_risk(db, t.id, s.id, "竞争激烈", level="high", mitigation="差异化")
        strategy_service.add_strength(db, t.id, s.id, "技术领先")
        strategy_service.add_weakness(db, t.id, s.id, "品牌弱")
        swot = strategy_service.get_strategy_swot(db, t.id, s.id)
        assert len(swot["opportunities"]) == 1
        assert len(swot["risks"]) == 1 and swot["risks"][0]["level"] == "high"
        assert len(swot["strengths"]) == 1
        assert len(swot["weaknesses"]) == 1

    def test_invalid_risk_level_rejected(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        with pytest.raises(StrategyError):
            strategy_service.add_risk(db, t.id, s.id, "风险", level="extreme")


# =====================================================================
# 承接 TASK-013/014/015（Tender + ScoreItem）
# =====================================================================

class TestIntegration:

    def test_swot_links_to_score_item(self, db):
        """SWOT 要素可关联 TASK-015 的评分项（BizScoreItem），承接评分系统。"""
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        card = scoring_service.create_score_card(db, t.id, tdr.id, "技术卡")
        item = scoring_service.add_score_item(db, t.id, card.id, "技术方案", weight=0.5)
        s = strategy_service.create_strategy(db, t.id, tdr.id, "策略")
        opp = strategy_service.add_opportunity(db, t.id, s.id, "技术方案有亮点",
                                               score_item_id=item.id)
        assert opp.score_item_id == item.id

    def test_cross_tenant_score_item_binding_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = _make_tender(db, ta, "A")
        card_a = scoring_service.create_score_card(db, ta.id, tdr_a.id, "卡A")
        item_a = scoring_service.add_score_item(db, ta.id, card_a.id, "技术", weight=0.5)
        s_b = strategy_service.create_strategy(db, tb.id, _make_tender(db, tb).id, "策略B")
        with pytest.raises(CrossTenantError):
            strategy_service.add_opportunity(db, tb.id, s_b.id, "机会", score_item_id=item_a.id)


# =====================================================================
# Phase 12.2 — Strategy Provenance（来源追溯）
# =====================================================================

class TestProvenance:
    """source_type / source_ref / created_by 三字段（五表共用语义）。"""

    def test_default_source_type_is_human(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        assert s.source_type == "human"
        assert s.source_ref == "" and s.created_by == ""

    def test_create_strategy_with_full_provenance(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        s = strategy_service.create_strategy(
            db, t.id, tdr.id, "评分驱动策略",
            source_type="tender_analysis", source_ref="招标文件 3.2 节",
            created_by="user-42")
        assert s.source_type == "tender_analysis"
        assert s.source_ref == "招标文件 3.2 节"
        assert s.created_by == "user-42"

    def test_empty_source_type_falls_back_to_human(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        s = strategy_service.create_strategy(db, t.id, tdr.id, "策略",
                                             source_type="  ")
        assert s.source_type == "human"

    def test_invalid_source_type_create_rejected(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        with pytest.raises(StrategyError):
            strategy_service.create_strategy(db, t.id, tdr.id, "策略",
                                             source_type="bogus")

    def test_swot_accepts_all_source_types(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        for st in sorted(strategy_service.SOURCE_TYPES):
            o = strategy_service.add_opportunity(db, t.id, s.id, f"机会-{st}",
                                                 source_type=st)
            assert o.source_type == st

    def test_swot_invalid_source_type_rejected(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        for add in (strategy_service.add_opportunity, strategy_service.add_risk,
                    strategy_service.add_strength, strategy_service.add_weakness):
            with pytest.raises(StrategyError):
                add(db, t.id, s.id, "内容", source_type="bogus")

    def test_swot_default_and_provenance_fields_persisted(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        r = strategy_service.add_risk(db, t.id, s.id, "默认来源")
        assert r.source_type == "human"
        w = strategy_service.add_weakness(db, t.id, s.id, "带来源",
                                          source_type="knowledge",
                                          source_ref="KB/案例库/2025",
                                          created_by="user-7")
        assert w.source_type == "knowledge"
        assert w.source_ref == "KB/案例库/2025"
        assert w.created_by == "user-7"

    def test_provenance_in_swot_serialization(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        strategy_service.add_strength(db, t.id, s.id, "自有资质",
                                      source_type="capability",
                                      source_ref="企业能力库/资质证书",
                                      created_by="user-1")
        swot = strategy_service.get_strategy_swot(db, t.id, s.id)
        item = swot["strengths"][0]
        assert item["source_type"] == "capability"
        assert item["source_ref"] == "企业能力库/资质证书"
        assert item["created_by"] == "user-1"

    def test_provenance_cross_tenant_still_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        s_a = _make_strategy(db, ta, "策略A")
        with pytest.raises(CrossTenantError):
            strategy_service.add_opportunity(db, tb.id, s_a.id, "机会",
                                             source_type="score_item")


# =====================================================================
# Phase 12.3 — Score-driven Strategy（评分驱动策略）
# =====================================================================

def _make_scored_items(db, tenant, tender, card):
    """四类样本：高权重失分 / 低权重失分 / 高权重达标 / 低权重达标。"""
    specs = [("技术方案", 0.30, 10.0, 8.0), ("售后服务", 0.10, 10.0, 6.0),
             ("业绩案例", 0.40, 10.0, 10.0), ("本地化", 0.05, 5.0, 5.0)]
    items = []
    for name, weight, maxs, cur in specs:
        it = scoring_service.add_score_item(db, tenant.id, card.id, name,
                                            weight=weight, max_score=maxs,
                                            target_score=maxs)
        scoring_service.update_score_item(db, it.id, current_score=cur)
        items.append(it)
    return items


class TestScoreDrivenStrategy:

    def test_generate_swot_classifies_all_four_types(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        card = scoring_service.create_score_card(db, t.id, tdr.id, "技术卡")
        _make_scored_items(db, t, tdr, card)
        s = strategy_service.create_strategy(db, t.id, tdr.id, "评分驱动策略")
        res = strategy_service.generate_swot_from_score_card(
            db, t.id, s.id, card.id, created_by="user-1")
        assert res["created_count"] == 4
        assert res["total_items"] == 4
        assert all(len(v) == 1 for v in res["created"].values())
        swot = strategy_service.get_strategy_swot(db, t.id, s.id)
        # 分类方向：高权重失分 → 风险；低权重失分 → 劣势；高权重达标 → 优势；低权重达标 → 机会
        assert "失分风险" in swot["risks"][0]["content"]
        assert "短板" in swot["weaknesses"][0]["content"]
        assert "高权重优势" in swot["strengths"][0]["content"]
        assert "可争取项" in swot["opportunities"][0]["content"]

    def test_generated_items_carry_score_item_and_provenance(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        card = scoring_service.create_score_card(db, t.id, tdr.id, "技术卡")
        items = _make_scored_items(db, t, tdr, card)
        s = strategy_service.create_strategy(db, t.id, tdr.id, "策略")
        strategy_service.generate_swot_from_score_card(db, t.id, s.id, card.id)
        swot = strategy_service.get_strategy_swot(db, t.id, s.id)
        linked = {row["score_item_id"] for grp in swot.values() if isinstance(grp, list)
                  for row in grp}
        assert linked == {it.id for it in items}   # 12.1 判定的「生产恒 NULL」已接通
        for grp in swot.values():
            if isinstance(grp, list):
                for row in grp:
                    assert row["source_type"] == "score_item"
                    assert row["source_ref"].startswith("评分项#")

    def test_generate_is_idempotent(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        card = scoring_service.create_score_card(db, t.id, tdr.id, "技术卡")
        _make_scored_items(db, t, tdr, card)
        s = strategy_service.create_strategy(db, t.id, tdr.id, "策略")
        first = strategy_service.generate_swot_from_score_card(db, t.id, s.id, card.id)
        second = strategy_service.generate_swot_from_score_card(db, t.id, s.id, card.id)
        assert first["created_count"] == 4
        assert second["created_count"] == 0
        assert second["skipped_existing"] == 4

    def test_risk_level_by_gap_magnitude(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        card = scoring_service.create_score_card(db, t.id, tdr.id, "卡")
        for name, cur in (("大幅失分", 5.0), ("中幅失分", 9.0), ("小幅失分", 9.8)):
            it = scoring_service.add_score_item(db, t.id, card.id, name, weight=0.3,
                                                max_score=10.0, target_score=10.0)
            scoring_service.update_score_item(db, it.id, current_score=cur)
        s = strategy_service.create_strategy(db, t.id, tdr.id, "策略")
        strategy_service.generate_swot_from_score_card(db, t.id, s.id, card.id)
        levels = {r["content"].split("：")[1].split("（")[0]: r["level"]
                  for r in strategy_service.get_strategy_swot(db, t.id, s.id)["risks"]}
        assert levels["大幅失分"] == "high"
        assert levels["中幅失分"] == "medium"
        assert levels["小幅失分"] == "low"

    def test_weight_threshold_respected(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        card = scoring_service.create_score_card(db, t.id, tdr.id, "卡")
        _make_scored_items(db, t, tdr, card)
        s = strategy_service.create_strategy(db, t.id, tdr.id, "策略")
        res = strategy_service.generate_swot_from_score_card(db, t.id, s.id, card.id,
                                                             weight_threshold=0.5)
        assert res["created"]["risks"] == [] and res["created"]["strengths"] == []
        assert len(res["created"]["weaknesses"]) == 2
        assert len(res["created"]["opportunities"]) == 2

    def test_cross_tenant_score_card_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = _make_tender(db, ta, "A")
        card_a = scoring_service.create_score_card(db, ta.id, tdr_a.id, "卡A")
        s_b = strategy_service.create_strategy(db, tb.id, _make_tender(db, tb).id, "策略B")
        with pytest.raises(CrossTenantError):
            strategy_service.generate_swot_from_score_card(db, tb.id, s_b.id, card_a.id)

    def test_cross_tenant_strategy_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = _make_tender(db, ta, "A")
        card_a = scoring_service.create_score_card(db, ta.id, tdr_a.id, "卡A")
        s_a = strategy_service.create_strategy(db, ta.id, tdr_a.id, "策略A")
        with pytest.raises(CrossTenantError):
            strategy_service.generate_swot_from_score_card(db, tb.id, s_a.id, card_a.id)


# =====================================================================
# Phase 12.5a — 策略状态流转与版本快照（Human Approval）
# =====================================================================

class TestStrategyApproval:

    def test_submit_then_approve_creates_versions(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        strategy_service.add_strength(db, t.id, s.id, "技术领先")
        assert s.status == "draft"

        submitted = strategy_service.submit_strategy(db, t.id, s.id,
                                                     note="提交评审", created_by="user-1")
        assert submitted.status == "submitted"
        versions = strategy_service.list_strategy_versions(db, t.id, s.id)
        assert len(versions) == 1 and versions[0].status == "submitted"
        assert versions[0].version_no == 1

        approved = strategy_service.approve_strategy(db, t.id, s.id,
                                                     note="人工批准", created_by="boss-1")
        assert approved.status == "approved"
        versions = strategy_service.list_strategy_versions(db, t.id, s.id)
        assert [v.version_no for v in versions] == [1, 2]
        assert versions[-1].status == "approved" and versions[-1].created_by == "boss-1"

    def test_version_snapshot_contains_strategy_and_swot(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t, "快照策略")
        strategy_service.add_risk(db, t.id, s.id, "工期紧张", level="high")
        strategy_service.submit_strategy(db, t.id, s.id, created_by="user-1")
        payload = __import__("json").loads(
            strategy_service.list_strategy_versions(db, t.id, s.id)[0].payload_json)
        assert payload["name"] == "快照策略"
        assert payload["competitive_strategy"] == "balanced"
        assert len(payload["swot"]["risks"]) == 1

    def test_approve_without_operator_rejected(self, db):
        """红线：AI 推荐 ≠ 已批准策略；批准必须携带人类操作者。"""
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        strategy_service.submit_strategy(db, t.id, s.id, created_by="user-1")
        with pytest.raises(StrategyError):
            strategy_service.approve_strategy(db, t.id, s.id, created_by="")

    def test_illegal_transitions_rejected(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        with pytest.raises(StrategyError):        # draft 不能直接批准
            strategy_service.approve_strategy(db, t.id, s.id, created_by="boss")
        strategy_service.submit_strategy(db, t.id, s.id, created_by="user-1")
        with pytest.raises(StrategyError):        # submitted 不能再次提交
            strategy_service.submit_strategy(db, t.id, s.id, created_by="user-1")

    def test_reject_then_resubmit_flow(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        strategy_service.submit_strategy(db, t.id, s.id, created_by="user-1")
        rejected = strategy_service.reject_strategy(db, t.id, s.id,
                                                    reason="风险论证不足",
                                                    created_by="boss-1")
        assert rejected.status == "rejected"
        strategy_service.submit_strategy(db, t.id, s.id, note="修订后再提",
                                         created_by="user-1")
        assert s.status == "submitted"
        assert len(strategy_service.list_strategy_versions(db, t.id, s.id)) == 3

    def test_approved_is_terminal(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        strategy_service.submit_strategy(db, t.id, s.id, created_by="user-1")
        strategy_service.approve_strategy(db, t.id, s.id, created_by="boss-1")
        with pytest.raises(StrategyError):        # 已批准为终态
            strategy_service.submit_strategy(db, t.id, s.id, created_by="user-1")

    def test_latest_approved_version_fail_closed(self, db):
        t = _make_tenant(db)
        s = _make_strategy(db, t)
        assert strategy_service.latest_approved_version(db, t.id, s.id) is None
        strategy_service.submit_strategy(db, t.id, s.id, created_by="user-1")
        assert strategy_service.latest_approved_version(db, t.id, s.id) is None  # 仅提交≠批准
        strategy_service.approve_strategy(db, t.id, s.id, created_by="boss-1")
        v = strategy_service.latest_approved_version(db, t.id, s.id)
        assert v is not None and v.status == "approved"

    def test_cross_tenant_approval_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        s_a = _make_strategy(db, ta, "策略A")
        strategy_service.submit_strategy(db, ta.id, s_a.id, created_by="user-1")
        with pytest.raises(CrossTenantError):
            strategy_service.approve_strategy(db, tb.id, s_a.id, created_by="boss")


# =====================================================================
# Tenant Isolation & 边界
# =====================================================================

class TestIsolationAndBoundary:

    def test_cross_tenant_strategy_access_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        s_a = _make_strategy(db, ta, "策略A")
        with pytest.raises(CrossTenantError):
            strategy_service.add_opportunity(db, tb.id, s_a.id, "机会")

    def test_no_solution_workspace(self):
        """【边界】不提前侵入 TASK-017 Solution Workspace。"""
        assert not hasattr(strategy_service, "Solution")
        assert not hasattr(strategy_service, "Chapter")
        assert not hasattr(strategy_service, "Section")
        assert not hasattr(strategy_service, "RequirementMapping")
        assert not hasattr(strategy_service, "create_solution")
