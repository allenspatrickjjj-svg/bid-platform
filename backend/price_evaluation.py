"""价格评分引擎（PRICE_EVALUATION_01）。

设计原则
--------
* 只按招标文件声明的规则计算，不预设"统一评分办法"。
* 全部金额与分数走 Decimal，量化到分/两位小数，过程可复核。
* 无效报价（超最高限价、<=0）先剔除，再决定基准价。
* 敏感度按**当前分段实际公式**求导（非线性规则不做线性外推）。

支持的方法
----------
``lowest``            基准价 = 最低有效报价，得分 = 满分 × 基准价/报价
``average``           基准价 = 有效报价算术平均
``trimmed_average``   去掉最高、最低后平均（有效报价 ≥3 家时生效，否则退化为 average）
``deduction``         基准价由以上任一方法得出，再按偏差率扣分：
                      高于基准每 1% 扣 up_per_pct 分，低于基准每 1% 扣 down_per_pct 分
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

D = Decimal
TWOPLACES = D("0.01")
FOURPLACES = D("0.0001")

METHODS = ("lowest", "average", "trimmed_average", "deduction")


class PriceRuleError(ValueError):
    pass


def _d(v: Any, field: str) -> D:
    try:
        return D(str(v))
    except Exception as exc:  # noqa: BLE001
        raise PriceRuleError(f"{field} 不是合法数字：{v!r}") from exc


def _q2(v: D) -> D:
    return v.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _q4(v: D) -> D:
    return v.quantize(FOURPLACES, rounding=ROUND_HALF_UP)


def valid_prices(prices: List[D], max_price: Optional[D]) -> List[D]:
    """剔除无效报价：<=0 或超过最高限价。"""
    out = []
    for p in prices:
        if p <= 0:
            continue
        if max_price is not None and p > max_price:
            continue
        out.append(p)
    return out


def base_price(prices: List[D], method: str) -> D:
    if not prices:
        raise PriceRuleError("没有有效报价，无法确定评标基准价")
    if method == "lowest":
        return min(prices)
    if method == "average":
        return sum(prices) / D(len(prices))
    if method == "trimmed_average":
        if len(prices) < 3:
            return sum(prices) / D(len(prices))
        ordered = sorted(prices)
        mid = ordered[1:-1]
        return sum(mid) / D(len(mid))
    raise PriceRuleError(f"不支持的基准价方法：{method}")


def deviation_pct(price: D, base: D) -> D:
    if base <= 0:
        raise PriceRuleError("基准价必须大于 0")
    return (price - base) / base * D("100")


def score_by_deviation(dev: D, *, base_score: D, up_per_pct: D, down_per_pct: D,
                       floor: Optional[D] = None, cap: Optional[D] = None) -> D:
    """按偏差率扣分。高于基准扣 up_per_pct，低于基准扣 down_per_pct（每 1%）。"""
    if dev >= 0:
        penalty = dev * up_per_pct
    else:
        penalty = (-dev) * down_per_pct
    score = base_score - penalty
    if cap is not None:
        score = min(score, cap)
    if floor is not None:
        score = max(score, floor)
    return score


def score_with_bonus(dev: D, *, base_score: D, up_per_pct: D,
                     bonus_per_pct: D, max_bonus: D,
                     floor: Optional[D] = None, cap: Optional[D] = None) -> D:
    """低于基准按每 1% 加分（封顶），高于基准仍按每 1% 扣分。

    典型招标表述：「每低于基准价 1% 加 0.5 分，最多加 3 分」。
    """
    if dev >= 0:
        score = base_score - dev * up_per_pct
    else:
        bonus = min((-dev) * bonus_per_pct, max_bonus)
        score = base_score + bonus
    return _clamp(score, floor, cap)


def ratio_score(price: D, base: D, *, base_score: D) -> D:
    """低价优先法：得分 = 满分 × 基准价 / 报价（报价=基准价时满分）。"""
    if price <= 0:
        raise PriceRuleError("报价必须大于 0")
    return base_score * base / price


def _clamp(score: D, floor: Optional[D], cap: Optional[D]) -> D:
    if cap is not None:
        score = min(score, cap)
    if floor is not None:
        score = max(score, floor)
    return score


def score_by_segments(dev: D, *, base_score: D, segments: List[Dict[str, Any]],
                      floor: Optional[D] = None, cap: Optional[D] = None) -> D:
    """分段扣分：按 |偏差率| 落到的区间取该段的每 1% 分值。

    segments 例：[{"upto_pct": 5, "per_pct": 1}, {"upto_pct": 10, "per_pct": 1.5}]
    表示 0~5% 每 1% 扣 1 分，5~10% 每 1% 扣 1.5 分（超出最后一段按最后一段）。
    区间按「累计」计算：总分 = 各段长度 × 该段 per_pct 之和。
    """
    mag = abs(dev)
    penalty = D("0")
    prev = D("0")
    for seg in segments:
        upto = _d(seg.get("upto_pct"), "分段上限")
        per = _d(seg.get("per_pct"), "分段每1%扣分")
        upper = min(mag, upto)
        if upper > prev:
            penalty += (upper - prev) * per
            prev = upper
        if mag <= upto:
            return _clamp(base_score - penalty, floor, cap)
    # 超出最后一段：按最后一段的每 1% 分值继续累计（招标常见表述"超出部分同上"）
    if segments and mag > prev:
        last_per = _d(segments[-1].get("per_pct"), "分段每1%扣分")
        penalty += (mag - prev) * last_per
    score = base_score - penalty
    if cap is not None:
        score = min(score, cap)
    if floor is not None:
        score = max(score, floor)
    return score


def _segment_rate(dev: D, segments: List[Dict[str, Any]]) -> Optional[D]:
    """当前偏差所处分段的每 1% 扣分（用于每分金额），落不到唯一段则 None。"""
    mag = abs(dev)
    prev = D("0")
    for seg in segments:
        upto = _d(seg.get("upto_pct"), "分段上限")
        if prev < mag <= upto or (mag == 0 and prev == 0):
            return _d(seg.get("per_pct"), "分段每1%扣分")
        prev = upto
    if segments:
        return _d(segments[-1].get("per_pct"), "分段每1%扣分")
    return None


def simulate(payload: Dict[str, Any]) -> Dict[str, Any]:
    rule = payload.get("rule") or {}
    method = (rule.get("method") or "lowest").strip()
    if method not in METHODS:
        raise PriceRuleError(f"未知评分方法：{method}")

    max_price = payload.get("max_price")
    max_price = _d(max_price, "最高限价") if max_price not in (None, "") else None
    our_price = _d(payload.get("our_price"), "拟投标报价")
    cost = payload.get("cost")
    cost = _d(cost, "项目成本") if cost not in (None, "") else None
    base_score = _d(rule.get("base_score", 100), "价格满分")
    up = _d(rule.get("up_per_pct", 0), "高于基准每1%扣分")
    down = _d(rule.get("down_per_pct", 0), "低于基准每1%扣分")
    floor = rule.get("floor")
    cap = rule.get("cap")
    floor = _d(floor, "最低分") if floor not in (None, "") else D("0")
    cap_explicit = cap not in (None, "")
    cap = _d(cap, "最高分") if cap_explicit else base_score

    bonus_per = rule.get("down_bonus_per_pct")
    bonus_per = _d(bonus_per, "低于基准每1%加分") if bonus_per not in (None, "") else D("0")
    max_bonus = rule.get("max_bonus")
    max_bonus = _d(max_bonus, "加分上限") if max_bonus not in (None, "") else D("0")

    # 有加分规则且未显式给上限时，上限应放宽到「满分+加分上限」，否则加分会被满分截断
    if not cap_explicit and bonus_per > D("0") and max_bonus > D("0"):
        cap = base_score + max_bonus

    competitors = [_d(x, "竞争报价") for x in (payload.get("competitors") or []) if str(x).strip()]

    if max_price is not None and our_price > max_price:
        raise PriceRuleError("拟投标报价超过最高限价，属于无效报价")

    ours_valid = valid_prices([our_price], max_price)
    others_valid = valid_prices(competitors, max_price)
    pool = ours_valid + others_valid

    base = base_price(pool, "lowest" if method == "deduction" and "base_method" not in rule
                      else rule.get("base_method") if method == "deduction" else method)

    segments = rule.get("segments") or []
    segs_above = rule.get("segments_above") or []
    segs_below = rule.get("segments_below") or []

    def _segs_for(dev_value: D):
        """按偏离方向取分段表：优先方向专用表，其次通用 segments。"""
        if dev_value >= 0:
            return segs_above or segments
        return segs_below or segments

    is_deduction = method == "deduction" or rule.get("mode") == "deduction"
    segs: List[Dict[str, Any]] = []
    if is_deduction:
        dev = deviation_pct(our_price, base)
        segs = _segs_for(dev)
        if dev < 0 and bonus_per > D("0"):
            # 低于基准：分段表（per_pct 可为负=加分）与加分规则可同时生效，
            # 净加分总额不超过 max_bonus；高于基准仍走纯扣分。
            if segs:
                raw = score_by_segments(dev, base_score=base_score, segments=segs)
                delta = raw - base_score
                capped = delta
                if delta > 0 and max_bonus > 0:
                    capped = min(delta, max_bonus)
                score = _clamp(base_score + capped, floor, cap)
                formula = (f"基准价={_q2(base)}；偏离 {_q4(dev)}%；"
                           f"低于基准按分段表计算净变化 {_q2(delta)} 分"
                           f"（加分上限 {_q2(max_bonus) if max_bonus > 0 else '不限'}）"
                           f" → 得分 {_q2(score)}")
            else:
                applied = min(abs(dev) * bonus_per, max_bonus) if max_bonus > 0 else abs(dev) * bonus_per
                score = _clamp(base_score + applied, floor, cap)
                formula = (f"基准价={_q2(base)}；偏离 {_q4(dev)}%；"
                           f"低于基准每 1% 加 {_q2(bonus_per)} 分，本次加 {_q2(applied)} 分"
                           f"（上限 {_q2(max_bonus)}）→ 得分 {_q2(base_score)}+{_q2(applied)}={_q2(score)}")
        elif bonus_per > D("0") and not segs:
            score = score_with_bonus(dev, base_score=base_score, up_per_pct=up,
                                     bonus_per_pct=bonus_per, max_bonus=max_bonus,
                                     floor=floor, cap=cap)
            if dev < 0:
                applied = min(abs(dev) * bonus_per, max_bonus)
                formula = (f"基准价={_q2(base)}；偏离 {_q4(dev)}%；"
                           f"低于基准每 1% 加 {_q2(bonus_per)} 分，本次加 {_q2(applied)} 分"
                           f"（上限 {_q2(max_bonus)}）→ 得分 {_q2(base_score)}+{_q2(applied)}={_q2(score)}")
            else:
                formula = (f"基准价={_q2(base)}；偏离 +{_q4(dev)}%；"
                           f"高于基准每 1% 扣 {_q2(up)} 分 → {_q2(base_score)}-{_q4(dev)}×{_q2(up)}={_q2(score)}")
        elif segs:
            score = score_by_segments(dev, base_score=base_score,
                                      segments=segs, floor=floor, cap=cap)
            rate = _segment_rate(dev, segs)
            formula = (f"基准价={_q2(base)}；偏差率={_q4(dev)}%；"
                       f"分段扣分按当前区间 {int(abs(dev))}% 对应每 1% 扣 {_q2(rate or D('0'))} 分"
                       f" → 得分 {_q2(score)}")
        else:
            score = score_by_deviation(dev, base_score=base_score, up_per_pct=up,
                                       down_per_pct=down, floor=floor, cap=cap)
            formula = (f"基准价={ _q2(base) }；偏差率=({_q2(our_price)}-{_q2(base)})/{_q2(base)}×100%="
                       f"{_q4(dev)}%；得分={_q2(base_score)}-{_q4(abs(dev))}×"
                       f"{_q2(up if dev >= 0 else down)}={_q2(score)}")
    else:
        dev = deviation_pct(our_price, base)
        score = ratio_score(our_price, base, base_score=base_score)
        score = min(max(score, floor), cap)
        formula = f"基准价={_q2(base)}；得分={_q2(base_score)}×{_q2(base)}/{_q2(our_price)}={_q2(score)}"

    score = _q2(score)
    confirmed = bool(rule.get("confirmed"))
    warnings: List[str] = []
    if not others_valid:
        warnings.append("缺少竞争报价：结果为情景模拟，不代表真实评标结果")
    if not confirmed:
        warnings.append("评分规则尚未人工确认：结果仅供参考，需按招标原文核对后使用")

    result: Dict[str, Any] = {
        "method": method,
        "base_price": str(_q2(base)),
        "our_price": str(_q2(our_price)),
        "deviation_pct": str(_q4(dev)),
        "score": str(score),
        "base_score": str(_q2(base_score)),
        "formula": formula,
        "valid_competitors": [str(_q2(p)) for p in others_valid],
        "excluded_competitors": [str(_q2(_d(x, "竞争报价"))) for x in competitors
                                 if _d(x, "竞争报价") not in others_valid],
        "is_scenario": (not others_valid) or (not confirmed),
        "rule_confirmed": confirmed,
        "segmented": bool(segs),
        "segments_side": ("above" if (segs_above and dev >= 0)
                          else "below" if (segs_below and dev < 0)
                          else ("both" if segments else None)),
        "bonus_rule": ({"per_pct": str(_q2(bonus_per)), "max_bonus": str(_q2(max_bonus))}
                       if bonus_per > 0 and not segments else None),
        "warnings": warnings,
    }

    if max_price:
        result["price_ratio_to_cap"] = str(_q4(our_price / max_price * D("100")))
    if cost is not None:
        profit = our_price - cost
        result["profit"] = str(_q2(profit))
        result["profit_pct"] = str(_q4(profit / our_price * D("100"))) if our_price else None

    # 敏感度：逐档按同一公式重算（不做线性外推）
    sens: List[Dict[str, Any]] = []
    if is_deduction:
        if segs:
            rate_now = _segment_rate(dev, segs)
        elif dev >= 0:
            rate_now = up
        else:
            rate_now = bonus_per if bonus_per > 0 else down
        if rate_now and rate_now > 0:
            # 当前分段每 1% 扣 rate_now 分 → 1 分 ≈ 基准价 × 1% / rate_now
            step_amount = base * D("0.01") / rate_now
            for delta in (-3, -2, -1, 0, 1, 2, 3):
                price = our_price + D(delta) * step_amount
                d2 = deviation_pct(price, base)
                if segs:
                    s2 = _q2(score_by_segments(d2, base_score=base_score,
                                               segments=segs, floor=floor, cap=cap))
                else:
                    s2 = _q2(score_by_deviation(d2, base_score=base_score, up_per_pct=up,
                                                down_per_pct=down, floor=floor, cap=cap))
                sens.append({"delta_points": delta, "price": str(_q2(price)), "score": str(s2)})
            result["money_per_point"] = str(_q2(step_amount))
        else:
            # 系数为 0 或无分段信息 → 无法唯一求解每分金额
            for delta_pct in (-3, -1, 0, 1, 3):
                price = our_price * (D("1") + D(delta_pct) / D("100"))
                d2 = deviation_pct(price, base)
                s2 = _q2(score_by_deviation(d2, base_score=base_score, up_per_pct=up,
                                            down_per_pct=down, floor=floor, cap=cap))
                sens.append({"delta_pct": delta_pct, "price": str(_q2(price)), "score": str(s2)})
            result["money_per_point"] = None
            result["money_per_point_note"] = "需指定目标分值或提供扣分系数，无法唯一求解每分金额"
    else:
        for delta_pct in (-5, -3, -1, 0, 1, 3, 5):
            price = our_price * (D("1") + D(delta_pct) / D("100"))
            s2 = _q2(min(max(ratio_score(price, base, base_score=base_score), floor), cap))
            sens.append({"delta_pct": delta_pct, "price": str(_q2(price)), "score": str(s2)})
        # 比例法非线性：每分金额用当前点差分，且随报价变化，不是固定值
        p1 = our_price * D("0.995")
        s1 = min(max(ratio_score(p1, base, base_score=base_score), floor), cap)
        dscore = score - s1
        if dscore != 0:
            result["money_per_point"] = str(_q2(abs(our_price - p1) / abs(dscore)))
            result["money_per_point_note"] = "比例法非线性：该值随报价位置变化，非固定单价"
        else:
            result["money_per_point"] = None
            result["money_per_point_note"] = "当前处于分数上下限区间，每分金额不适用"

    result["sensitivity"] = sens
    return result
