"""V1.0-09 — 评分 + 策略域 REST 访问面（投标作战域 Phase 2a）。

TASK-015（Scoring）/ TASK-016（Tender Strategy）此前的服务层能力
（评分卡 / 评分项 / 证据 / 加权得分；投标策略 / SWOT）只有服务层 + MCP
工具暴露，无 HTTP 面。本文件补上 REST，供前端「评分拆解 / 投标策略」
闭环对接。

设计（对齐 V1.0-07 bidops 约定）：
- 挂在 main.py 认证保护之下（全部要求登录）。
- 租户隔离沿用服务层 CrossTenantError / NotFoundError：跨租户读资源一律
  404 不暴露存在性；list 按 tenant_id 路径过滤。
- 纯新增 router，不触碰 MCP 安全边界 / 现有业务 Router。
- 评分结果为 AI 推荐口径（≠ 人工最终确认，最终确认在 Result Pipeline）。

端点：
  ScoreCard
    GET    /api/tenants/{tid}/score-cards            列出租户评分卡
    POST   /api/tenants/{tid}/score-cards            创建评分卡
    GET    /api/score-cards/{card_id}                评分卡详情（?tenant_id=）
    GET    /api/score-cards/{card_id}/items          评分项列表（?tenant_id=）
    POST   /api/score-cards/{card_id}/items          新增评分项
    PATCH  /api/score-items/{item_id}                更新评分项（AI 推荐分/权重）
    GET    /api/score-cards/{card_id}/weighted       加权得分（?tenant_id=）
    GET    /api/score-items/{item_id}/evidences      证据列表（?tenant_id=）
    POST   /api/score-items/{item_id}/evidences      新增证据
  TenderStrategy
    GET    /api/tenants/{tid}/strategies             列出租户策略
    POST   /api/tenants/{tid}/strategies             创建策略
    GET    /api/strategies/{sid}                     策略详情（?tenant_id=）
    GET    /api/strategies/{sid}/swot                SWOT 聚合（?tenant_id=）
    POST   /api/strategies/{sid}/opportunities       新增机会
    POST   /api/strategies/{sid}/risks               新增风险
    POST   /api/strategies/{sid}/strengths           新增优势
    POST   /api/strategies/{sid}/weaknesses          新增劣势
    POST   /api/strategies/{sid}/swot/from-score-card Phase 12.3：由评分卡确定性生成 SWOT
                                                     （评分驱动策略，provenance=score_item）
    POST   /api/strategies/{sid}/submit               Phase 12.5a：提交评审（落 submitted 快照）
    POST   /api/strategies/{sid}/approve              人工批准（仅此路径可 approved，须带 created_by）
    POST   /api/strategies/{sid}/reject               驳回（须说明理由，可修订后重提）
    GET    /api/strategies/{sid}/versions             策略版本快照列表（?tenant_id=）
    GET    /api/strategies/{sid}/approved-version     最近已批准版本（无则 null）
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db, serialize
from enterprise import CrossTenantError
from tender import TenderNotFoundError
from scoring import (
    ScoringError,
    ScoreCardNotFoundError,
    ScoreItemNotFoundError,
    WeightError,
    add_evidence,
    add_score_item,
    card_weighted_total,
    create_score_card,
    get_score_card,
    get_score_item,
    list_evidences,
    list_score_cards,
    list_score_items,
    update_score_item,
)
from strategy import (
    HIGH_WEIGHT_THRESHOLD,
    StrategyError,
    StrategyNotFoundError,
    add_opportunity,
    add_risk,
    add_strength,
    add_weakness,
    create_strategy,
    generate_swot_from_score_card,
    get_strategy,
    get_strategy_swot,
    list_strategies,
    list_strategy_versions,
    latest_approved_version,
    approve_strategy,
    reject_strategy,
    submit_strategy,
)

router = APIRouter(prefix="/api", tags=["bidops-scoring-strategy"])

_NOT_FOUND = (ScoreCardNotFoundError, ScoreItemNotFoundError,
              StrategyNotFoundError, TenderNotFoundError)


def _err(e: Exception) -> HTTPException:
    """评分/策略域错误 → HTTP 映射（跨租户/不存在 → 404 不暴露存在性）。"""
    if isinstance(e, CrossTenantError):
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    if isinstance(e, _NOT_FOUND):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, (ScoringError, StrategyError, WeightError)):
        return HTTPException(status_code=400, detail=str(e))
    return HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------- ScoreCard

@router.get("/tenants/{tenant_id}/score-cards")
def list_score_card_api(tenant_id: int, db: Session = Depends(get_db)):
    try:
        return [serialize(c) for c in list_score_cards(db, tenant_id)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/score-cards")
def create_score_card_api(tenant_id: int, payload: dict = Body(...),
                          db: Session = Depends(get_db)):
    try:
        c = create_score_card(
            db, tenant_id,
            tender_id=payload.get("tender_id"),
            name=payload.get("name", ""),
            description=payload.get("description", ""),
            total_score=payload.get("total_score", 100.0),
        )
        return serialize(c)
    except Exception as e:
        raise _err(e)


@router.get("/score-cards/{card_id}")
def get_score_card_api(card_id: int, tenant_id: int = Query(...),
                       db: Session = Depends(get_db)):
    try:
        c = get_score_card(db, card_id)
        if c.tenant_id != tenant_id:
            raise CrossTenantError("评分卡不属于该租户")
        return serialize(c)
    except Exception as e:
        raise _err(e)


@router.get("/score-cards/{card_id}/items")
def list_score_items_api(card_id: int, tenant_id: int = Query(...),
                         db: Session = Depends(get_db)):
    try:
        return [serialize(i) for i in list_score_items(db, tenant_id, card_id)]
    except Exception as e:
        raise _err(e)


@router.post("/score-cards/{card_id}/items")
def add_score_item_api(card_id: int, payload: dict = Body(...),
                       db: Session = Depends(get_db)):
    try:
        it = add_score_item(
            db, payload.get("tenant_id"), card_id,
            name=payload.get("name", ""),
            category=payload.get("category", "technical"),
            weight=payload.get("weight", 0.0),
            max_score=payload.get("max_score", 0.0),
            requirement_id=payload.get("requirement_id"),
            target_score=payload.get("target_score"),
        )
        return serialize(it)
    except Exception as e:
        raise _err(e)


@router.patch("/score-items/{item_id}")
def update_score_item_api(item_id: int, payload: dict = Body(...),
                          db: Session = Depends(get_db)):
    try:
        it = get_score_item(db, item_id)
        if it.tenant_id != payload.get("tenant_id"):
            raise CrossTenantError("评分项不属于该租户")
        body = {}
        if "current_score" in payload and payload["current_score"] is not None:
            body["current_score"] = payload["current_score"]
        if "target_score" in payload and payload["target_score"] is not None:
            body["target_score"] = payload["target_score"]
        if "weight" in payload and payload["weight"] is not None:
            body["weight"] = payload["weight"]
        updated = update_score_item(db, item_id, **body)
        return serialize(updated)
    except Exception as e:
        raise _err(e)


@router.get("/score-cards/{card_id}/weighted")
def weighted_total_api(card_id: int, tenant_id: int = Query(...),
                       db: Session = Depends(get_db)):
    try:
        c = get_score_card(db, card_id)
        if c.tenant_id != tenant_id:
            raise CrossTenantError("评分卡不属于该租户")
        return card_weighted_total(db, card_id)
    except Exception as e:
        raise _err(e)


@router.get("/score-items/{item_id}/evidences")
def list_evidences_api(item_id: int, tenant_id: int = Query(...),
                       db: Session = Depends(get_db)):
    try:
        return [serialize(e) for e in list_evidences(db, tenant_id, item_id)]
    except Exception as e:
        raise _err(e)


@router.post("/score-items/{item_id}/evidences")
def add_evidence_api(item_id: int, payload: dict = Body(...),
                     db: Session = Depends(get_db)):
    try:
        e = add_evidence(
            db, payload.get("tenant_id"), item_id,
            title=payload.get("title", ""),
            content=payload.get("content", ""),
            source=payload.get("source", ""),
        )
        return serialize(e)
    except Exception as e:
        raise _err(e)


# ---------------------------------------------------------------- Strategy

@router.get("/tenants/{tenant_id}/strategies")
def list_strategy_api(tenant_id: int, status: str | None = Query(None),
                      db: Session = Depends(get_db)):
    try:
        return [serialize(s) for s in list_strategies(db, tenant_id, status=status)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/strategies")
def create_strategy_api(tenant_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db)):
    try:
        s = create_strategy(
            db, tenant_id,
            tender_id=payload.get("tender_id"),
            name=payload.get("name", ""),
            summary=payload.get("summary", ""),
            competitive_strategy=payload.get("competitive_strategy", "balanced"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        return serialize(s)
    except Exception as e:
        raise _err(e)


@router.get("/strategies/{strategy_id}")
def get_strategy_api(strategy_id: int, tenant_id: int = Query(...),
                     db: Session = Depends(get_db)):
    try:
        s = get_strategy(db, strategy_id)
        if s.tenant_id != tenant_id:
            raise CrossTenantError("策略不属于该租户")
        return serialize(s)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/submit")
def submit_strategy_api(strategy_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db)):
    """Phase 12.5a — 提交评审（draft/rejected → submitted，落快照）。"""
    try:
        return serialize(submit_strategy(
            db, payload.get("tenant_id"), strategy_id,
            note=payload.get("note", ""), created_by=payload.get("created_by", "")))
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/approve")
def approve_strategy_api(strategy_id: int, payload: dict = Body(...),
                         db: Session = Depends(get_db)):
    """Phase 12.5a — 人工批准（submitted → approved，必须携带 created_by）。"""
    try:
        return serialize(approve_strategy(
            db, payload.get("tenant_id"), strategy_id,
            note=payload.get("note", ""), created_by=payload.get("created_by", "")))
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/reject")
def reject_strategy_api(strategy_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db)):
    """Phase 12.5a — 驳回（submitted → rejected，需说明理由）。"""
    try:
        return serialize(reject_strategy(
            db, payload.get("tenant_id"), strategy_id,
            reason=payload.get("reason", ""), created_by=payload.get("created_by", "")))
    except Exception as e:
        raise _err(e)


@router.get("/strategies/{strategy_id}/versions")
def list_strategy_versions_api(strategy_id: int, tenant_id: int = Query(...),
                               db: Session = Depends(get_db)):
    try:
        return [serialize(v) for v in
                list_strategy_versions(db, tenant_id, strategy_id)]
    except Exception as e:
        raise _err(e)


@router.get("/strategies/{strategy_id}/approved-version")
def approved_version_api(strategy_id: int, tenant_id: int = Query(...),
                         db: Session = Depends(get_db)):
    """最近一个**已批准**版本；不存在返回 null（下游据此 fail closed）。"""
    try:
        v = latest_approved_version(db, tenant_id, strategy_id)
        return serialize(v) if v else None
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/swot/from-score-card")
def generate_swot_api(strategy_id: int, payload: dict = Body(...),
                      db: Session = Depends(get_db)):
    """Phase 12.3 — 由评分卡确定性生成 SWOT（评分驱动策略，provenance=score_item）。"""
    try:
        return generate_swot_from_score_card(
            db, payload.get("tenant_id"), strategy_id,
            card_id=payload.get("card_id"),
            weight_threshold=payload.get("weight_threshold", HIGH_WEIGHT_THRESHOLD),
            created_by=payload.get("created_by", ""),
        )
    except Exception as e:
        raise _err(e)


@router.get("/strategies/{strategy_id}/swot")
def swot_api(strategy_id: int, tenant_id: int = Query(...),
             db: Session = Depends(get_db)):
    try:
        return get_strategy_swot(db, tenant_id, strategy_id)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/opportunities")
def add_opportunity_api(strategy_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db)):
    try:
        o = add_opportunity(
            db, payload.get("tenant_id"), strategy_id,
            content=payload.get("content", ""),
            source=payload.get("source", ""),
            score_item_id=payload.get("score_item_id"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        return serialize(o)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/risks")
def add_risk_api(strategy_id: int, payload: dict = Body(...),
                 db: Session = Depends(get_db)):
    try:
        r = add_risk(
            db, payload.get("tenant_id"), strategy_id,
            content=payload.get("content", ""),
            level=payload.get("level", "medium"),
            mitigation=payload.get("mitigation", ""),
            score_item_id=payload.get("score_item_id"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        return serialize(r)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/strengths")
def add_strength_api(strategy_id: int, payload: dict = Body(...),
                     db: Session = Depends(get_db)):
    try:
        s = add_strength(
            db, payload.get("tenant_id"), strategy_id,
            content=payload.get("content", ""),
            score_item_id=payload.get("score_item_id"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        return serialize(s)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/weaknesses")
def add_weakness_api(strategy_id: int, payload: dict = Body(...),
                     db: Session = Depends(get_db)):
    try:
        w = add_weakness(
            db, payload.get("tenant_id"), strategy_id,
            content=payload.get("content", ""),
            score_item_id=payload.get("score_item_id"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        return serialize(w)
    except Exception as e:
        raise _err(e)