"""V1.0-09 — 评分 + 策略域 REST 访问面（投标作战域 Phase 2a）。

TASK-015（Scoring）/ TASK-016（Tender Strategy）此前的服务层能力
（评分卡 / 评分项 / 证据 / 加权得分；投标策略 / SWOT）只有服务层 + MCP
工具暴露，无 HTTP 面。本文件补上 REST，供前端「评分拆解 / 投标策略」
闭环对接。

安全模型（TASK-SECURITY-001-C1 修正）
------------------------------------
- 全路由仅经 main.py 全局 ``require_password_current``（认证）。
- 在每条路由内部，**客户端 tenant_id 仅为「选择项」**，绝不授权：
  已认证 User → 服务端成员关系校验 ``resolve_tenant_for_user``
  → 身份桥 ``resolve_principal``（TenantUser）
  → 既有 RBAC ``has_permission`` → 资源 scope。
- 权限点全部取自既有权限目录（``rbac.SYSTEM_PERMISSIONS``），不发明新字符串：
  读 → ``tender.read``；评分写 → ``tender.write``；策略写 → ``strategy.write``。
- 服务层 ``CrossTenantError`` / 资源 mismatched 仍作为纵深防御（→ 404 不暴露存在性）。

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
    POST   /api/strategies/{sid}/submit               Phase 12.5a：提交评审
    POST   /api/strategies/{sid}/approve              人工批准（须带 created_by）
    POST   /api/strategies/{sid}/reject               驳回
    GET    /api/strategies/{sid}/versions             策略版本快照列表（?tenant_id=）
    GET    /api/strategies/{sid}/approved-version     最近已批准版本（无则 null）
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from auth import require_password_current
from database import get_db, serialize
from enterprise import CrossTenantError
from identity_bridge import resolve_principal
from legacy_tenant_http import resolve_tenant_for_user
from tender import TenderNotFoundError
import rbac as rbac_service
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

def _points_to_weight(payload: dict) -> tuple[float, float]:
    """业务分值 → 归一化权重。

    业务人员填的是「分值」（0~100，如 12 / 4.5 / 22.5）；模型 weight 是 0~1 的
    归一化权重。两者必须显式区分，且用 Decimal 换算避免 0.1*3 之类的浮点误差。
    """
    from decimal import Decimal, InvalidOperation

    if payload.get("points") in (None, ""):
        return float(payload.get("weight", 0.0) or 0.0), float(payload.get("max_score", 0.0) or 0.0)
    try:
        pts = Decimal(str(payload["points"]))
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(400, "分值必须是数字") from exc
    if pts < 0:
        raise HTTPException(400, "分值不能为负")
    if pts > 100:
        raise HTTPException(400, "单项分值不能超过 100")
    # 满分留空时按分值兜底：业务上「12 分」通常既是分值也是满分，
    # 避免 weight=0.12 而 max_score=0 的漂移在确认阶段才炸出来。
    declared = Decimal(str(payload.get("max_score") or 0))
    return float(pts / Decimal(100)), float(declared if declared > 0 else pts)



_NOT_FOUND = (ScoreCardNotFoundError, ScoreItemNotFoundError,
              StrategyNotFoundError, TenderNotFoundError)


def _err(e: Exception) -> HTTPException:
    from safe_errors import internal_error
    """评分/策略域错误 → HTTP 映射（跨租户/不存在 → 404 不暴露存在性）。

    注意：授权阶段抛出的 HTTPException（403/404）已是最终语义，必须原样透传，
    不得被此处兜底包装成 500。
    """
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, CrossTenantError):
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    if isinstance(e, _NOT_FOUND):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, (ScoringError, StrategyError, WeightError)):
        return HTTPException(status_code=400, detail=str(e))
    return internal_error(e)


def _audit(db: Session, tenant_id: int, user, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 42：评分/策略域写审计（统一入口，主体取身份桥）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


def _authorize(db: Session, user, requested, permission: str) -> int:
    """Canonical 授权链（fail closed）。

    已认证 User
    → ``resolve_tenant_for_user`` 校验该用户**确实所属**的租户（客户端 tenant_id
      仅为选择项，非成员 → 404）
    → ``resolve_principal`` 经身份桥解析 TenantUser（未绑定 → None）
    → ``rbac.has_permission`` 判定业务权限点
    → 返回已授权的租户 ID（== requested 当且仅当该用户确属该租户）。

    任一环节失败即拒绝：非成员 404、未绑定 403、无权限 403。
    """
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(status_code=403, detail=f"缺少 {permission} 权限")
    return tenant_id


# ---------------------------------------------------------------- ScoreCard

@router.get("/tenants/{tenant_id}/score-cards")
def list_score_card_api(tenant_id: int, db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        return [serialize(c) for c in list_score_cards(db, authorized)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/score-cards")
def create_score_card_api(tenant_id: int, payload: dict = Body(...),
                          db: Session = Depends(get_db),
                          user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, tenant_id, "tender.write")
        c = create_score_card(
            db, authorized,
            tender_id=payload.get("tender_id"),
            name=payload.get("name", ""),
            description=payload.get("description", ""),
            total_score=payload.get("total_score", 100.0),
        )
        _audit(db, authorized, user, entity_type="score_card", action="create",
               entity_id=c.id, detail=f"tender={payload.get('tender_id')}")
        return serialize(c)
    except Exception as e:
        raise _err(e)


@router.get("/score-cards/{card_id}")
def get_score_card_api(card_id: int, tenant_id: int = Query(...),
                       db: Session = Depends(get_db),
                       user=Depends(require_password_current)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        c = get_score_card(db, card_id)
        if c.tenant_id != authorized:
            raise CrossTenantError("评分卡不属于该租户")
        return serialize(c)
    except Exception as e:
        raise _err(e)


@router.get("/score-cards/{card_id}/items")
def list_score_items_api(card_id: int, tenant_id: int = Query(...),
                         db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        return [serialize(i) for i in list_score_items(db, authorized, card_id)]
    except Exception as e:
        raise _err(e)


@router.post("/score-cards/{card_id}/items")
def add_score_item_api(card_id: int, payload: dict = Body(...),
                       db: Session = Depends(get_db),
                       user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "tender.write")
        it = add_score_item(
            db, authorized, card_id,
            name=payload.get("name", ""),
            category=payload.get("category", "technical"),
            weight=(_w := _points_to_weight(payload))[0],
            max_score=_w[1],
            requirement_id=payload.get("requirement_id"),
            target_score=payload.get("target_score"),
        )
        _audit(db, authorized, user, entity_type="score_item", action="create",
               entity_id=it.id, detail=f"card={card_id}")
        return serialize(it)
    except Exception as e:
        raise _err(e)


@router.patch("/score-items/{item_id}")
def update_score_item_api(item_id: int, payload: dict = Body(...),
                          db: Session = Depends(get_db),
                          user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "tender.write")
        it = get_score_item(db, item_id)
        if it.tenant_id != authorized:
            raise CrossTenantError("评分项不属于该租户")
        body = {}
        if "current_score" in payload and payload["current_score"] is not None:
            body["current_score"] = payload["current_score"]
        if "target_score" in payload and payload["target_score"] is not None:
            body["target_score"] = payload["target_score"]
        if "weight" in payload and payload["weight"] is not None:
            body["weight"] = payload["weight"]
        updated = update_score_item(db, item_id, **body)
        _audit(db, authorized, user, entity_type="score_item", action="update",
               entity_id=updated.id, detail=",".join(sorted(body)) or "no-field")
        return serialize(updated)
    except Exception as e:
        raise _err(e)


@router.get("/score-cards/{card_id}/weighted")
def weighted_total_api(card_id: int, tenant_id: int = Query(...),
                       db: Session = Depends(get_db),
                       user=Depends(require_password_current)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        c = get_score_card(db, card_id)
        if c.tenant_id != authorized:
            raise CrossTenantError("评分卡不属于该租户")
        return card_weighted_total(db, card_id)
    except Exception as e:
        raise _err(e)


@router.get("/score-items/{item_id}/evidences")
def list_evidences_api(item_id: int, tenant_id: int = Query(...),
                       db: Session = Depends(get_db),
                       user=Depends(require_password_current)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        return [serialize(e) for e in list_evidences(db, authorized, item_id)]
    except Exception as e:
        raise _err(e)


@router.post("/score-items/{item_id}/evidences")
def add_evidence_api(item_id: int, payload: dict = Body(...),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "tender.write")
        e = add_evidence(
            db, authorized, item_id,
            title=payload.get("title", ""),
            content=payload.get("content", ""),
            source=payload.get("source", ""),
        )
        _audit(db, authorized, user, entity_type="score_evidence", action="create",
               entity_id=e.id, detail=f"item={item_id}")
        return serialize(e)
    except Exception as e:
        raise _err(e)


# ---------------------------------------------------------------- Strategy

@router.get("/tenants/{tenant_id}/strategies")
def list_strategy_api(tenant_id: int, status: str | None = Query(None),
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        return [serialize(s) for s in list_strategies(db, authorized, status=status)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/strategies")
def create_strategy_api(tenant_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, tenant_id, "strategy.write")
        s = create_strategy(
            db, authorized,
            tender_id=payload.get("tender_id"),
            name=payload.get("name", ""),
            summary=payload.get("summary", ""),
            competitive_strategy=payload.get("competitive_strategy", "balanced"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        _audit(db, authorized, user, entity_type="tender_strategy", action="create",
               entity_id=s.id, detail=f"tender={payload.get('tender_id')}")
        return serialize(s)
    except Exception as e:
        raise _err(e)


@router.get("/strategies/{strategy_id}")
def get_strategy_api(strategy_id: int, tenant_id: int = Query(...),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        s = get_strategy(db, strategy_id)
        if s.tenant_id != authorized:
            raise CrossTenantError("策略不属于该租户")
        return serialize(s)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/submit")
def submit_strategy_api(strategy_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    """Phase 12.5a — 提交评审（draft/rejected → submitted，落快照）。"""
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "strategy.write")
        row = submit_strategy(
            db, authorized, strategy_id,
            note=payload.get("note", ""), created_by=payload.get("created_by", ""))
        _audit(db, authorized, user, entity_type="tender_strategy", action="submit",
               entity_id=strategy_id)
        return serialize(row)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/approve")
def approve_strategy_api(strategy_id: int, payload: dict = Body(...),
                         db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    """Phase 12.5a — 人工批准（submitted → approved，必须携带 created_by）。"""
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "strategy.write")
        row = approve_strategy(
            db, authorized, strategy_id,
            note=payload.get("note", ""), created_by=payload.get("created_by", ""))
        _audit(db, authorized, user, entity_type="tender_strategy", action="approve",
               entity_id=strategy_id)
        return serialize(row)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/reject")
def reject_strategy_api(strategy_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    """Phase 12.5a — 驳回（submitted → rejected，需说明理由）。"""
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "strategy.write")
        row = reject_strategy(
            db, authorized, strategy_id,
            reason=payload.get("reason", ""), created_by=payload.get("created_by", ""))
        _audit(db, authorized, user, entity_type="tender_strategy", action="reject",
               entity_id=strategy_id)
        return serialize(row)
    except Exception as e:
        raise _err(e)


@router.get("/strategies/{strategy_id}/versions")
def list_strategy_versions_api(strategy_id: int, tenant_id: int = Query(...),
                               db: Session = Depends(get_db),
                               user=Depends(require_password_current)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        return [serialize(v) for v in
                list_strategy_versions(db, authorized, strategy_id)]
    except Exception as e:
        raise _err(e)


@router.get("/strategies/{strategy_id}/approved-version")
def approved_version_api(strategy_id: int, tenant_id: int = Query(...),
                         db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    """最近一个**已批准**版本；不存在返回 null（下游据此 fail closed）。"""
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        v = latest_approved_version(db, authorized, strategy_id)
        return serialize(v) if v else None
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/swot/from-score-card")
def generate_swot_api(strategy_id: int, payload: dict = Body(...),
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    """Phase 12.3 — 由评分卡确定性生成 SWOT（评分驱动策略，provenance=score_item）。"""
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "strategy.write")
        swot = generate_swot_from_score_card(
            db, authorized, strategy_id,
            card_id=payload.get("card_id"),
            weight_threshold=payload.get("weight_threshold", HIGH_WEIGHT_THRESHOLD),
            created_by=payload.get("created_by", ""),
        )
        _audit(db, authorized, user, entity_type="tender_strategy",
               action="generate_swot", entity_id=strategy_id,
               detail=f"card={payload.get('card_id')}")
        return swot
    except Exception as e:
        raise _err(e)


@router.get("/strategies/{strategy_id}/swot")
def swot_api(strategy_id: int, tenant_id: int = Query(...),
             db: Session = Depends(get_db),
             user=Depends(require_password_current)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        authorized = _authorize(db, user, tenant_id, "tender.read")
        return get_strategy_swot(db, authorized, strategy_id)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/opportunities")
def add_opportunity_api(strategy_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "strategy.write")
        o = add_opportunity(
            db, authorized, strategy_id,
            content=payload.get("content", ""),
            source=payload.get("source", ""),
            score_item_id=payload.get("score_item_id"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        _audit(db, authorized, user, entity_type="strategy_swot", action="create_opportunity",
               entity_id=o.id, detail=f"strategy={strategy_id}")
        return serialize(o)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/risks")
def add_risk_api(strategy_id: int, payload: dict = Body(...),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "strategy.write")
        r = add_risk(
            db, authorized, strategy_id,
            content=payload.get("content", ""),
            level=payload.get("level", "medium"),
            mitigation=payload.get("mitigation", ""),
            score_item_id=payload.get("score_item_id"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        _audit(db, authorized, user, entity_type="strategy_swot", action="create_risk",
               entity_id=r.id, detail=f"strategy={strategy_id}")
        return serialize(r)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/strengths")
def add_strength_api(strategy_id: int, payload: dict = Body(...),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "strategy.write")
        s2 = add_strength(
            db, authorized, strategy_id,
            content=payload.get("content", ""),
            score_item_id=payload.get("score_item_id"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        _audit(db, authorized, user, entity_type="strategy_swot", action="create_strength",
               entity_id=s2.id, detail=f"strategy={strategy_id}")
        return serialize(s2)
    except Exception as e:
        raise _err(e)


@router.post("/strategies/{strategy_id}/weaknesses")
def add_weakness_api(strategy_id: int, payload: dict = Body(...),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    try:
        authorized = _authorize(db, user, payload.get("tenant_id"), "strategy.write")
        w = add_weakness(
            db, authorized, strategy_id,
            content=payload.get("content", ""),
            score_item_id=payload.get("score_item_id"),
            source_type=payload.get("source_type", "human"),
            source_ref=payload.get("source_ref", ""),
            created_by=payload.get("created_by", ""),
        )
        _audit(db, authorized, user, entity_type="strategy_swot", action="create_weakness",
               entity_id=w.id, detail=f"strategy={strategy_id}")
        return serialize(w)
    except Exception as e:
        raise _err(e)




def check_card_total(card, items) -> float:
    """正式确认前的一致性校验（纯函数，便于单测）。

    - 空矩阵拒绝
    - 分值合计必须等于卡片总分（不同计分制按 card.total_score，不写死 100）
    - 每项 weight 必须等于 max_score/100（防止历史手工误差污染正式结果）
    """
    from decimal import Decimal

    if not items:
        raise HTTPException(400, "评分矩阵为空，不能确认")
    actual = sum((Decimal(str(i.max_score or 0)) for i in items), Decimal(0))
    expected = Decimal(str(card.total_score or 100))
    if actual != expected:
        raise HTTPException(400, {
            "code": "SCORE_TOTAL_MISMATCH",
            "message": "评分项分值合计与评分卡总分不一致，不能正式确认",
            "expected": float(expected), "actual": float(actual),
            "delta": float(expected - actual), "items": len(items),
        })
    for it in items:
        if abs(float(it.weight or 0) - float(it.max_score or 0) / 100.0) > 1e-9:
            raise HTTPException(400, {
                "code": "SCORE_WEIGHT_DRIFT",
                "message": f"评分项「{it.name}」的权重与分值不一致（{it.weight} vs {it.max_score}/100）",
                "item_id": it.id,
            })
    return float(actual)

@router.get("/score-cards/{card_id}/completeness")
def card_completeness(card_id: int, tenant_id: int = Query(None),
                      user=Depends(require_password_current), db: Session = Depends(get_db)):
    """草稿阶段的总分完整性（只读，不阻止编辑）。"""
    card = get_score_card(db, card_id)
    _authorize(db, user, card.tenant_id, "tender.read")
    from decimal import Decimal

    items = list_score_items(db, card.tenant_id, card_id)
    actual = sum((Decimal(str(i.max_score or 0)) for i in items), Decimal(0))
    expected = Decimal(str(card.total_score or 100))
    return {"card_id": card_id, "status": card.status, "item_count": len(items),
            "expected_total": float(expected), "actual_total": float(actual),
            "delta": float(expected - actual), "complete": actual == expected,
            "is_percent_scale": float(expected) == 100.0}


@router.post("/score-cards/{card_id}/confirm")
def confirm_card(card_id: int, payload: dict = Body(default=None),
                 user=Depends(require_password_current), db: Session = Depends(get_db)):
    """正式确认：服务端重算总分，必须与评分规则要求的总分一致。

    草稿阶段不限制；确认阶段才硬校验（不同计分制按卡片 total_score 判定，
    不把「必须 100」写死成全局规则）。
    """
    from decimal import Decimal

    card = get_score_card(db, card_id)
    _authorize(db, user, card.tenant_id, "tender.write")
    if card.status == "active":
        return {"card_id": card_id, "status": "active", "idempotent": True}

    items = list_score_items(db, card.tenant_id, card_id)
    actual = check_card_total(card, items)
    card.status = "active"
    _audit(db, card.tenant_id, user, entity_type="score_card", action="confirm",
           detail=f"total={actual} items={len(items)}")
    db.commit()
    return {"card_id": card_id, "status": "active", "actual_total": actual}
