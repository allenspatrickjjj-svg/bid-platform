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


def create_strategy(db: Session, tenant_id: int, tender_id: int, name: str,
                    summary: str = "",
                    competitive_strategy: str = "balanced") -> TenderStrategy:
    name = (name or "").strip()
    if not name:
        raise StrategyError("策略名称不能为空")
    get_tenant(db, tenant_id)
    t = get_tender(db, tender_id)
    if t.tenant_id != tenant_id:
        raise CrossTenantError("招标不属于指定租户，拒绝跨租户绑定")
    if competitive_strategy not in COMPETITIVE_STRATEGIES:
        raise StrategyError(f"非法竞争策略: {competitive_strategy}")
    s = TenderStrategy(tenant_id=tenant_id, tender_id=tender_id, name=name,
                       summary=summary, competitive_strategy=competitive_strategy)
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
                    score_item_id: int | None = None) -> Opportunity:
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    content = (content or "").strip()
    if not content:
        raise StrategyError("机会描述不能为空")
    _check_score_item(db, tenant_id, score_item_id)
    o = Opportunity(tenant_id=tenant_id, strategy_id=strategy_id,
                    content=content, source=source, score_item_id=score_item_id)
    db.add(o)
    db.commit()
    db.refresh(o)
    return o


def add_risk(db: Session, tenant_id: int, strategy_id: int, content: str,
             level: str = "medium", mitigation: str = "",
             score_item_id: int | None = None) -> Risk:
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    content = (content or "").strip()
    if not content:
        raise StrategyError("风险描述不能为空")
    if level not in ("high", "medium", "low"):
        raise StrategyError("风险等级只能是 high/medium/low")
    _check_score_item(db, tenant_id, score_item_id)
    r = Risk(tenant_id=tenant_id, strategy_id=strategy_id, content=content,
             level=level, mitigation=mitigation, score_item_id=score_item_id)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def add_strength(db: Session, tenant_id: int, strategy_id: int, content: str,
                 score_item_id: int | None = None) -> Strength:
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    content = (content or "").strip()
    if not content:
        raise StrategyError("优势描述不能为空")
    _check_score_item(db, tenant_id, score_item_id)
    s = Strength(tenant_id=tenant_id, strategy_id=strategy_id,
                 content=content, score_item_id=score_item_id)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def add_weakness(db: Session, tenant_id: int, strategy_id: int, content: str,
                 score_item_id: int | None = None) -> Weakness:
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    content = (content or "").strip()
    if not content:
        raise StrategyError("劣势描述不能为空")
    _check_score_item(db, tenant_id, score_item_id)
    w = Weakness(tenant_id=tenant_id, strategy_id=strategy_id,
                 content=content, score_item_id=score_item_id)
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
# 序列化
# ----------------------------------------------------------------------

def _strategy_dict(s: TenderStrategy) -> dict:
    return serialize(s)


def _swot_dict(o) -> dict:
    return serialize(o)
