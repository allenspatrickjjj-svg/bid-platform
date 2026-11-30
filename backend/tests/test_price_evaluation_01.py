"""PRICE_EVALUATION_01 — 价格评分规则与 Decimal 边界。"""
from decimal import Decimal as D

import pytest

import price_evaluation as pe


def test_lowest_price_ratio_score():
    r = pe.simulate({"max_price": "1000000", "our_price": "900000",
                     "competitors": ["900000", "950000"],
                     "rule": {"method": "lowest", "base_score": "30", "confirmed": True}})
    assert r["base_price"] == "900000.00"
    assert r["score"] == "30.00"
    assert r["is_scenario"] is False


def test_above_lowest_loses_score_proportionally():
    r = pe.simulate({"max_price": "1000000", "our_price": "950000",
                     "competitors": ["900000"], "rule": {"method": "lowest", "base_score": "30"}})
    # 30 × 900000/950000 = 28.4210… → 28.42
    assert r["score"] == "28.42"


def test_deduction_above_base():
    r = pe.simulate({"our_price": "1050000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "lowest",
                              "base_score": "40", "up_per_pct": "1", "down_per_pct": "0.5"}})
    assert r["base_price"] == "1000000.00"
    assert r["deviation_pct"] == "5.0000"
    assert r["score"] == "35.00"


def test_deduction_below_base_uses_down_rate():
    # 用平均值法让基准价高于自身报价，才触发"低于基准"分支
    r = pe.simulate({"our_price": "950000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "average",
                              "base_score": "40", "up_per_pct": "1", "down_per_pct": "0.5"}})
    assert r["base_price"] == "975000.00"
    assert r["deviation_pct"].startswith("-2.564")
    # 40 - 2.5641×0.5 = 38.72
    assert r["score"] == "38.72"


def test_floor_and_cap():
    r = pe.simulate({"our_price": "2000000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "lowest",
                              "base_score": "40", "up_per_pct": "2",
                              "floor": "10", "cap": "40"}})
    assert D(r["score"]) >= D("10")


def test_invalid_price_over_cap_rejected():
    with pytest.raises(pe.PriceRuleError):
        pe.simulate({"max_price": "1000000", "our_price": "1000001",
                     "rule": {"method": "lowest", "base_score": "30"}})


def test_excluded_competitors_listed():
    r = pe.simulate({"max_price": "1000000", "our_price": "900000",
                     "competitors": ["1200000", "0", "950000"],
                     "rule": {"method": "average", "base_score": "30"}})
    assert r["valid_competitors"] == ["950000.00"]
    assert "1200000.00" in r["excluded_competitors"]


def test_no_competitors_marks_scenario():
    r = pe.simulate({"our_price": "900000", "rule": {"method": "lowest", "base_score": "30"}})
    assert r["is_scenario"] is True and r["warnings"]


def test_trimmed_average_drops_extremes():
    base = pe.base_price([D("100"), D("200"), D("300"), D("1000")], "trimmed_average")
    assert base == D("250")   # 去掉 100 与 1000 → (200+300)/2


def test_money_per_point_present_for_deduction():
    r = pe.simulate({"our_price": "1000000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "lowest",
                              "base_score": "40", "up_per_pct": "1", "down_per_pct": "1"}})
    # 基准 100 万，每 1% 扣 1 分 → 每分 1% = 10000 元
    assert r["money_per_point"] == "10000.00"


def test_profit_calculation():
    r = pe.simulate({"our_price": "900000", "cost": "700000",
                     "competitors": ["900000"], "rule": {"method": "lowest", "base_score": "30"}})
    assert r["profit"] == "200000.00"
    assert r["profit_pct"] == "22.2222"


def test_segmented_deduction_uses_actual_band():
    # 0~5% 每 1% 扣 1 分；5~10% 每 1% 扣 2 分；偏差 7% → 5×1 + 2×2 = 9 分
    r = pe.simulate({"our_price": "1070000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "lowest",
                              "base_score": "40",
                              "segments": [{"upto_pct": 5, "per_pct": 1},
                                           {"upto_pct": 10, "per_pct": 2}]}})
    assert r["deviation_pct"] == "7.0000"
    assert r["score"] == "31.00"      # 40 - 9
    assert r["segmented"] is True
    # 当前段每 1% = 2 分 → 每分金额 = 基准价×1%/2
    assert r["money_per_point"] == "5000.00"


def test_unconfirmed_rule_marks_scenario():
    r = pe.simulate({"our_price": "900000", "competitors": ["900000"],
                     "rule": {"method": "lowest", "base_score": "30"}})
    assert r["rule_confirmed"] is False
    assert r["is_scenario"] is True
    assert any("尚未人工确认" in w for w in r["warnings"])


def test_confirmed_rule_not_scenario_when_competitors_known():
    r = pe.simulate({"our_price": "900000", "competitors": ["900000"],
                     "rule": {"method": "lowest", "base_score": "30", "confirmed": True}})
    assert r["is_scenario"] is False and r["warnings"] == []


def test_money_per_point_not_applicable_without_coefficient():
    r = pe.simulate({"our_price": "900000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "average",
                              "base_score": "30", "up_per_pct": "0", "down_per_pct": "0"}})
    assert r["money_per_point"] is None
    assert "无法唯一求解" in (r.get("money_per_point_note") or "")


def test_ratio_method_money_per_point_is_local_not_fixed():
    # 报价高于基准才产生有效斜率（低于基准会被满分上限截断）
    r1 = pe.simulate({"our_price": "900000", "competitors": ["800000"],
                      "rule": {"method": "lowest", "base_score": "30", "confirmed": True}})
    r2 = pe.simulate({"our_price": "1800000", "competitors": ["800000"],
                      "rule": {"method": "lowest", "base_score": "30", "confirmed": True}})
    assert r1["money_per_point"] != r2["money_per_point"]
    assert "非线性" in (r1.get("money_per_point_note") or "")


def test_segments_extrapolate_beyond_last_band():
    # 12.5% 超出最后一段(10%)：5×1 + 5×2 + 2.5×2 = 20 → 22.5-20 = 2.50
    r = pe.simulate({"our_price": "900000", "competitors": ["800000"],
                     "rule": {"method": "deduction", "base_method": "lowest",
                              "base_score": "22.5", "confirmed": True,
                              "segments": [{"upto_pct": 5, "per_pct": 1},
                                           {"upto_pct": 10, "per_pct": 2}]}})
    assert r["deviation_pct"] == "12.5000"
    assert r["score"] == "2.50"


def test_bonus_below_base_adds_points():
    # 低于基准 5%，每 1% 加 0.5 分 → 25 + 2.5 = 27.5
    r = pe.simulate({"our_price": "950000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "average",
                              "base_score": "25", "up_per_pct": "1",
                              "down_bonus_per_pct": "0.5", "max_bonus": "3",
                              "confirmed": True}})
    # 基准 = (950000+1000000)/2 = 975000；偏离 -2.5641%；加 1.2821 → 26.28
    assert r["deviation_pct"] == "-2.5641"
    assert r["score"] == "26.28"
    assert r["bonus_rule"]["max_bonus"] == "3.00"


def test_bonus_capped_by_max_bonus():
    # 基准 950000；偏离 -5.2632%；理论加 2.6316（未触顶）→ 27.63
    r = pe.simulate({"our_price": "900000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "average",
                              "base_score": "25", "up_per_pct": "1",
                              "down_bonus_per_pct": "0.5", "max_bonus": "3",
                              "confirmed": True}})
    assert r["score"] == "27.63"

    # 触顶：平均法基准 1,050,000，偏离 -14.29% → 理论 +7.14，封顶 3 → 28.00
    r2 = pe.simulate({"our_price": "900000", "competitors": ["1200000"],
                      "rule": {"method": "deduction", "base_method": "average",
                               "base_score": "25", "up_per_pct": "1",
                               "down_bonus_per_pct": "0.5", "max_bonus": "3",
                               "confirmed": True}})
    assert r2["base_price"] == "1050000.00"
    assert r2["score"] == "28.00"


def test_bonus_not_applied_above_base():
    r = pe.simulate({"our_price": "1050000", "competitors": ["1000000"],
                     "rule": {"method": "deduction", "base_method": "average",
                              "base_score": "25", "up_per_pct": "1",
                              "down_bonus_per_pct": "0.5", "max_bonus": "3",
                              "confirmed": True}})
    # 基准 1,025,000；偏离 +2.439% → 25 - 2.44 = 22.56
    assert r["score"] == "22.56"


def test_dual_segment_tables_choose_by_direction():
    rule = {"method": "deduction", "base_method": "average", "base_score": "30",
            "confirmed": True,
            "segments_above": [{"upto_pct": 5, "per_pct": 2}],
            "segments_below": [{"upto_pct": 5, "per_pct": 0.5}]}
    # 基准 1,025,000，高于 2.439% → above 表 2/% → 30-4.88=25.12
    up = pe.simulate({"our_price": "1050000", "competitors": ["1000000"], "rule": rule})
    assert up["score"] == "25.12"
    assert up["segments_side"] == "above"

    # 基准 975,000，低于 2.5641% → below 表 0.5/% → 30-1.28=28.72
    down = pe.simulate({"our_price": "950000", "competitors": ["1000000"], "rule": rule})
    assert down["score"] == "28.72"
    assert down["segments_side"] == "below"


def test_dual_tables_fall_back_to_generic_segments():
    rule = {"method": "deduction", "base_method": "average", "base_score": "30",
            "confirmed": True, "segments": [{"upto_pct": 5, "per_pct": 1}]}
    r = pe.simulate({"our_price": "1050000", "competitors": ["1000000"], "rule": rule})
    # 基准 1,025,000，高于 2.439% → 通用表 1/% → 30-2.44=27.56
    assert r["score"] == "27.56"
    assert r["segments_side"] == "both"


def test_bonus_combines_with_below_segments_negative_rates():
    # segments_below 用负值表示加分：每 1% 加 0.5 分；上限 1 分
    rule = {"method": "deduction", "base_method": "average", "base_score": "25",
            "up_per_pct": "1", "down_bonus_per_pct": "0.5", "max_bonus": "1",
            "segments_above": [{"upto_pct": 5, "per_pct": 2}],
            "segments_below": [{"upto_pct": 5, "per_pct": -0.5}],
            "confirmed": True}
    # 基准 950000，我方 900000 → -5.2632% → 理论加 2.63，封顶 1 → 26.00
    r = pe.simulate({"our_price": "900000", "competitors": ["1000000"], "rule": rule})
    assert r["base_price"] == "950000.00"
    assert r["score"] == "26.00"


def test_bonus_with_segments_still_deducts_when_net_negative():
    # 低于基准且分段为正值（扣分）时，不应被当成加分
    rule = {"method": "deduction", "base_method": "average", "base_score": "25",
            "down_bonus_per_pct": "0.5", "max_bonus": "3", "confirmed": True,
            "segments_below": [{"upto_pct": 5, "per_pct": 1}]}
    r = pe.simulate({"our_price": "900000", "competitors": ["1000000"], "rule": rule})
    # 基准 950000，-5.2632% → 扣 5.26 → 19.74（加分不应叠加）
    assert r["score"] == "19.74"
