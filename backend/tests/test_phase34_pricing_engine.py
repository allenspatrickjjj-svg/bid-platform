"""Phase 34.2 — 确定性定价引擎测试（纯函数，无 DB）。

覆盖冻结增补：
- D1：tax_mode ∈ UNSET/EXCLUSIVE/INCLUSIVE/EXEMPT；UNSET → 锁定拒绝（SILENT_TAX_DEFAULT=0）
- D2：Decimal + ROUND_HALF_UP，服务端权威算术
- D3：内部预算/最低毛利/异常价 = warning；招标强制限价 = lock blocker
"""
from decimal import Decimal

import pytest

import pricing_service as ps


def _version(**kw):
    base = {
        "currency": "CNY",
        "tax_mode": "EXCLUSIVE",
        "default_tax_rate": 0,
        "ceiling_source": "NONE",
        "ceiling_amount": None,
        "min_margin_pct": None,
    }
    base.update(kw)
    return base


def _item(**kw):
    base = {
        "name": "服务器",
        "quantity": "10",
        "unit": "台",
        "unit_cost": "20000",
        "pricing_mode": "MANUAL",
        "unit_bid_price": "26000",
        "discount_rate": 0,
        "discount_amount": 0,
    }
    base.update(kw)
    return base


# ------------------------------------------------------------------ D2 确定性

class TestDeterministicDecimal:

    def test_half_up_rounding(self):
        assert ps.money(Decimal("0.005")) == Decimal("0.01")
        assert ps.money(Decimal("0.004")) == Decimal("0.00")
        assert ps.money(Decimal("2.345")) == Decimal("2.35")

    def test_float_input_has_no_binary_error(self):
        # 0.1 + 0.2 在 float 下为 0.30000000000000004；Decimal(str(...)) 应为 0.30
        assert ps.money(ps.dec(0.1) + ps.dec(0.2)) == Decimal("0.30")

    def test_same_input_same_digest(self):
        v = _version()
        items = [_item(), _item(name="许可", quantity="5", unit_cost="1000", unit_bid_price="1500")]
        r1 = ps.calculate(v, items)
        r2 = ps.calculate(v, items)
        assert r1["digest"] == r2["digest"]
        assert r1["totals"] == r2["totals"]

    def test_digest_changes_when_input_changes(self):
        v = _version()
        r1 = ps.calculate(v, [_item()])
        r2 = ps.calculate(v, [_item(quantity="11")])
        assert r1["digest"] != r2["digest"]

    def test_totals_are_sum_of_rounded_lines(self):
        v = _version()
        res = ps.calculate(v, [
            _item(name="A", quantity="3", unit_cost="10.005", unit_bid_price="15.555"),
            _item(name="B", quantity="2", unit_cost="20", unit_bid_price="30"),
        ])
        assert res["totals"]["total_cost_excl_tax"] == Decimal("70.02")
        assert res["totals"]["total_excl_tax"] == Decimal("106.67")
        assert res["totals"]["gross_profit"] == Decimal("36.65")
        assert res["totals"]["margin_pct"] == Decimal("34.36")

    def test_margin_and_markup_are_distinct(self):
        v = _version()
        res = ps.calculate(v, [_item(quantity="1", unit_cost="80", unit_bid_price="100")])
        # margin on price = 20/100 = 20%；markup on cost = 20/80 = 25%
        assert res["totals"]["margin_pct"] == Decimal("20.00")
        assert res["totals"]["markup_pct"] == Decimal("25.00")


# ------------------------------------------------------------------ D1 税

class TestTaxModes:

    def test_exclusive_pass(self):
        v = _version(tax_mode="EXCLUSIVE", default_tax_rate="13")
        res = ps.calculate(v, [_item(quantity="1", unit_cost="100", unit_bid_price="200")])
        assert res["totals"]["total_excl_tax"] == Decimal("200.00")
        assert res["totals"]["total_tax_amount"] == Decimal("26.00")
        assert res["totals"]["total_incl_tax"] == Decimal("226.00")

    def test_inclusive_pass(self):
        v = _version(tax_mode="INCLUSIVE", default_tax_rate="13")
        res = ps.calculate(v, [_item(quantity="1", unit_cost="100", unit_bid_price="226")])
        assert res["totals"]["total_incl_tax"] == Decimal("226.00")
        # 含税 226 / 1.13 = 200（四舍五入到分）
        assert res["totals"]["total_excl_tax"] == Decimal("200.00")
        assert res["totals"]["total_tax_amount"] == Decimal("26.00")

    def test_exempt_pass(self):
        v = _version(tax_mode="EXEMPT", default_tax_rate="13")
        res = ps.calculate(v, [_item(quantity="1", unit_cost="100", unit_bid_price="200")])
        assert res["totals"]["total_tax_amount"] == Decimal("0.00")
        assert res["totals"]["total_incl_tax"] == Decimal("200.00")
        assert res["lines"][0]["tax_rate"] is None

    def test_unset_calculates_without_tax(self):
        # UNSET **允许**草稿计算，但不产生税额（不静默假定税率）
        v = _version(tax_mode="UNSET")
        res = ps.calculate(v, [_item(quantity="1", unit_cost="100", unit_bid_price="200")])
        assert res["totals"]["total_tax_amount"] == Decimal("0.00")
        assert res["lines"][0]["tax_rate"] is None

    def test_unset_lock_denied(self):
        v = _version(tax_mode="UNSET")
        res = ps.calculate(v, [_item()])
        with pytest.raises(ps.PricingValidationError, match="tax_mode"):
            ps.validate_for_lock(v, res)

    def test_no_silent_tax_default(self):
        """UNSET 时即使版本带 default_tax_rate 也不得计税（SILENT_TAX_DEFAULT=0）。"""
        v = _version(tax_mode="UNSET", default_tax_rate="13")
        res = ps.calculate(v, [_item(quantity="1", unit_cost="100", unit_bid_price="200")])
        assert res["totals"]["total_tax_amount"] == Decimal("0.00")
        assert res["totals"]["total_incl_tax"] == Decimal("200.00")

    def test_item_rate_overrides_version_default(self):
        v = _version(tax_mode="EXCLUSIVE", default_tax_rate="13")
        res = ps.calculate(v, [_item(quantity="1", unit_cost="100", unit_bid_price="200", tax_rate="6")])
        assert res["totals"]["total_tax_amount"] == Decimal("12.00")

    @pytest.mark.parametrize("mode", ["EXCLUSIVE", "INCLUSIVE", "EXEMPT"])
    def test_lock_allowed_for_explicit_modes(self, mode):
        v = _version(tax_mode=mode)
        res = ps.calculate(v, [_item()])
        ps.validate_for_lock(v, res)  # 不抛异常


# ------------------------------------------------------------------ D3 告警 / 阻断

class TestCeilingSemantics:

    def test_internal_budget_is_warning_only(self):
        v = _version(ceiling_source="INTERNAL_BUDGET", ceiling_amount="100000")
        res = ps.calculate(v, [_item()])   # 26 万 > 10 万
        codes = {w["code"]: w for w in res["warnings"]}
        assert "CEILING_EXCEEDED" in codes
        assert codes["CEILING_EXCEEDED"]["severity"] == "warning"
        assert ps.blockers(res["warnings"]) == []
        ps.validate_for_lock(v, res)      # 内部预算超限不阻断锁定

    def test_min_margin_is_warning_only(self):
        v = _version(min_margin_pct="50")
        res = ps.calculate(v, [_item(quantity="1", unit_cost="90", unit_bid_price="100")])
        codes = {w["code"]: w for w in res["warnings"]}
        assert "MIN_MARGIN_BREACH" in codes
        assert codes["MIN_MARGIN_BREACH"]["severity"] == "warning"
        ps.validate_for_lock(v, res)      # 内部最低毛利不阻断锁定

    def test_tender_mandatory_ceiling_blocks_lock(self):
        v = _version(ceiling_source="TENDER_MANDATORY", ceiling_amount="100000")
        res = ps.calculate(v, [_item()])
        codes = {w["code"]: w for w in res["warnings"]}
        assert codes["CEILING_EXCEEDED"]["severity"] == "blocker"
        with pytest.raises(ps.PricingValidationError, match="阻断级告警"):
            ps.validate_for_lock(v, res)

    def test_tender_mandatory_ceiling_within_limit_passes(self):
        v = _version(ceiling_source="TENDER_MANDATORY", ceiling_amount="300000")
        res = ps.calculate(v, [_item()])
        assert ps.blockers(res["warnings"]) == []
        ps.validate_for_lock(v, res)

    def test_negative_margin_warns(self):
        v = _version()
        res = ps.calculate(v, [_item(quantity="1", unit_cost="300", unit_bid_price="200")])
        assert any(w["code"] == "NEGATIVE_MARGIN" for w in res["warnings"])
        assert all(w["severity"] == "warning" for w in res["warnings"])


# ------------------------------------------------------------------ 定价模式

class TestPricingModes:

    def test_target_margin_on_price(self):
        v = _version()
        res = ps.calculate(v, [_item(pricing_mode="TARGET_MARGIN", target_margin_pct="20",
                                     unit_bid_price=None, unit_cost="80", quantity="1")])
        # 80 / (1 - 0.2) = 100
        assert res["totals"]["total_excl_tax"] == Decimal("100.00")
        assert res["totals"]["margin_pct"] == Decimal("20.00")

    def test_markup_on_cost(self):
        v = _version()
        res = ps.calculate(v, [_item(pricing_mode="MARKUP", markup_pct="25",
                                     unit_bid_price=None, unit_cost="80", quantity="1")])
        # 80 * 1.25 = 100
        assert res["totals"]["total_excl_tax"] == Decimal("100.00")
        assert res["totals"]["margin_pct"] == Decimal("20.00")

    def test_manual_requires_unit_price(self):
        v = _version()
        with pytest.raises(ps.PricingValidationError, match="unit_bid_price"):
            ps.calculate(v, [_item(unit_bid_price=None)])


# ------------------------------------------------------------------ 折扣与校验

class TestDiscountAndValidation:

    def test_discount_rate_and_amount_stack(self):
        v = _version()
        res = ps.calculate(v, [_item(quantity="1", unit_cost="100", unit_bid_price="1000",
                                     discount_rate="10", discount_amount="50")])
        # 1000 - (100 + 50) = 850
        assert res["totals"]["total_discount_amount"] == Decimal("150.00")
        assert res["totals"]["total_excl_tax"] == Decimal("850.00")

    @pytest.mark.parametrize("qty", ["0", "-1"])
    def test_non_positive_quantity_rejected(self, qty):
        v = _version()
        with pytest.raises(ps.PricingValidationError, match="quantity"):
            ps.calculate(v, [_item(quantity=qty)])

    def test_negative_unit_cost_rejected(self):
        v = _version()
        with pytest.raises(ps.PricingValidationError, match="unit_cost"):
            ps.calculate(v, [_item(unit_cost="-1")])

    def test_empty_items_rejected(self):
        with pytest.raises(ps.PricingValidationError, match="至少"):
            ps.calculate(_version(), [])

    def test_illegal_tax_mode_rejected(self):
        v = _version(tax_mode="GUESS")
        with pytest.raises(ps.PricingValidationError, match="tax_mode"):
            ps.calculate(v, [_item()])
