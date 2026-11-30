"""PRICE_EVALUATION_01 — 价格评分规则与 Decimal 边界。"""
from decimal import Decimal as D

import pytest

import price_evaluation as pe


def test_lowest_price_ratio_score():
    r = pe.simulate({"max_price": "1000000", "our_price": "900000",
                     "competitors": ["900000", "950000"],
                     "rule": {"method": "lowest", "base_score": "30"}})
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
