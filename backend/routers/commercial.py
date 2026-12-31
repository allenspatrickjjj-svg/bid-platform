"""Phase 37 — Commercial Terms HTTP 面。

安全约束（与 selection.py 守卫范式一致）：
- 操作者身份取自服务端会话 ``require_password_current``；``created_by`` /
  ``approved_by`` 由 ``_operator`` 派生，**绝不取请求体**；
- 身份解析链：authenticated User → Identity Bridge → TenantUser → RBAC → 事务；
- 跨租户 ID 一律 404（不泄露存在性）；权限不足 403；生命周期冲突 409；参数非法 400；
- 审批为服务端身份派生 + 须人工触发（前端 window.prompt 操作者），AI 不得直接批准。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import commercial_service as svc
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from models import User
from legacy_tenant_http import resolve_tenant_for_user

router = APIRouter(tags=["commercial"])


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
    if isinstance(exc, svc.CommercialTenancyError):
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, svc.CommercialNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, svc.CommercialLifecycleError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, svc.CommercialValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="商务条款请求未通过服务端校验")


def _audit(db: Session, tenant_id: int, *, action: str, principal,
           entity_id: int | None = None, entity_type: str = "commercial",
           detail: str = ""):
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type=entity_type, entity_id=entity_id,
        action=action, detail=detail)


# ----------------------------------------------------------------------
# 商务条款：保存 / 读取 / 提交 / 批准
# ----------------------------------------------------------------------

@router.post("/api/commercial/terms")
def upsert_term(payload: Any = Body(default=None),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    """保存/更新某 tender 的商务条款（APPROVED 后 DENIED）。"""
    body = _body(payload) if payload else {}
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id"), "commercial.write")
    _require(tenant_id, principal, allowed, "commercial.write")
    tender_id = int(body.get("tender_id"))
    try:
        term = svc.save_term(
            db, tenant_id, tender_id, created_by=_operator(db, user),
            name=body.get("name"), payment=body.get("payment"),
            delivery=body.get("delivery"), warranty=body.get("warranty"),
            risk=body.get("risk"), note=body.get("note"))
        _audit(db, tenant_id, action="save", principal=principal,
               entity_id=term.id, entity_type="commercial",
               detail=f"tender#{tender_id} status={term.status}")
        db.commit()
    except svc.CommercialError as exc:
        raise _map_error(exc) from exc
    return svc.commercial_dict(term)


@router.get("/api/commercial/terms")
def get_term_for_tender(tender_id: int = Query(...),
                        tenant_id: int = Query(default=None),
                        user=Depends(require_password_current),
                        db: Session = Depends(get_db)):
    """获取某 tender 的商务条款（不存在 → 404，前端据此引导创建）。"""
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid, principal, allowed = _actor(db, user, tenant_id, "commercial.read")
    _require(tid, principal, allowed, "commercial.read")
    term = svc.get_term_by_tender(db, tid, tender_id)
    if term is None:
        raise HTTPException(status_code=404, detail="商务条款不存在")
    return svc.commercial_dict(term)


@router.post("/api/commercial/terms/{term_id}/submit")
def submit_term(term_id: int, tenant_id: int = Query(default=None),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    """提交商务条款（DRAFT/SUBMITTED → SUBMITTED）。"""
    tid, principal, allowed = _actor(db, user, tenant_id, "commercial.write")
    _require(tid, principal, allowed, "commercial.write")
    try:
        term = svc.submit_term(db, tid, term_id, created_by=_operator(db, user))
        _audit(db, tid, action="submit", principal=principal,
               entity_id=term.id, entity_type="commercial", detail="submit")
        db.commit()
    except svc.CommercialError as exc:
        raise _map_error(exc) from exc
    return svc.commercial_dict(term)


@router.post("/api/commercial/terms/{term_id}/approve")
def approve_term(term_id: int, tenant_id: int = Query(default=None),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    """批准商务条款（SUBMITTED → APPROVED，服务端身份派生）。"""
    tid, principal, allowed = _actor(db, user, tenant_id, "commercial.write")
    _require(tid, principal, allowed, "commercial.write")
    try:
        term = svc.approve_term(
            db, tid, term_id, approved_by=_operator(db, user))
        _audit(db, tid, action="approve", principal=principal,
               entity_id=term.id, entity_type="commercial",
               detail=f"approved_by={term.approved_by}")
        db.commit()
    except svc.CommercialError as exc:
        raise _map_error(exc) from exc
    return svc.commercial_dict(term)
