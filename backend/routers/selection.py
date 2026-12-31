"""Phase 35 — Product Selection & Indicator Matching HTTP 面（35.1–35.5）。

安全约束（与 Frozen SPEC §10/§11 一致）：
- 操作者身份取自服务端会话 ``require_password_current``；``created_by`` /
  ``reviewed_by`` / ``confirmed_by`` / ``selected_by`` 由 ``_operator`` 派生，
  **绝不取请求体**（``CLIENT_TRUSTED_SELECTION_ACTOR=0``）；
- 身份解析链：authenticated User → Identity Bridge → TenantUser → RBAC → 事务；
- 跨租户 ID 一律 404（不泄露存在性）；权限不足 403；生命周期冲突 409；参数非法 400；
- ``platform_admin`` 为系统级、不自动获得租户 ``selection.confirm``；
- 上游分析仅接受 CONFIRMED + TECHNICAL（§15 / ``DRAFT_ANALYSIS_AS_FORMAL_SELECTION_INPUT=0``）；
- 候选引用 canonical 产品并冻结品牌/型号/制造商；匹配/合规只落
  ``ProductRequirementMatch``，绝不写回 product master（Correction B）；
- 确认生成独立不可变 ``SelectedProductSnapshot``（UPDATE/DELETE=deny）；
- 报价溯源只引用同租户合法快照（``CROSS_TENANT_PRODUCT_LINK=0``）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

import selection_service as svc
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from models import ProductSelection, SelectedProductSnapshot, Tender, User
from legacy_tenant_http import resolve_tenant_for_user

router = APIRouter(tags=["product-selection"])


def _body(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return payload


def _req_int(body: dict, key: str) -> int:
    """REPAIR-47A-10：必填整型参数校验。

    此前 ``int(body.get("canonical_product_id"))`` / ``int(body.get("requirement_id"))``
    在缺字段时抛 ``TypeError: int() argument must be ... not 'NoneType'``，
    被兜底成 **500**（实测 add_candidate / matches 均复现）。缺参数是客户端错误，
    必须是 400，且要指明字段名。
    """
    raw = body.get(key)
    if raw in (None, ""):
        raise HTTPException(status_code=400, detail=f"{key} 必填")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"{key} 必须是整数：{raw}") from None
    if value <= 0:
        raise HTTPException(status_code=400, detail=f"{key} 必须是正整数：{raw}")
    return value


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
    if isinstance(exc, svc.SelectionTenancyError):
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, (svc.SelectionNotFoundError,)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (svc.SelectionLifecycleError, svc.SelectionConfirmError)):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, svc.SelectionValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="选型请求未通过服务端校验")


def _audit(db: Session, tenant_id: int, *, action: str, principal,
           entity_id: int | None = None, entity_type: str = "selection",
           detail: str = ""):
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type=entity_type, entity_id=entity_id,
        action=action, detail=detail)


# ----------------------------------------------------------------------
# 选型工作区 / 版本
# ----------------------------------------------------------------------

@router.post("/api/selections")
def ensure_selection(payload: Any = Body(default=None),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """确保/创建选型工作区（per tender 一个逻辑选型）。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    tender_id = int(body.get("tender_id"))
    try:
        s = svc.ensure_selection(db, tenant_id, tender_id,
                                 created_by=_operator(db, user),
                                 name=body.get("name"))
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=s.id, entity_type="selection",
               detail=f"tender#{tender_id}")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.selection_dict(db, s)


@router.get("/api/selections")
def list_selections(tenant_id: int = Query(default=None),
                    project_id: int = Query(default=None),
                    x_tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
                    limit: int = Query(default=50, ge=1, le=200),
                    offset: int = Query(default=0, ge=0),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """选型工作区列表（租户隔离 + 可选项目过滤 + 分页）。

    - tenant 由会话成员解析，client 传值仅作选择，不构成授权；
    - ``project_id`` 走 ``tenders.biz_project_id`` JOIN 过滤，不新增冗余列；
    - 未绑定身份或缺 ``selection.read`` → 403；跨租户数据天然不返回。
    """
    # 前端统一用 X-Tenant-ID 头；query 作为兼容入口，两者都只作「租户选择」。
    requested = tenant_id if tenant_id is not None else x_tenant_id
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    tid, principal, allowed = _actor(db, user, tenant_id, "selection.read")
    _require(tid, principal, allowed, "selection.read")
    query = db.query(ProductSelection).filter(ProductSelection.tenant_id == tid)
    if project_id is not None:
        query = (query.join(Tender, Tender.id == ProductSelection.tender_id)
                 .filter(Tender.biz_project_id == project_id))
    total = query.count()
    rows = (query.order_by(ProductSelection.id.desc())
            .offset(offset).limit(limit).all())
    return {"tenant_id": tid, "count": len(rows), "total": total,
            "limit": limit, "offset": offset,
            "items": [svc.selection_dict(db, s) for s in rows]}


@router.get("/api/selections/{selection_id}")
def get_selection(selection_id: int, tenant_id: int = Query(default=None),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid, principal, allowed = _actor(db, user, tenant_id, "selection.read")
    _require(tid, principal, allowed, "selection.read")
    try:
        s = svc.get_selection(db, tid, selection_id)
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.selection_dict(db, s)


@router.get("/api/selections/{selection_id}/versions")
def list_versions(selection_id: int, tenant_id: int = Query(default=None),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid, principal, allowed = _actor(db, user, tenant_id, "selection.read")
    _require(tid, principal, allowed, "selection.read")
    try:
        svc.get_selection(db, tid, selection_id)  # tenant 守卫：跨租户 → 404
        rows = svc.list_versions(db, tid, selection_id)
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return {"tenant_id": tid, "selection_id": selection_id,
            "count": len(rows),
            "items": [svc.version_dict(db, v) for v in rows]}


@router.get("/api/selections/{selection_id}/confirmed")
def authoritative_version(selection_id: int, tenant_id: int = Query(default=None),
                          user=Depends(require_password_current),
                          db: Session = Depends(get_db)):
    """权威选型版本 = 当前 CONFIRMED 版本（绝不取 latest，AUTHORITATIVE_SELECTION_GAP=0）。"""
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid, principal, allowed = _actor(db, user, tenant_id, "selection.read")
    _require(tid, principal, allowed, "selection.read")
    try:
        s = svc.get_selection(db, tid, selection_id)
        confirmed = svc.current_confirmed(db, tid, s.id)
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return {"tenant_id": tid, "selection_id": selection_id,
            "confirmed_version": svc.version_dict(db, confirmed) if confirmed else None}


@router.post("/api/selections/{selection_id}/versions")
def create_version(selection_id: int, payload: Any = Body(default=None),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """创建 DRAFT 选型版本（可绑定 CONFIRMED 上游分析版本）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    try:
        v = svc.create_version(
            db, tenant_id, selection_id, created_by=_operator(db, user),
            source_analysis_version_id=body.get("source_analysis_version_id"),
            note=body.get("note"))
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=v.id, entity_type="selection_version",
               detail=f"selection#{selection_id} v{v.version_no} DRAFT")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v, include_children=True)


@router.get("/api/selection-versions/{version_id}")
def get_version(version_id: int, tenant_id: int = Query(default=None),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid, principal, allowed = _actor(db, user, tenant_id, "selection.read")
    _require(tid, principal, allowed, "selection.read")
    try:
        v = svc.get_version(db, tid, version_id)
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v, include_children=True)


# ----------------------------------------------------------------------
# 需求（35.2 / Correction A）
# ----------------------------------------------------------------------

@router.post("/api/selection-versions/{version_id}/requirements")
def add_requirement(version_id: int, payload: Any = Body(default=None),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """建选型需求：仅引用上游 AnalysisItem（source_analysis_item_id），绝不写上游表。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    try:
        r = svc.add_requirement(
            db, tenant_id, version_id,
            source_analysis_item_id=body.get("source_analysis_item_id"),
            tender_requirement_id=body.get("tender_requirement_id"),
            normalized_requirement=body.get("normalized_requirement"),
            required_value=body.get("required_value"), unit=body.get("unit"),
            operator=body.get("operator"), enforcement=body.get("enforcement"),
            category=body.get("category"), provenance=body.get("provenance"))
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=r.id, entity_type="selection_requirement",
               detail=f"v{version_id}")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.requirement_dict(r)


@router.post("/api/selection-versions/{version_id}/build-requirements")
def build_requirements(version_id: int, payload: Any = Body(default=None),
                       user=Depends(require_password_current),
                       db: Session = Depends(get_db)):
    """从 CONFIRMED + TECHNICAL 分析版本批量拉取需求（server-validated）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    try:
        created = svc.build_requirements_from_analysis(
            db, tenant_id, version_id,
            analysis_version_id=int(body.get("analysis_version_id")))
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=version_id, entity_type="selection_requirement",
               detail=f"批量 {len(created)} 条 from analysis")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return {"tenant_id": tenant_id, "version_id": version_id,
            "count": len(created),
            "items": [svc.requirement_dict(r) for r in created]}


# ----------------------------------------------------------------------
# 候选（35.2）
# ----------------------------------------------------------------------

@router.post("/api/selection-versions/{version_id}/candidates")
def add_candidate(version_id: int, payload: Any = Body(default=None),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """加候选产品：引用 canonical 产品并冻结品牌/型号/制造商。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    try:
        c = svc.add_candidate(
            db, tenant_id, version_id,
            canonical_product_id=_req_int(body, "canonical_product_id"),
            created_by=_operator(db, user), source=body.get("source", "manual"))
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=c.id, entity_type="selection_candidate",
               detail=f"v{version_id} product#{body.get('canonical_product_id')}")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.candidate_dict(c)


# ----------------------------------------------------------------------
# 匹配引擎 / 证据（35.3）
# ----------------------------------------------------------------------

@router.post("/api/selection-versions/{version_id}/matches")
def upsert_match(version_id: int, payload: Any = Body(default=None),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    """建/更新匹配：deterministic 写 compliance_status；ai-assisted 仅写 ai_suggestion。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    try:
        m = svc.upsert_match(
            db, tenant_id, version_id,
            requirement_id=_req_int(body, "requirement_id"),
            candidate_id=_req_int(body, "candidate_id"),
            actual_value=body.get("actual_value"),
            comparison_operator=body.get("comparison_operator"),
            unit=body.get("unit"),
            evaluation_method=body.get("evaluation_method", "deterministic"),
            ai_suggestion=body.get("ai_suggestion"))
        _audit(db, tenant_id, action="evaluate", principal=principal,
               entity_id=m.id, entity_type="selection_match",
               detail=f"v{version_id} method={m.evaluation_method}")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.match_dict(m)


# ----------------------------------------------------------------------
# 人工复核（LEVEL1，35.4 / Correction C）
# ----------------------------------------------------------------------

@router.post("/api/selection-matches/{match_id}/review")
def review_match(match_id: int, payload: Any = Body(default=None),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    """LEVEL1 人工复核：形成正式 compliance_status；reviewed_by 服务端派生。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.review")
    _require(tenant_id, principal, allowed, "selection.review")
    try:
        m = svc.review_match(
            db, tenant_id, match_id, reviewed_by=_operator(db, user),
            status=body.get("status"), reason=body.get("reason"),
            evidence_ref=body.get("evidence_ref"),
            deviation=body.get("deviation"), risk=body.get("risk"))
        _audit(db, tenant_id, action="review", principal=principal,
               entity_id=m.id, entity_type="selection_match",
               detail=f"status={m.compliance_status} by {m.human_decision}")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.match_dict(m)


# ----------------------------------------------------------------------
# 生命周期 / 确认（35.4 / Correction C/D）
# ----------------------------------------------------------------------

@router.post("/api/selection-versions/{version_id}/submit")
def submit(version_id: int, payload: Any = Body(default=None),
           user=Depends(require_password_current),
           db: Session = Depends(get_db)):
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    try:
        v = svc.submit_for_review(db, tenant_id, version_id)
        _audit(db, tenant_id, action="submit", principal=principal,
               entity_id=v.id, detail=f"v{v.version_no} REVIEWING")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v)


@router.post("/api/selection-versions/{version_id}/confirm")
def confirm(version_id: int, payload: Any = Body(default=None),
            user=Depends(require_password_current),
            db: Session = Depends(get_db)):
    """LEVEL2 确认：REVIEWING→CONFIRMED 原子事务，生成不可变快照（server-derived confirmed_by）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.confirm")
    _require(tenant_id, principal, allowed, "selection.confirm")
    try:
        v = svc.confirm_version(
            db, tenant_id, version_id, confirmed_by=_operator(db, user),
            candidate_id=_req_int(body, "candidate_id"),
            rationale=body.get("rationale"))
        _audit(db, tenant_id, action="confirm", principal=principal,
               entity_id=v.id, detail=f"v{v.version_no} CONFIRMED by {v.confirmed_by}")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, v, include_children=True)


@router.post("/api/selection-versions/{version_id}/revision")
def create_revision(version_id: int, payload: Any = Body(default=None),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """改选：从 CONFIRMED 源派生新 DRAFT（源保持 CONFIRMED，绝不立即取代）。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    try:
        new = svc.create_revision(db, tenant_id, version_id,
                                  created_by=_operator(db, user),
                                  note=body.get("note"))
        _audit(db, tenant_id, action="revision", principal=principal,
               entity_id=new.id, detail=f"from v{version_id} → new v{new.version_no} DRAFT")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, new, include_children=True)


# ----------------------------------------------------------------------
# 快照（35.5 / Correction D）
# ----------------------------------------------------------------------

@router.get("/api/selected-snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: int, tenant_id: int = Query(default=None),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid, principal, allowed = _actor(db, user, tenant_id, "selection.read")
    _require(tid, principal, allowed, "selection.read")
    try:
        snap = (db.query(SelectedProductSnapshot)
                .filter_by(id=snapshot_id, tenant_id=tid).first())
        if snap is None:
            raise svc.SelectionTenancyError("快照不存在或不属于当前租户")
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return svc.snapshot_dict(snap)


@router.get("/api/selected-snapshots/{snapshot_id}/verify")
def verify_snapshot(snapshot_id: int, tenant_id: int = Query(default=None),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """快照可复算校验（不可变性证明，SELECTED_PRODUCT_SNAPSHOT_MUTATION=0）。"""
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid, principal, allowed = _actor(db, user, tenant_id, "selection.read")
    _require(tid, principal, allowed, "selection.read")
    try:
        return svc.verify_snapshot(db, tid, snapshot_id)
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc


# ----------------------------------------------------------------------
# 报价溯源（35.5 / A6）
# ----------------------------------------------------------------------

@router.post("/api/quote-items/{quote_item_id}/link-snapshot")
def link_quote_snapshot(quote_item_id: int, payload: Any = Body(default=None),
                        user=Depends(require_password_current),
                        db: Session = Depends(get_db)):
    """把选品快照关联到报价分项（历史报价复现依据 = 快照，而非 live 产品）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "selection.write")
    _require(tenant_id, principal, allowed, "selection.write")
    try:
        it = svc.link_quote_item_snapshot(
            db, tenant_id, quote_item_id, snapshot_id=int(body.get("snapshot_id")))
        _audit(db, tenant_id, action="link_quote_snapshot", principal=principal,
               entity_id=quote_item_id, entity_type="quote_item",
               detail=f"snapshot#{body.get('snapshot_id')}")
        db.commit()
    except svc.SelectionError as exc:
        raise _map_error(exc) from exc
    return {"ok": True, "quote_item_id": it.id,
            "selected_product_snapshot_id": it.selected_product_snapshot_id}
