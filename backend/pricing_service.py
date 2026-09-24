"""Phase 34.2 — 确定性报价计算引擎（canonical pricing arithmetic authority）。

架构红线
--------
- **唯一算术权威**：所有金额 / 税额 / 折扣 / 毛利 / 加成 / 合计只由本模块产出。
  AI 工具（``ai/agent/bid_tools.py``）与工作流（``workflow_runtime.py``）只能
  **委托调用**，不得自带算术（``AI_AS_ARITHMETIC_AUTHORITY=0``）。
  前端不得自行汇总金额（``CostCenter`` 展示改为读服务端结果）。
- **Decimal + ROUND_HALF_UP**：沿用在仓库既有的 ``_money`` / ``_bid_money`` 语义
  （``quantize(Decimal("0.01"), ROUND_HALF_UP)``），统一下沉到此处。
- **SILENT_TAX_DEFAULT = 0**：``tax_mode=UNSET`` 时不推断税率、不算税；
  锁定（LOCKED）前必须显式选择 UNSET/EXCLUSIVE/INCLUSIVE/EXEMPT 之一。
- **纯函数**：无 DB、无 IO、无随机、无时钟依赖（除显式传入），可复算 → digest 稳定。

D1 修正（冻结增补）：tax_mode ∈ {UNSET, EXCLUSIVE, INCLUSIVE, EXEMPT}。
D3 修正（冻结增补）：内部 budget / min-margin / 异常价 = **warning**；
  招标强制限价（TENDER_MANDATORY，须由 CONFIRMED 强制 PRICE 条目背书）= **lock blocker**。
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable

RULE_VERSION = "quote-calc-1.0"

TAX_MODES = ("UNSET", "EXCLUSIVE", "INCLUSIVE", "EXEMPT")
PRICING_MODES = ("MANUAL", "TARGET_MARGIN", "MARKUP")
CEILING_SOURCES = ("NONE", "INTERNAL_BUDGET", "TENDER_MANDATORY")

_MONEY_SCALE = Decimal("0.01")     # 金额：分
_RATE_SCALE = Decimal("0.000001")  # 中间比率：1e-6
_PCT_SCALE = Decimal("0.01")       # 展示/落库百分比：2 位


class PricingError(Exception):
    """定价域异常基类。"""


class PricingValidationError(PricingError):
    """输入非法（HTTP 400）。"""


def money(value: Decimal) -> Decimal:
    """金额舍入：ROUND_HALF_UP 到分（唯一金额舍入入口）。"""
    return value.quantize(_MONEY_SCALE, rounding=ROUND_HALF_UP)


def rate(value: Decimal) -> Decimal:
    """中间比率舍入：ROUND_HALF_UP 到 1e-6。"""
    return value.quantize(_RATE_SCALE, rounding=ROUND_HALF_UP)


def pct(value: Decimal) -> Decimal:
    """百分比舍入：ROUND_HALF_UP 到 2 位。"""
    return value.quantize(_PCT_SCALE, rounding=ROUND_HALF_UP)


def dec(value: Any, *, default: str = "0") -> Decimal:
    """把任意入参（float/str/int/Decimal/None）安全转为 Decimal。

    绝不走 float 中间态：float 先经 ``str`` 再入 Decimal，避免二进制误差。
    """
    if value is None or value == "":
        return Decimal(default)
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise PricingValidationError("布尔值不能作为金额/比率")
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, int):
        return Decimal(value)
    return Decimal(str(value))


# ----------------------------------------------------------------------
# 计算
# ----------------------------------------------------------------------

def resolve_tax_mode(version_mode: Any, item_rate: Any) -> tuple[str, Decimal | None]:
    """确定条目的实际税率口径。

    返回 ``(mode, rate)``；``rate`` 为 None 表示「未设定」（UNSET/EXEMPT）。

    SILENT_TAX_DEFAULT=0：版本 tax_mode 为 UNSET 时**绝不**回退默认税率；
    行级 tax_rate 为空时同样保持 None，由调用方按 mode 决定如何呈现。
    """
    mode = str(version_mode or "UNSET").strip().upper()
    if mode not in TAX_MODES:
        raise PricingValidationError(f"非法 tax_mode：{version_mode}")
    if mode in ("UNSET", "EXEMPT"):
        return mode, None
    raw = item_rate
    rate_value = None if raw is None or raw == "" else dec(raw)
    return mode, rate_value


def unit_bid_price_for(item: dict, *, version: dict) -> Decimal:
    """按 pricing_mode 求不含税投标单价（EXCLUSIVE 口径中间量）。"""
    mode = str(item.get("pricing_mode") or "MANUAL").strip().upper()
    unit_cost = dec(item.get("unit_cost"))
    if mode == "MANUAL":
        raw = item.get("unit_bid_price")
        if raw is None or raw == "":
            raise PricingValidationError("MANUAL 定价模式必须提供 unit_bid_price")
        return dec(raw)
    if mode == "TARGET_MARGIN":
        m = dec(item.get("target_margin_pct"))
        if m >= Decimal("100"):
            raise PricingValidationError("target_margin_pct 必须 < 100")
        return rate(unit_cost / (Decimal("1") - m / Decimal("100")))
    if mode == "MARKUP":
        k = dec(item.get("markup_pct"))
        return rate(unit_cost * (Decimal("1") + k / Decimal("100")))
    raise PricingValidationError(f"非法 pricing_mode：{item.get('pricing_mode')}")


def calculate_line(item: dict, *, version: dict) -> dict:
    """计算单行。返回行级金额与（用于合计的）已舍入中间量。"""
    quantity = dec(item.get("quantity"), default="1")
    unit_cost = dec(item.get("unit_cost"))
    if quantity <= 0:
        raise PricingValidationError("quantity 必须为正数")
    if unit_cost < 0:
        raise PricingValidationError("unit_cost 不能为负")

    tax_mode, item_rate = resolve_tax_mode(version.get("tax_mode"), item.get("tax_rate"))
    default_rate = dec(version.get("default_tax_rate"), default="0")
    tax_rate = item_rate if item_rate is not None else default_rate

    line_cost_excl_tax = money(quantity * unit_cost)

    # 单价 / 税前合计：UNSET/EXEMPT 下无税，INCLUSIVE 下输入为含税价
    if tax_mode == "INCLUSIVE":
        raw_incl = item.get("unit_bid_price")
        if raw_incl is None or raw_incl == "":
            raise PricingValidationError("INCLUSIVE 口径必须提供含税 unit_bid_price")
        unit_bid_price_incl = dec(raw_incl)
        line_total_incl_tax = money(quantity * unit_bid_price_incl)
    else:
        # EXCLUSIVE / EXEMPT / UNSET：输入单价为不含税口径
        line_total_incl_tax = None  # 由下方折扣/税计算推导
        unit_bid_price_incl = None

    discount_r = dec(item.get("discount_rate"), default="0")
    discount_a = dec(item.get("discount_amount"), default="0")
    if discount_r < 0 or discount_r > 100:
        raise PricingValidationError("discount_rate 必须在 [0,100]")
    if discount_a < 0:
        raise PricingValidationError("discount_amount 不能为负")

    if tax_mode == "INCLUSIVE":
        line_discount = money(money(line_total_incl_tax * discount_r / Decimal("100")) + money(discount_a))
        line_net_incl_tax = money(line_total_incl_tax - line_discount)
        if tax_rate and tax_rate > 0:
            line_net_excl_tax = money(line_net_incl_tax / (Decimal("1") + tax_rate / Decimal("100")))
        else:
            line_net_excl_tax = line_net_incl_tax
        line_tax_amount = money(line_net_incl_tax - line_net_excl_tax)
        line_total_excl_tax = line_net_excl_tax
        unit_bid_price = rate(line_net_excl_tax / quantity) if quantity else Decimal("0")
    else:
        unit_excl = unit_bid_price_for(item, version=version)
        line_total_excl_tax = money(quantity * unit_excl)
        line_discount = money(money(line_total_excl_tax * discount_r / Decimal("100")) + money(discount_a))
        line_net_excl_tax = money(line_total_excl_tax - line_discount)
        # SILENT_TAX_DEFAULT=0：只有显式 EXCLUSIVE 才计税；UNSET/EXEMPT 一律不计，
        # 绝不因为版本带 default_tax_rate 就静默套用。
        if tax_mode == "EXCLUSIVE" and tax_rate:
            if tax_rate < 0 or tax_rate >= 100:
                raise PricingValidationError("tax_rate 必须在 [0,100)")
            line_tax_amount = money(line_net_excl_tax * tax_rate / Decimal("100"))
        else:
            line_tax_amount = money(Decimal("0"))
        line_net_incl_tax = money(line_net_excl_tax + line_tax_amount)
        unit_bid_price = unit_excl

    line_profit = money(line_net_excl_tax - line_cost_excl_tax)
    line_margin = pct(line_profit / line_net_excl_tax * Decimal("100")) if line_net_excl_tax else pct(Decimal("0"))
    line_markup = pct(line_profit / line_cost_excl_tax * Decimal("100")) if line_cost_excl_tax else pct(Decimal("0"))

    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "quantity": quantity,
        "unit": item.get("unit") or "项",
        "unit_cost": unit_cost,
        "unit_bid_price": rate(unit_bid_price),
        "tax_mode": tax_mode,
        "tax_rate": None if tax_mode in ("UNSET", "EXEMPT") else tax_rate,
        "line_cost_excl_tax": line_cost_excl_tax,
        "line_total_excl_tax": line_total_excl_tax,
        "line_discount_amount": line_discount,
        "line_net_excl_tax": line_net_excl_tax,
        "line_tax_amount": line_tax_amount,
        "line_net_incl_tax": line_net_incl_tax,
        "line_profit": line_profit,
        "line_margin_pct": line_margin,
        "line_markup_pct": line_markup,
    }


def evaluate_ceiling(version: dict, *, total_net_incl_tax: Decimal,
                     margin_pct: Decimal) -> list[dict]:
    """天花板与阈值评估（D3）。

    - ``INTERNAL_BUDGET`` / ``min_margin_pct`` / 异常价 → **warning**（不阻断）；
    - ``TENDER_MANDATORY``（招标强制限价）→ **blocker**（阻断锁定）。
    """
    warnings: list[dict] = []
    ceiling_source = str(version.get("ceiling_source") or "NONE").strip().upper()
    ceiling_amount = version.get("ceiling_amount")

    if ceiling_source in ("INTERNAL_BUDGET", "TENDER_MANDATORY") and ceiling_amount is not None:
        cap = dec(ceiling_amount)
        if total_net_incl_tax > cap:
            entry = {
                "code": "CEILING_EXCEEDED",
                "severity": "blocker" if ceiling_source == "TENDER_MANDATORY" else "warning",
                "message": f"报价含税总额 {total_net_incl_tax} 超过"
                           f"{'招标强制限价' if ceiling_source == 'TENDER_MANDATORY' else '内部预算'} {cap}",
                "ceiling_amount": str(cap),
                "actual_amount": str(total_net_incl_tax),
            }
            warnings.append(entry)

    min_margin = version.get("min_margin_pct")
    if min_margin is not None:
        floor = dec(min_margin)
        if margin_pct < floor:
            warnings.append({
                "code": "MIN_MARGIN_BREACH",
                "severity": "warning",
                "message": f"毛利率 {margin_pct}% 低于内部最低毛利率 {floor}%",
                "min_margin_pct": str(floor),
                "actual_margin_pct": str(margin_pct),
            })

    if margin_pct < 0 and any(w["code"] == "MIN_MARGIN_BREACH" for w in warnings) is False:
        warnings.append({
            "code": "NEGATIVE_MARGIN",
            "severity": "warning",
            "message": f"毛利率为负（{margin_pct}%），属异常报价",
        })
    return warnings


def calculate(version: dict, items: Iterable[dict]) -> dict:
    """计算整张报价版本。

    返回 ``{"lines": [...], "totals": {...}, "warnings": [...], "digest": ...,
    "rule_version": ...}``。**确定性**：同输入 → 同输出 → 同 digest。
    """
    version = dict(version or {})
    item_list = [dict(it) for it in items]
    if not item_list:
        raise PricingValidationError("报价版本至少需要一条分项")

    lines = [calculate_line(it, version=version) for it in item_list]

    def total(key: str) -> Decimal:
        return money(sum((ln[key] for ln in lines), Decimal("0")))

    totals = {
        "currency": version.get("currency") or "CNY",
        "total_cost_excl_tax": total("line_cost_excl_tax"),
        "total_excl_tax": total("line_net_excl_tax"),
        "total_discount_amount": total("line_discount_amount"),
        "total_tax_amount": total("line_tax_amount"),
        "total_incl_tax": total("line_net_incl_tax"),
    }
    profit = money(totals["total_excl_tax"] - totals["total_cost_excl_tax"])
    totals["gross_profit"] = profit
    totals["margin_pct"] = pct(profit / totals["total_excl_tax"] * Decimal("100")) if totals["total_excl_tax"] else pct(Decimal("0"))
    totals["markup_pct"] = pct(profit / totals["total_cost_excl_tax"] * Decimal("100")) if totals["total_cost_excl_tax"] else pct(Decimal("0"))

    warnings = evaluate_ceiling(version, total_net_incl_tax=totals["total_incl_tax"],
                                margin_pct=totals["margin_pct"])

    # Python API 返回 Decimal（精确），落库/出网前用 ``jsonable()`` 转字符串。
    result = {
        "rule_version": RULE_VERSION,
        "lines": lines,
        "totals": totals,
        "warnings": warnings,
    }
    result["digest"] = calculation_digest(version, item_list, result)
    return result


def jsonable(result: dict) -> dict:
    """把计算结果转为 JSON 安全形态（Decimal → 字符串，绝不退化为 float）。"""
    return _jsonable(result)


def calculation_digest(version: dict, items: list[dict], result: dict) -> str:
    """计算结果 digest：覆盖输入 + 规则版本 + 输出（可复算校验）。"""
    payload = {
        "rule_version": RULE_VERSION,
        "version": _jsonable({
            "currency": version.get("currency") or "CNY",
            "tax_mode": str(version.get("tax_mode") or "UNSET").upper(),
            "default_tax_rate": str(dec(version.get("default_tax_rate"), default="0")),
            "ceiling_source": str(version.get("ceiling_source") or "NONE").upper(),
            "ceiling_amount": None if version.get("ceiling_amount") is None
            else str(dec(version.get("ceiling_amount"))),
            "min_margin_pct": None if version.get("min_margin_pct") is None
            else str(dec(version.get("min_margin_pct"))),
        }),
        "items": [_jsonable({
            "name": it.get("name"),
            "quantity": str(dec(it.get("quantity"), default="1")),
            "unit_cost": str(dec(it.get("unit_cost"))),
            "pricing_mode": str(it.get("pricing_mode") or "MANUAL").upper(),
            "unit_bid_price": None if it.get("unit_bid_price") in (None, "")
            else str(dec(it.get("unit_bid_price"))),
            "target_margin_pct": None if it.get("target_margin_pct") in (None, "")
            else str(dec(it.get("target_margin_pct"))),
            "markup_pct": None if it.get("markup_pct") in (None, "")
            else str(dec(it.get("markup_pct"))),
            "tax_rate": None if it.get("tax_rate") in (None, "")
            else str(dec(it.get("tax_rate"))),
            "discount_rate": str(dec(it.get("discount_rate"), default="0")),
            "discount_amount": str(dec(it.get("discount_amount"), default="0")),
        }) for it in items],
        "result": _jsonable({"totals": result.get("totals"),
                             "lines": result.get("lines")}),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def blockers(warnings: list[dict]) -> list[dict]:
    """返回阻断级告警（D3：仅招标强制限价可阻断）。"""
    return [w for w in warnings if w.get("severity") == "blocker"]


def validate_for_lock(version: dict, result: dict) -> None:
    """锁定前校验（D1 / D3）。不符合即抛 PricingValidationError。

    - ``tax_mode == UNSET`` → 拒绝锁定（SILENT_TAX_DEFAULT=0）；
    - 存在 blocker 级告警（招标强制限价超限）→ 拒绝锁定；
    - warning 级不阻断。
    """
    tax_mode = str(version.get("tax_mode") or "UNSET").strip().upper()
    if tax_mode == "UNSET":
        raise PricingValidationError(
            "锁定前必须显式设定 tax_mode（EXCLUSIVE/INCLUSIVE/EXEMPT），"
            "UNSET 不得锁定（SILENT_TAX_DEFAULT=0）")
    if tax_mode not in TAX_MODES:
        raise PricingValidationError(f"非法 tax_mode：{version.get('tax_mode')}")
    hard = blockers(result.get("warnings") or [])
    if hard:
        raise PricingValidationError(
            "存在阻断级告警，不得锁定：" + "；".join(w["message"] for w in hard))
