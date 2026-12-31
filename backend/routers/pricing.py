"""Phase 34.3/34.4 — Pricing & Quote Engine HTTP 面（生命周期/锁定 + 提交快照）。

安全约束（与 SPEC §12/§13/§14 一致）：
- 操作者身份取自服务端会话 ``require_password_current``；
  ``created_by``/``reviewed_by``/``locked_by``/``submitted_by`` 由 ``_operator`` 派生，
  **绝不取请求体**（``CLIENT_TRUSTED_LOCK_ACTOR=0``）；
- 身份解析链：authenticated User → Identity Bridge → TenantUser → RBAC → 事务；
- 跨租户 ID 一律 404（不泄露存在性）；权限不足 403；生命周期冲突 409；参数非法 400；
- ``platform_admin`` 为系统级、不自动获得租户 ``quote.lock``；
- 绑定 PRICE 分析时只接受 CONFIRMED；DRAFT/PENDING_REVIEW 仅走只读预览端点
  （``DRAFT_ANALYSIS_AS_FORMAL_PRICE_INPUT=0``）；
- 锁定后版本只读（``LOCKED_VERSION_MUTATION=0``）；改价须 ``/revision`` 派生新 DRAFT，
  源 LOCKED 保持权威直至新版本被成功锁定（``AUTHORITATIVE_LOCKED_QUOTE_GAP=0``）。
"""
from __future__ import annotations

from typing import Any

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import quote_service as svc
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from models import User

router = APIRouter(tags=["pricing-quote-engine"])


def _body(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return payload


def _operator(db: Session, user) -> str:
    """服务端身份标签（外侧身份），不取请求体中的任何姓名字段。"""
    row = db.query(User).filter(User.id == user.id).first()
    if row is not None and row.username:
        return row.username
    return f"user:{user.id}"


def _actor(db: Session, user, requested, permission: str):
    """解析「会话租户 + 服务端身份主体 + 权限」三元组（fail closed）。"""
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    principal = resolve_principal(db, user.id, tenant_id)
    allowed = bool(principal is not None
                   and rbac_service.has_permission(
                       db, tenant_id, principal.id, permission))
    return tenant_id, principal, allowed


def _require(tenant_id, principal, allowed, permission: str):
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"缺少 {permission} 权限或未绑定身份主体")
    return tenant_id, principal


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.QuoteTenancyError):
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, svc.QuoteNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (svc.QuoteLifecycleError, svc.QuoteLockError)):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, svc.QuoteValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="quote 请求未通过服务端校验")


def _audit(db: Session, tenant_id: int, *, action: str, principal,
           entity_id: int | None = None, entity_type: str = "quote_version",
           detail: str = ""):
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type=entity_type, entity_id=entity_id,
        action=action, detail=detail)


# ----------------------------------------------------------------------
# 报价聚合 / 版本
# ----------------------------------------------------------------------

@router.post("/api/pricing/tenders/{tender_id}/quote")
def ensure_quote(tender_id: int, payload: Any = Body(default=None),
                 session_tenant: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    """确保/创建报价聚合（一 tender 一逻辑报价）。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    try:
        q = svc.get_or_create_quote(db, tenant_id, tender_id,
                                    created_by=_operator(db, user),
                                    currency=body.get("currency") or "CNY")
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=q.id, entity_type="quote",
               detail=f"tender#{tender_id}")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.quote_dict(db, q)


@router.get("/api/pricing/tenders/{tender_id}/quote")
def get_quote(tender_id: int, session_tenant: int = Depends(require_legacy_tenant),
              user=Depends(require_password_current),
              db: Session = Depends(get_db)):
    """报价摘要 + 当前 LOCKED 版本。"""
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "quote.read")
    _require(tenant_id, principal, allowed, "quote.read")
    try:
        svc.get_tender(db, tenant_id, tender_id)  # tenant 守卫：跨租户 tender → 404
        q = svc.get_quote(db, tenant_id, tender_id)
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    if q is None:
        return {"tenant_id": tenant_id, "tender_id": tender_id,
                "quote_id": None, "version_count": 0, "locked_version": None}
    return svc.quote_dict(db, q)


@router.post("/api/pricing/tenders/{tender_id}/quote-versions")
def create_version(tender_id: int, payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """创建 DRAFT 报价版本（+ 可选分项）。**不得**直接创建 LOCKED。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    if (body.get("status") or "").strip().upper() == "LOCKED":
        raise HTTPException(status_code=400,
                            detail="版本不得由写入侧直接置为 LOCKED（须经评审 + 锁定）")
    try:
        v = svc.create_draft_version(
            db, tenant_id, tender_id, created_by=_operator(db, user),
            items=body.get("items") or (),
            currency=body.get("currency") or "CNY",
            tax_mode=body.get("tax_mode") or "UNSET",
            default_tax_rate=body.get("default_tax_rate") or 0,
            ceiling_source=body.get("ceiling_source") or "NONE",
            ceiling_amount=body.get("ceiling_amount"),
            min_margin_pct=body.get("min_margin_pct"),
            note=body.get("note"))
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=v.id, detail=f"tender#{tender_id} v{v.version_no} DRAFT")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v, include_items=True)


@router.get("/api/pricing/tenders/{tender_id}/quote-versions")
def list_versions(tender_id: int, session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """append-only 版本历史。"""
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "quote.read")
    _require(tenant_id, principal, allowed, "quote.read")
    try:
        svc.get_tender(db, tenant_id, tender_id)  # tenant 守卫
        rows = svc.list_versions(db, tenant_id, tender_id)
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return {"tenant_id": tenant_id, "tender_id": tender_id, "count": len(rows),
            "items": [svc.version_dict(db, v) for v in rows]}


@router.get("/api/pricing/quote-versions/{version_id}")
def get_version(version_id: int, session_tenant: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    """版本详情（分项 + 计算结果 + provenance）。"""
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "quote.read")
    _require(tenant_id, principal, allowed, "quote.read")
    try:
        v = svc.get_version(db, tenant_id, version_id)
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v, include_items=True)


@router.get("/api/pricing/tenders/{tender_id}/quote-preview")
def preview(tender_id: int, analysis_version_id: int = Query(...),
            tax_mode: str = Query(default="EXCLUSIVE"),
            session_tenant: int = Depends(require_legacy_tenant),
            user=Depends(require_password_current),
            db: Session = Depends(get_db)):
    """**只读**预览：可传 DRAFT/PENDING_REVIEW/CONFIRMED 分析版本，但绝不写任何权威字段。"""
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "quote.read")
    _require(tenant_id, principal, allowed, "quote.read")
    try:
        return svc.preview_from_analysis(
            db, tenant_id, tender_id, analysis_version_id=analysis_version_id,
            tax_mode=tax_mode)
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc


# ----------------------------------------------------------------------
# 分项
# ----------------------------------------------------------------------

@router.post("/api/pricing/quote-versions/{version_id}/items")
def add_item(version_id: int, payload: Any = Body(default=None),
             session_tenant: int = Depends(require_legacy_tenant),
             user=Depends(require_password_current),
             db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    try:
        v = svc.get_version(db, tenant_id, version_id)
        it = svc.add_item(db, tenant_id, v, body, created_by=_operator(db, user))
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=it.id, entity_type="quote_item", detail=f"v{v.version_no}")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.item_dict(it)


@router.patch("/api/pricing/quote-items/{item_id}")
def edit_item(item_id: int, payload: Any = Body(default=None),
              session_tenant: int = Depends(require_legacy_tenant),
              user=Depends(require_password_current),
              db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    try:
        it = svc.edit_item(db, tenant_id, item_id, body)
        _audit(db, tenant_id, action="edit", principal=principal,
               entity_id=it.id, entity_type="quote_item", detail=it.name)
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.item_dict(it)


@router.delete("/api/pricing/quote-items/{item_id}")
def delete_item(item_id: int, session_tenant: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    try:
        svc.delete_item(db, tenant_id, item_id)
        _audit(db, tenant_id, action="delete", principal=principal,
               entity_id=item_id, entity_type="quote_item")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return {"ok": True}


# ----------------------------------------------------------------------
# 绑定 PRICE 分析 / 算价
# ----------------------------------------------------------------------

@router.post("/api/pricing/quote-versions/{version_id}/bind-analysis")
def bind_analysis(version_id: int, payload: Any = Body(default=None),
                  session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """绑定 **CONFIRMED** PRICE 分析版本为正式定价输入（草稿一律拒绝）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    av_id = body.get("analysis_version_id")
    if not av_id:
        raise HTTPException(status_code=400, detail="analysis_version_id 必填")
    links = [(int(a), int(b)) for a, b in (body.get("item_links") or [])]
    try:
        v = svc.bind_analysis(db, tenant_id, version_id,
                              analysis_version_id=int(av_id), item_links=links)
        _audit(db, tenant_id, action="bind_analysis", principal=principal,
               entity_id=v.id, detail=f"analysis_version#{av_id} CONFIRMED")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v, include_items=True)


@router.post("/api/pricing/quote-versions/{version_id}/calculate")
def calculate(version_id: int, payload: Any = Body(default=None),
              session_tenant: int = Depends(require_legacy_tenant),
              user=Depends(require_password_current),
              db: Session = Depends(get_db)):
    """服务端确定性算价并持久化结果/digest（LOCKED 版本只读）。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    try:
        result = svc.calculate(db, tenant_id, version_id, persist=True)
        _audit(db, tenant_id, action="calculate", principal=principal,
               entity_id=version_id, detail=result.get("digest", ""))
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return {"tenant_id": tenant_id, "quote_version_id": version_id, **result}


# ----------------------------------------------------------------------
# 生命周期
# ----------------------------------------------------------------------

@router.post("/api/pricing/quote-versions/{version_id}/submit")
def submit(version_id: int, payload: Any = Body(default=None),
           session_tenant: int = Depends(require_legacy_tenant),
           user=Depends(require_password_current),
           db: Session = Depends(get_db)):
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    try:
        v = svc.submit_for_review(db, tenant_id, version_id)
        _audit(db, tenant_id, action="submit", principal=principal,
               entity_id=v.id, detail=f"v{v.version_no} PENDING_REVIEW")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v)


@router.post("/api/pricing/quote-versions/{version_id}/review")
def review(version_id: int, payload: Any = Body(default=None),
           session_tenant: int = Depends(require_legacy_tenant),
           user=Depends(require_password_current),
           db: Session = Depends(get_db)):
    """评审通过/驳回。``reviewed_by`` 服务端派生，请求体同名键一律忽略。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.review")
    _require(tenant_id, principal, allowed, "quote.review")
    approve = bool(body.get("approve", True))
    try:
        v = svc.review(db, tenant_id, version_id, approve=approve,
                       reviewed_by=_operator(db, user), note=body.get("note"))
        _audit(db, tenant_id,
               action="review_approve" if approve else "review_reject",
               principal=principal, entity_id=v.id,
               detail=f"v{v.version_no} by {v.reviewed_by}")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v)


@router.post("/api/pricing/quote-versions/{version_id}/lock")
def lock(version_id: int, payload: Any = Body(default=None),
         session_tenant: int = Depends(require_legacy_tenant),
         user=Depends(require_password_current),
         db: Session = Depends(get_db)):
    """锁定报价版本。``locked_by`` 服务端派生（CLIENT_TRUSTED_LOCK_ACTOR=0）。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.lock")
    if not allowed:
        raise HTTPException(status_code=403,
                            detail="缺少 quote.lock 权限或未绑定身份主体")
    try:
        v = svc.lock_version(db, tenant_id, version_id,
                             locked_by=_operator(db, user))
        _audit(db, tenant_id, action="lock", principal=principal,
               entity_id=v.id, detail=f"v{v.version_no} LOCKED by {v.locked_by}")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v, include_items=True)


@router.post("/api/pricing/quote-versions/{version_id}/revision")
def create_revision(version_id: int, payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """改价：从 LOCKED 版本派生新 DRAFT，源保持 LOCKED（绝不立即取代）。

    仅当新版本被成功锁定（lock 事务内原子 supersede 旧 LOCKED）时源才变 SUPERSEDED；
    若新版本锁定失败，源 LOCKED 不变，权威报价无空窗。
    """
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    try:
        v = svc.create_revision(db, tenant_id, version_id,
                                created_by=_operator(db, user),
                                note=body.get("note"))
        _audit(db, tenant_id, action="revision", principal=principal,
               entity_id=v.id, detail=f"from v{version_id} → new v{v.version_no} DRAFT")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v, include_items=True)


# ----------------------------------------------------------------------
# 提交价格快照（34.4）
# ----------------------------------------------------------------------

@router.post("/api/pricing/quote-versions/{version_id}/snapshot")
def create_snapshot(version_id: int, payload: Any = Body(default=None),
                    session_tenant: int = Depends(require_legacy_tenant),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """生成提交价格快照（仅 LOCKED）；``submitted_by`` 服务端派生。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.snapshot")
    _require(tenant_id, principal, allowed, "quote.snapshot")
    try:
        out = svc.create_snapshot(db, tenant_id, version_id,
                                  submitted_by=_operator(db, user),
                                  project_id=body.get("project_id"))
        snap = out["snapshot"]
        _audit(db, tenant_id, action="snapshot", principal=principal,
               entity_id=snap.id, entity_type="quote_snapshot",
               detail=f"v{version_id} digest={out['digest'][:16]}")
        db.commit()
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc
    return {"snapshot_id": snap.id, "snapshot_no": snap.snapshot_no,
            "project_id": snap.project_id, "quote_version_id": out["quote_version_id"],
            "digest": out["digest"], "submitted_by": snap.submitted_by,
            "submitted_at": snap.submitted_at}


@router.get("/api/pricing/quote-versions/{version_id}/snapshot/verify")
def verify_snapshot(version_id: int, snapshot_id: int = Query(...),
                    session_tenant: int = Depends(require_legacy_tenant),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """快照可复算校验（不可变性证明）。"""
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "quote.read")
    _require(tenant_id, principal, allowed, "quote.read")
    try:
        return svc.verify_snapshot(db, tenant_id, snapshot_id)
    except svc.QuoteError as exc:
        raise _map_error(exc) from exc


# ----------------------------------------------------------------------
# PR-01：多供应商横向比较（只读，不改任何金额）
# ----------------------------------------------------------------------

@router.get("/api/pricing/quote-versions/{version_id}/comparison")
def compare_quotes(version_id: int,
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """同一产品下多供应商报价横向比较。

    最低价只做**提示**，不产生任何自动选择；技术偏差与报价缺失作为风险单列。
    金额用 Decimal 计算（与 quote_service 一致），不混币种求和。
    """
    from decimal import Decimal, ROUND_HALF_UP
    from models import ProductSpec, QuoteItem, Supplier, Product

    tenant_id, principal, allowed = _actor(db, user, session_tenant, "quote.read")
    _require(tenant_id, principal, allowed, "quote.read")
    version = svc.get_version(db, tenant_id, version_id)

    items = (db.query(QuoteItem)
             .filter(QuoteItem.tenant_id == tenant_id,
                     QuoteItem.quote_version_id == version.id)
             .order_by(QuoteItem.line_no).all())
    sup_names = {s.id: s.name for s in db.query(Supplier).filter(
        Supplier.tenant_id == tenant_id).all()}
    spec_by_product: dict[int, list] = {}
    for spec in (db.query(ProductSpec)
                 .filter(ProductSpec.tenant_id == tenant_id,
                         ProductSpec.product_id.in_([i.product_id for i in items if i.product_id]))
                 .all()):
        spec_by_product.setdefault(spec.product_id, []).append(spec)

    def money(v) -> Decimal:
        return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    groups: dict[str, dict] = {}
    for it in items:
        key = str(it.product_id or it.name)
        g = groups.setdefault(key, {"product_id": it.product_id, "name": it.name,
                                    "currency": version.currency, "offers": []})
        subtotal = money(Decimal(str(it.quantity or 0)) * Decimal(str(it.unit_cost or 0)))
        specs = spec_by_product.get(it.product_id or -1, [])
        deviations = [s.spec_name for s in specs
                      if (s.match_status or "") in ("偏差", "不满足", "未提供")]
        pending = [s.spec_name for s in specs
                   if (s.match_status or "") in (None, "", "待确认")]
        risks = []
        if deviations:
            risks.append(f"技术负偏差：{'、'.join(deviations)}")
        if pending:
            risks.append(f"参数待确认：{'、'.join(pending)}")
        if not it.quote_valid_until:
            risks.append("缺少报价有效期")
        if it.lead_time_days is None:
            risks.append("缺少交期")
        g["offers"].append({
            "item_id": it.id, "line_no": it.line_no,
            "supplier_id": it.supplier_id,
            "supplier_name": sup_names.get(it.supplier_id) or "未指定",
            "unit_cost": money(it.unit_cost), "quantity": str(it.quantity),
            "subtotal": subtotal, "lead_time_days": it.lead_time_days,
            "quote_valid_until": it.quote_valid_until,
            "supplier_quote_ref": it.supplier_quote_ref,
            "deviations": deviations, "pending": pending, "risks": risks,
        })

    out = []
    for g in groups.values():
        offers = sorted(g["offers"], key=lambda o: Decimal(str(o["subtotal"])))
        if offers:
            offers[0]["lowest"] = True
            for o in offers[1:]:
                o["lowest"] = False
        g["offers"] = offers
        g["supplier_count"] = len({o["supplier_id"] for o in offers})
        g["risk_count"] = sum(1 for o in offers if o["risks"])
        out.append(g)
    return {"version_id": version.id, "currency": version.currency,
            "status": version.status, "groups": out}


@router.post("/api/pricing/quote-versions/{version_id}/choose")
def choose_offer(version_id: int, payload: Any = Body(default=None),
                 session_tenant: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    """人工选定一条供应商报价（不影响金额，只落"选了谁 + 为什么"）。

    不自动选最低价；理由必填；锁定后不可改选（需走既有 revision 派生新版本）。
    """
    from models import QuoteItem

    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "quote.write")
    _require(tenant_id, principal, allowed, "quote.write")
    version = svc.get_version(db, tenant_id, version_id)
    if str(version.status) == "LOCKED":
        raise HTTPException(status_code=409,
                            detail="版本已锁定，改选需先派生新版本（revision）")

    item_id = body.get("item_id")
    reason = (body.get("reason") or "").strip()
    if not item_id:
        raise HTTPException(status_code=400, detail="请选择报价单（item_id）")
    if not reason:
        raise HTTPException(status_code=400, detail="请填写选择理由")

    item = db.query(QuoteItem).filter(
        QuoteItem.id == int(item_id),
        QuoteItem.tenant_id == tenant_id,
        QuoteItem.quote_version_id == version.id).first()
    if item is None:
        raise HTTPException(status_code=404, detail="报价单不存在或不属于该版本")

    version.chosen_item_id = item.id
    version.chosen_reason = reason[:500]
    version.chosen_by = _operator(db, user)
    version.chosen_at = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
    _audit(db, tenant_id, action="choose", principal=principal,
           entity_id=version.id, entity_type="quote_version",
           detail=f"item#{item.id} supplier#{item.supplier_id}")
    db.commit()
    return svc.version_dict(db, version)
