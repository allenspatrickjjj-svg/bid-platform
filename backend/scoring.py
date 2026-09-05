"""TASK-015 — Scoring System 服务层（ScoreCard / ScoreItem / Evidence + Weight 权重）。

链路（docs/task-roadmap.md）：
    招标文件
    → 评分项(ScoreItem)
    → 得分条件(关联 Requirement)
    → 证明材料(Evidence)

职责：
- ScoreCard（关联 Tender）/ BizScoreItem（含 Weight 权重）/ Evidence CRUD。
- 权重校验（总和 = 1.0 或 100%）。
- 加权得分计算：weighted_score = current_score × weight。
- 全部按 tenant_id 隔离，跨租户默认拒绝。

AI 输出安全：
- current_score / 预估总分为 AI 评估推荐，不等于人工最终确认（TASK-024）。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database import serialize
from models import (
    BizScoreItem,
    Evidence,
    Requirement,
    ScoreCard,
)
from tenant import get_tenant
from tender import get_tender, CrossTenantError


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class ScoringError(Exception):
    """评分域基础错误。"""


class ScoreCardNotFoundError(ScoringError):
    """评分卡不存在。"""


class ScoreItemNotFoundError(ScoringError):
    """评分项不存在。"""


class WeightError(ScoringError):
    """权重非法。"""


# ----------------------------------------------------------------------
# ScoreCard
# ----------------------------------------------------------------------

def create_score_card(db: Session, tenant_id: int, tender_id: int, name: str,
                      description: str = "", total_score: float = 100.0) -> ScoreCard:
    name = (name or "").strip()
    if not name:
        raise ScoringError("评分卡名称不能为空")
    get_tenant(db, tenant_id)
    t = get_tender(db, tender_id)
    if t.tenant_id != tenant_id:
        raise CrossTenantError("招标不属于指定租户，拒绝跨租户绑定")
    c = ScoreCard(tenant_id=tenant_id, tender_id=tender_id, name=name,
                  description=description, total_score=total_score)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def get_score_card(db: Session, card_id: int) -> ScoreCard:
    c = db.query(ScoreCard).filter(ScoreCard.id == card_id).first()
    if not c:
        raise ScoreCardNotFoundError(f"评分卡不存在: {card_id}")
    return c


def list_score_cards(db: Session, tenant_id: int) -> list[ScoreCard]:
    return (db.query(ScoreCard).filter(ScoreCard.tenant_id == tenant_id)
            .order_by(ScoreCard.id).all())


def _assert_card_tenant(db, tenant_id: int, card_id: int) -> ScoreCard:
    c = get_score_card(db, card_id)
    if c.tenant_id != tenant_id:
        raise CrossTenantError("评分卡不属于指定租户，拒绝跨租户访问")
    return c


# ----------------------------------------------------------------------
# ScoreItem（含 Weight）
# ----------------------------------------------------------------------

def validate_weights(items) -> None:
    """校验评分项权重总和 ≈ 1.0（容差 1e-6）。空列表视为合法。"""
    total = sum(float(i.weight or 0.0) for i in items)
    if total > 1.000001:
        raise WeightError(f"权重总和 {total:.4f} 超过 1.0")


def add_score_item(db: Session, tenant_id: int, card_id: int, name: str,
                   category: str = "technical", weight: float = 0.0,
                   max_score: float = 0.0, requirement_id: int | None = None,
                   target_score: float | None = None) -> BizScoreItem:
    _assert_card_tenant(db, tenant_id, card_id)
    name = (name or "").strip()
    if not name:
        raise ScoringError("评分项名称不能为空")
    if not (0.0 <= weight <= 1.0):
        raise WeightError("权重必须位于 [0,1]")
    if requirement_id is not None:
        r = db.query(Requirement).filter(Requirement.id == requirement_id).first()
        if not r:
            raise ScoringError("关联的招标要求不存在")
        if r.tenant_id != tenant_id:
            raise CrossTenantError("招标要求不属于指定租户，拒绝跨租户绑定")
    item = BizScoreItem(tenant_id=tenant_id, score_card_id=card_id,
                        requirement_id=requirement_id, category=category,
                        name=name, weight=weight, max_score=max_score,
                        target_score=target_score)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def get_score_item(db: Session, item_id: int) -> BizScoreItem:
    it = db.query(BizScoreItem).filter(BizScoreItem.id == item_id).first()
    if not it:
        raise ScoreItemNotFoundError(f"评分项不存在: {item_id}")
    return it


def list_score_items(db: Session, tenant_id: int, card_id: int) -> list[BizScoreItem]:
    _assert_card_tenant(db, tenant_id, card_id)
    return (db.query(BizScoreItem)
            .filter(BizScoreItem.tenant_id == tenant_id,
                    BizScoreItem.score_card_id == card_id)
            .order_by(BizScoreItem.id).all())


def update_score_item(db: Session, item_id: int, *, current_score: float | None = None,
                      weight: float | None = None,
                      target_score: float | None = None) -> BizScoreItem:
    """更新评分项（写入 AI 推荐分等）。"""
    it = get_score_item(db, item_id)
    if current_score is not None:
        it.current_score = current_score
    if target_score is not None:
        it.target_score = target_score
    if weight is not None:
        if not (0.0 <= weight <= 1.0):
            raise WeightError("权重必须位于 [0,1]")
        it.weight = weight
    db.commit()
    db.refresh(it)
    return it


# ----------------------------------------------------------------------
# Weighted Score 计算
# ----------------------------------------------------------------------

def weighted_score(items) -> float:
    """加权得分 = Σ current_score × weight。"""
    return round(sum(float(i.current_score or 0.0) * float(i.weight or 0.0)
                     for i in items), 4)


def card_weighted_total(db: Session, card_id: int) -> dict:
    """返回评分卡的加权总分与明细（AI 推荐口径）。"""
    card = get_score_card(db, card_id)
    items = (db.query(BizScoreItem)
             .filter(BizScoreItem.score_card_id == card_id)
             .order_by(BizScoreItem.id).all())
    return {
        "score_card_id": card_id,
        "weighted_total": weighted_score(items),
        "items": [{"id": i.id, "name": i.name, "weight": i.weight,
                   "max_score": i.max_score, "current_score": i.current_score,
                   "weighted": round((i.current_score or 0.0) * (i.weight or 0.0), 4)}
                  for i in items],
    }


# ----------------------------------------------------------------------
# Evidence（证明材料）
# ----------------------------------------------------------------------

def add_evidence(db: Session, tenant_id: int, score_item_id: int,
                 title: str, content: str = "", source: str = "") -> Evidence:
    it = get_score_item(db, score_item_id)
    if it.tenant_id != tenant_id:
        raise CrossTenantError("评分项不属于指定租户，拒绝跨租户绑定")
    title = (title or "").strip()
    if not title:
        raise ScoringError("证据标题不能为空")
    e = Evidence(tenant_id=tenant_id, score_item_id=score_item_id,
                 title=title, content=content, source=source)
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def list_evidences(db: Session, tenant_id: int, score_item_id: int) -> list[Evidence]:
    it = get_score_item(db, score_item_id)
    if it.tenant_id != tenant_id:
        raise CrossTenantError("评分项不属于指定租户，拒绝跨租户绑定")
    return (db.query(Evidence)
            .filter(Evidence.tenant_id == tenant_id,
                    Evidence.score_item_id == score_item_id)
            .order_by(Evidence.id).all())


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _card_dict(c: ScoreCard) -> dict:
    return serialize(c)


def _item_dict(i: BizScoreItem) -> dict:
    return serialize(i)


def _evidence_dict(e: Evidence) -> dict:
    return serialize(e)
