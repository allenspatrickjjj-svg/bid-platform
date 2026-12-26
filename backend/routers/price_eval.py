"""价格评分模拟 API（PRICE_EVALUATION_01）。

本期只做「按给定规则算分」，不写库、不改报价：
输入最高限价/成本/拟报价/竞争报价/规则 → 输出基准价、偏差率、得分、毛利、敏感度。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

import price_evaluation as pe
import price_export as px
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant
from router_errors import domain_error
from safe_errors import internal_error

router = APIRouter(prefix="/api/price-eval", tags=["price-eval"])


def _authz(db: Session, tenant_id: int, user, permission: str) -> None:
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(403, "未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限")


@router.get("/methods")
def methods_api(tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    _authz(db, tenant_id, user, "project.read")
    return {
        "methods": [
            {"code": "lowest", "name": "最低有效报价为基准", "note": "得分=满分×基准价/报价"},
            {"code": "average", "name": "有效报价算术平均为基准", "note": "按偏差率扣分"},
            {"code": "trimmed_average", "name": "去极值平均（≥3 家）", "note": "去掉最高最低后平均"},
            {"code": "deduction", "name": "自定义扣分公式", "note": "每偏离 1% 扣指定分，可设上下限"},
        ],
        "notice": "所有方法均按输入规则计算；未给竞争报价时结果为情景模拟。",
    }


@router.get("/projects/{project_id}/context")
def project_context_api(project_id: int,
                        tenant_id: int = Depends(require_legacy_tenant),
                        db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    """从项目真实数据带出最高限价、价格分值与招标规则原文。"""
    from models import BizProject, BizScoreItem, Requirement, ScoreCard, Tender

    _authz(db, tenant_id, user, "project.read")
    project = (db.query(BizProject)
               .filter(BizProject.id == project_id,
                       BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise HTTPException(404, "项目不存在或不属于当前租户")

    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == project_id).first())
    cards = (db.query(ScoreCard)
             .filter(ScoreCard.tenant_id == tenant_id,
                     ScoreCard.tender_id == (tender.id if tender else -1)).all())
    # 优先取名称含「报价」的评分项（通常就是价格分），其次价格类别
    price_item = None
    candidates = []
    for card in cards:
        for it in (db.query(BizScoreItem)
                   .filter(BizScoreItem.tenant_id == tenant_id,
                           BizScoreItem.score_card_id == card.id).all()):
            if (getattr(it, "category", "") == "price") or ("价格" in (it.name or "")) \
                    or ("报价" in (it.name or "")):
                candidates.append(it)
    if candidates:
        price_item = next((i for i in candidates if "报价" in (i.name or "")), candidates[0])

    rule_text = ""
    if price_item and price_item.requirement_id:
        req = (db.query(Requirement)
               .filter(Requirement.id == price_item.requirement_id,
                       Requirement.tenant_id == tenant_id).first())
        rule_text = (req.content if req else "") or ""

    max_price = None
    max_price_unit = None
    if tender and tender.budget:
        raw = float(tender.budget)
        # 解析器把金额规范成「万元」；小于 10000 视为万元并换算成元
        if raw < 10000:
            max_price = f"{raw * 10000:.2f}"
            max_price_unit = "元（原值 %.3f 万元）" % raw
        else:
            max_price = f"{raw:.2f}"
            max_price_unit = "元"

    return {
        "project": {"id": project.id, "name": project.name, "code": project.code},
        "max_price": max_price,
        "max_price_unit": max_price_unit,
        "price_score": float(price_item.max_score) if price_item else None,
        "price_item_name": price_item.name if price_item else None,
        "rule_text": rule_text,
        "rule_confirmed": False,
        "note": "规则原文来自招标资料导入结果，须人工核对后再用于测算。",
    }


@router.post("/simulate")
def simulate_api(payload: dict = Body(default=None),
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    _authz(db, tenant_id, user, "project.read")
    try:
        return pe.simulate(payload or {})
    except pe.PriceRuleError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-17：脱敏（原为 HTTPException(500, str(exc))）。
        # PriceRuleError 已覆盖全部入参/规则错误（实测 5 组非法入参均 400），
        # 走到这里的是真正未预期异常，不得把原文回显。
        raise internal_error(exc, event="price_eval.simulate")


@router.post("/curve")
def curve_api(payload: dict = Body(default=None),
              tenant_id: int = Depends(require_legacy_tenant),
              db: Session = Depends(get_db),
              user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        body = payload or {}
        return px.compute_curve(body,
                                points=int(body.get("points") or 21),
                                low=body.get("range_low"), high=body.get("range_high"))
    except pe.PriceRuleError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-18：原为 ``400 + str(exc)``。这会把 ``_authz`` 抛出的
        # HTTPException(403) 一并吞掉改写成 400（授权拒绝被降级），也会把
        # 未预期缺陷当客户端错误并回显原文。改走统一映射。
        raise domain_error(exc) from exc


@router.get("/projects/{project_id}/quotes")
def quotes_api(project_id: int,
               tenant_id: int = Depends(require_legacy_tenant),
               db: Session = Depends(get_db),
               user=Depends(require_password_current)):
    _authz(db, tenant_id, user, "project.read")
    return px.formal_quotes(db, tenant_id, project_id)


@router.post("/projects/{project_id}/export.xlsx")
def export_xlsx_api(project_id: int, payload: dict = Body(default=None),
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    import re
    from urllib.parse import quote

    from fastapi import Response

    _authz(db, tenant_id, user, "project.read")
    try:
        blob = px.build_xlsx(db, tenant_id, project_id, payload or {})
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-18：不得把未预期缺陷当 400 并回显原文（同上）。
        raise domain_error(exc) from exc
    name = (payload or {}).get("filename") or f"price-analysis-{project_id}"
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", name) or f"price-{project_id}"
    return Response(content=blob,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":
                             f'attachment; filename="{ascii_name}.xlsx"; '
                             f"filename*=UTF-8''{quote(name)}.xlsx"})


@router.post("/projects/{project_id}/export.pptx")
def export_pptx_api(project_id: int, payload: dict = Body(default=None),
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    import re
    from urllib.parse import quote

    from fastapi import Response

    _authz(db, tenant_id, user, "project.read")
    try:
        blob = px.build_pptx(db, tenant_id, project_id, payload or {})
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-18：同上（xlsx 路径）。
        raise domain_error(exc) from exc
    name = (payload or {}).get("filename") or f"price-analysis-{project_id}"
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", name) or f"price-{project_id}"
    return Response(content=blob,
                    media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                    headers={"Content-Disposition":
                             f'attachment; filename="{ascii_name}.pptx"; '
                             f"filename*=UTF-8''{quote(name)}.pptx"})
