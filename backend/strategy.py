"""TASK-016 — Tender Strategy 服务层（Opportunity / Risk / Strength / Weakness + Strategy）。

链路（docs/task-roadmap.md）：
    Opportunity / Risk / Strength / Weakness（SWOT）
    → Strategy
    → Competitive Strategy

职责：
- TenderStrategy（关联 Tender，含 competitive_strategy）CRUD。
- SWOT 要素（Opportunity/Risk/Strength/Weakness）CRUD，可关联评分项(BizScoreItem)。
- 全部按 tenant_id 隔离，跨租户默认拒绝。

边界：
- 承接 TASK-013/014/015（Tender + ScoreItem）；
- 不实现 TASK-017 Solution Workspace（Chapter/Section/Requirement Mapping/
  AI Draft/Human Edit/Version 均属后续）。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database import serialize
from models import (
    BizScoreItem,
    Opportunity,
    Risk,
    Strength,
    TenderStrategy,
    Weakness,
)
from scoring import get_score_card, list_score_items
from tenant import get_tenant
from tender import get_tender, CrossTenantError


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class StrategyError(Exception):
    """策略域基础错误。"""


class StrategyNotFoundError(StrategyError):
    """策略不存在。"""


# ----------------------------------------------------------------------
# TenderStrategy
# ----------------------------------------------------------------------

COMPETITIVE_STRATEGIES = {"aggressive", "balanced", "conservative", "low_price", "differentiation"}

# Phase 12.2 — Strategy Provenance：来源类型枚举（服务层校验，同 competitive_strategy 范式）。
SOURCE_TYPES = {"human", "tender_analysis", "score_item", "capability", "knowledge", "ai_recommendation"}


def _check_source(source_type: str, source_ref: str | None,
                  created_by: str | None) -> tuple[str, str, str]:
    """校验并规范化 provenance 三字段（非法 source_type 拒绝）。"""
    st = (source_type or "human").strip() or "human"
    if st not in SOURCE_TYPES:
        raise StrategyError(f"非法来源类型: {source_type}（可选: {', '.join(sorted(SOURCE_TYPES))}）")
    return st, (source_ref or "").strip(), (created_by or "").strip()


def create_strategy(db: Session, tenant_id: int, tender_id: int, name: str,
                    summary: str = "",
                    competitive_strategy: str = "balanced",
                    source_type: str = "human",
                    source_ref: str = "",
                    created_by: str = "") -> TenderStrategy:
    name = (name or "").strip()
    if not name:
        raise StrategyError("策略名称不能为空")
    get_tenant(db, tenant_id)
    t = get_tender(db, tender_id)
    if t.tenant_id != tenant_id:
        raise CrossTenantError("招标不属于指定租户，拒绝跨租户绑定")
    if competitive_strategy not in COMPETITIVE_STRATEGIES:
        raise StrategyError(f"非法竞争策略: {competitive_strategy}")
    st, sref, cby = _check_source(source_type, source_ref, created_by)
    s = TenderStrategy(tenant_id=tenant_id, tender_id=tender_id, name=name,
                       summary=summary, competitive_strategy=competitive_strategy,
                       source_type=st, source_ref=sref, created_by=cby)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def get_strategy(db: Session, strategy_id: int) -> TenderStrategy:
    s = db.query(TenderStrategy).filter(TenderStrategy.id == strategy_id).first()
    if not s:
        raise StrategyNotFoundError(f"策略不存在: {strategy_id}")
    return s


def list_strategies(db: Session, tenant_id: int) -> list[TenderStrategy]:
    return (db.query(TenderStrategy).filter(TenderStrategy.tenant_id == tenant_id)
            .order_by(TenderStrategy.id).all())


def _assert_strategy_tenant(db, tenant_id: int, strategy_id: int) -> TenderStrategy:
    s = get_strategy(db, strategy_id)
    if s.tenant_id != tenant_id:
        raise CrossTenantError("策略不属于指定租户，拒绝跨租户访问")
    return s


# ----------------------------------------------------------------------
# 通用 helper：校验评分项同租户
# ----------------------------------------------------------------------

def _check_score_item(db, tenant_id: int, score_item_id: int | None) -> None:
    if score_item_id is None:
        return
    it = db.query(BizScoreItem).filter(BizScoreItem.id == score_item_id).first()
    if not it:
        raise StrategyError("关联的评分项不存在")
    if it.tenant_id != tenant_id:
        raise CrossTenantError("评分项不属于指定租户，拒绝跨租户绑定")


# ----------------------------------------------------------------------
# SWOT 要素
# ----------------------------------------------------------------------

def add_opportunity(db: Session, tenant_id: int, strategy_id: int,
                    content: str, source: str = "",
                    score_item_id: int | None = None,
                    source_type: str = "human",
                    source_ref: str = "",
                    created_by: str = "") -> Opportunity:
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    content = (content or "").strip()
    if not content:
        raise StrategyError("机会描述不能为空")
    _check_score_item(db, tenant_id, score_item_id)
    st, sref, cby = _check_source(source_type, source_ref, created_by)
    o = Opportunity(tenant_id=tenant_id, strategy_id=strategy_id,
                    content=content, source=source, score_item_id=score_item_id,
                    source_type=st, source_ref=sref, created_by=cby)
    db.add(o)
    db.commit()
    db.refresh(o)
    return o


def add_risk(db: Session, tenant_id: int, strategy_id: int, content: str,
             level: str = "medium", mitigation: str = "",
             score_item_id: int | None = None,
             source_type: str = "human",
             source_ref: str = "",
             created_by: str = "") -> Risk:
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    content = (content or "").strip()
    if not content:
        raise StrategyError("风险描述不能为空")
    if level not in ("high", "medium", "low"):
        raise StrategyError("风险等级只能是 high/medium/low")
    _check_score_item(db, tenant_id, score_item_id)
    st, sref, cby = _check_source(source_type, source_ref, created_by)
    r = Risk(tenant_id=tenant_id, strategy_id=strategy_id, content=content,
             level=level, mitigation=mitigation, score_item_id=score_item_id,
             source_type=st, source_ref=sref, created_by=cby)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def add_strength(db: Session, tenant_id: int, strategy_id: int, content: str,
                 score_item_id: int | None = None,
                 source_type: str = "human",
                 source_ref: str = "",
                 created_by: str = "") -> Strength:
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    content = (content or "").strip()
    if not content:
        raise StrategyError("优势描述不能为空")
    _check_score_item(db, tenant_id, score_item_id)
    st, sref, cby = _check_source(source_type, source_ref, created_by)
    s = Strength(tenant_id=tenant_id, strategy_id=strategy_id,
                 content=content, score_item_id=score_item_id,
                 source_type=st, source_ref=sref, created_by=cby)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def add_weakness(db: Session, tenant_id: int, strategy_id: int, content: str,
                 score_item_id: int | None = None,
                 source_type: str = "human",
                 source_ref: str = "",
                 created_by: str = "") -> Weakness:
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    content = (content or "").strip()
    if not content:
        raise StrategyError("劣势描述不能为空")
    _check_score_item(db, tenant_id, score_item_id)
    st, sref, cby = _check_source(source_type, source_ref, created_by)
    w = Weakness(tenant_id=tenant_id, strategy_id=strategy_id,
                 content=content, score_item_id=score_item_id,
                 source_type=st, source_ref=sref, created_by=cby)
    db.add(w)
    db.commit()
    db.refresh(w)
    return w


def get_strategy_swot(db: Session, tenant_id: int, strategy_id: int) -> dict:
    """返回策略的 SWOT 全景（Opportunity/Risk/Strength/Weakness）。"""
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    return {
        "strategy_id": strategy_id,
        "opportunities": [_swot_dict(o) for o in
                          db.query(Opportunity).filter(Opportunity.strategy_id == strategy_id).all()],
        "risks": [_swot_dict(r) for r in
                  db.query(Risk).filter(Risk.strategy_id == strategy_id).all()],
        "strengths": [_swot_dict(s) for s in
                      db.query(Strength).filter(Strength.strategy_id == strategy_id).all()],
        "weaknesses": [_swot_dict(w) for w in
                       db.query(Weakness).filter(Weakness.strategy_id == strategy_id).all()],
    }


# ----------------------------------------------------------------------
# Phase 12.3 — Score-driven Strategy（评分驱动策略）
# ----------------------------------------------------------------------

HIGH_WEIGHT_THRESHOLD = 0.2  # 高权重评分项阈值（20%）
_MIN_GAP = 1e-6              # 浮点容差：|gap| <= 阈值视为已达标


def _score_gap(item) -> float:
    """评分项缺口 = 目标分 - 当前分（无目标分时以满分兜底）。"""
    target = item.target_score if item.target_score is not None else (item.max_score or 0.0)
    current = item.current_score or 0.0
    return float(target) - float(current)


def _risk_level(gap: float) -> str:
    if gap > 2:
        return "high"
    if gap > 0.5:
        return "medium"
    return "low"


def generate_swot_from_score_card(db: Session, tenant_id: int, strategy_id: int,
                                  card_id: int,
                                  weight_threshold: float = HIGH_WEIGHT_THRESHOLD,
                                  created_by: str = "") -> dict:
    """由评分卡一键生成 SWOT 条目（**确定性规则，非 AI 推断**）。

    分类规则（每个评分项只落一类；已生成过的评分项不重复生成）：
    - 有缺口（target - current > 0）：高权重 → Risk（等级按缺口幅度）；
      低权重 → Weakness
    - 已达标（gap <= 0）：高权重 → Strength；低权重 → Opportunity

    provenance 自动标注：`source_type=score_item`、
    `source_ref="评分项#{id} {name}"`、`score_item_id=item.id`（12.2 地基的真实消费）。
    """
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    card = get_score_card(db, card_id)
    if card.tenant_id != tenant_id:
        raise CrossTenantError("评分卡不属于指定租户，拒绝跨租户生成")
    items = list_score_items(db, tenant_id, card_id)

    linked: set[int] = set()
    for model in (Opportunity, Risk, Strength, Weakness):
        for row in db.query(model).filter(model.strategy_id == strategy_id).all():
            if row.score_item_id is not None:
                linked.add(row.score_item_id)

    created: dict[str, list[int]] = {"opportunities": [], "risks": [],
                                     "strengths": [], "weaknesses": []}
    skipped = 0
    for item in items:
        if item.id in linked:
            skipped += 1
            continue
        gap = _score_gap(item)
        weight = item.weight or 0.0
        weight_pct = f"{weight:.0%}" if weight <= 1 else f"{weight:.1f}"
        target = item.target_score if item.target_score is not None else (item.max_score or 0.0)
        detail = (f"{item.name}（权重 {weight_pct}，目标 {target} / "
                  f"当前 {item.current_score or 0}）")
        kw = dict(score_item_id=item.id, source_type="score_item",
                  source_ref=f"评分项#{item.id} {item.name}", created_by=created_by)
        if gap > _MIN_GAP:
            if weight >= weight_threshold:
                created["risks"].append(add_risk(db, tenant_id, strategy_id,
                                                 f"失分风险：{detail}",
                                                 level=_risk_level(gap),
                                                 **kw).id)
            else:
                created["weaknesses"].append(add_weakness(
                    db, tenant_id, strategy_id, f"短板：{detail}", **kw).id)
        else:
            if weight >= weight_threshold:
                created["strengths"].append(add_strength(
                    db, tenant_id, strategy_id, f"高权重优势：{detail}", **kw).id)
            else:
                created["opportunities"].append(add_opportunity(
                    db, tenant_id, strategy_id, f"可争取项：{detail}", **kw).id)

    return {
        "strategy_id": strategy_id,
        "card_id": card_id,
        "source_type": "score_item",
        "total_items": len(items),
        "skipped_existing": skipped,
        "created": created,
        "created_count": sum(len(v) for v in created.values()),
    }


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _strategy_dict(s: TenderStrategy) -> dict:
    return serialize(s)


def _swot_dict(o) -> dict:
    return serialize(o)
