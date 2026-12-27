"""Phase 39.1 — 递交/封装/开标物流留痕 HTTP 面。

安全约束（与 milestones/commercial 同范式）：
- 会话身份 ``require_password_current``；``confirmed_by`` 由 ``_operator`` 派生，
  **绝不取请求体**；
- 租户：``X-Tenant-ID`` 经 ``require_legacy_tenant`` 解析，请求体 tenant_id 仅为选择项；
- 跨租户 404 / 权限不足 403 / 序列或状态冲突 409 / 参数非法 400；
- 全部写操作落 ``audit_logs``。

端点：
  POST /api/logistics/records                 登记留痕（planned）      logistics.write
  GET  /api/logistics/records                 按招标/里程碑/类型列举     logistics.read
  GET  /api/logistics/progress                递交全过程进度             logistics.read
  POST /api/logistics/records/{id}/confirm    确认留痕（服务端身份）      logistics.write
  POST /api/logistics/records/{id}/cancel     取消（仅 planned）         logistics.write
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import rbac as rbac_service
import submission_service as svc
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from models import User

router = APIRouter(tags=["logistics"])


def _body(payload: Any) -> dict:
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return payload


def _operator(db: Session, user) -> str:
    row = db.query(User).filter(User.id == user.id).first()
    if row is not None and row.username:
        return row.username
    return f"user:{user.id}"


def _actor(db: Session, user, requested, permission: str):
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


def _int(value, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"{field} 必须为整数") from None


def _int_opt(value, field: str):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _int(value, field)


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.LogisticsTenancyError):
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, svc.LogisticsNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, svc.LogisticsLifecycleError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, svc.LogisticsValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="物流请求未通过服务端校验")


# REPAIR-47A-23（第二批）：本模块三个写端点统一走「先审计、再提交」。
#
# `record_audit(commit=True)` 的 `db.commit()` 提交的是**当前 Session 的全部待提交
# 变更**，而 `submission_service` 全模块 0 处 `db.commit()`（只有 `db.flush()`），
# 因此审计与业务天然可以共享一次提交。原顺序是「先 `db.commit()`，再 `_audit(...)`」：
# 业务已落库、审计失败却返回 500 —— 这是**假失败**，调用方重试就会重复登记物流记录。
#
# 现在把 `_audit` 提前到 `db.commit()` 之前（且留在 `try` 内），语义变成：
#   审计失败 → 事务整体回滚 → 业务不落库 → 返回 500 是**真失败**，重试安全；
#   审计成功 → 紧随的 `db.commit()` 为空操作，保留仅为显式收尾。
# 没有新增 try/except，没有吞异常，没有改 `audit_write` / `record_audit` 的语义。
def _audit(db: Session, tenant_id: int, *, action: str, principal,
           entity_id: int | None = None, detail: str = ""):
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type="submission_logistics", entity_id=entity_id,
        action=action, detail=detail)


@router.post("/api/logistics/records")
def create_record(payload: Any = Body(default=None),
                  session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """登记一条物流留痕（默认 planned，确认走 confirm）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id") or session_tenant, "logistics.write")
    _require(tenant_id, principal, allowed, "logistics.write")

    record_type = body.get("record_type")
    if not isinstance(record_type, str):
        raise HTTPException(status_code=400, detail="record_type 必须为字符串")
    try:
        row = svc.create_record(
            db, tenant_id, actor=_operator(db, user),
            record_type=record_type,
            tender_id=_int_opt(body.get("tender_id"), "tender_id"),
            milestone_id=_int_opt(body.get("milestone_id"), "milestone_id"),
            occurred_at=body.get("occurred_at"),
            carrier=body.get("carrier"),
            tracking_no=body.get("tracking_no"),
            receipt_no=body.get("receipt_no"),
            receipt_channel=body.get("receipt_channel"),
            location=body.get("location"),
            handler=body.get("handler"),
            note=body.get("note"))
        # 审计与业务同一次提交（理由见文件头 _audit 上方说明）。
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=row.id,
               detail=f"{row.record_type} tender={row.tender_id}")
        db.commit()
    except svc.LogisticsError as exc:
        raise _map_error(exc) from exc
    return svc.record_dict(row)


@router.get("/api/logistics/records")
def list_records(tender_id: int = Query(default=None),
                 milestone_id: int = Query(default=None),
                 record_type: str = Query(default=None),
                 tenant_id: int = Query(default=None),
                 session_tenant: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    # 路由级 require_legacy_tenant 已按 X-Tenant-ID 完成成员校验并绑定租户，直接采用。
    tenant_id = session_tenant
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "logistics.read")
    _require(tid, principal, allowed, "logistics.read")
    rows = svc.list_records(db, tid, tender_id=tender_id,
                            milestone_id=milestone_id,
                            record_type=record_type)
    return {"items": [svc.record_dict(r) for r in rows], "total": len(rows)}


@router.get("/api/logistics/progress")
def progress(tender_id: int = Query(...),
             tenant_id: int = Query(default=None),
             session_tenant: int = Depends(require_legacy_tenant),
             user=Depends(require_password_current),
             db: Session = Depends(get_db)):
    """递交全过程进度：四步各自是否已留痕 + 下一步缺什么。"""
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    # 路由级 require_legacy_tenant 已按 X-Tenant-ID 完成成员校验并绑定租户，直接采用。
    tenant_id = session_tenant
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "logistics.read")
    _require(tid, principal, allowed, "logistics.read")
    svc.get_tender(db, tid, _int(tender_id, "tender_id"))   # tenant 守卫
    return svc.sequence_progress(db, tid, tender_id)


@router.post("/api/logistics/records/{record_id}/confirm")
def confirm_record(record_id: int,
                   payload: Any = Body(default=None),
                   tenant_id: int = Query(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """确认留痕（planned → done；身份与时间由服务端写入）。"""
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "logistics.write")
    _require(tid, principal, allowed, "logistics.write")
    body = _body(payload)
    try:
        row = svc.confirm_record(
            db, tid, record_id, actor=_operator(db, user),
            occurred_at=body.get("occurred_at"),
            receipt_no=body.get("receipt_no"),
            receipt_channel=body.get("receipt_channel"),
            carrier=body.get("carrier"),
            tracking_no=body.get("tracking_no"),
            location=body.get("location"),
            handler=body.get("handler"),
            note=body.get("note"))
        # 审计与业务同一次提交（理由见文件头 _audit 上方说明）。
        _audit(db, tid, action="confirm", principal=principal,
               entity_id=row.id,
               detail=f"{row.record_type} receipt={row.receipt_no or '-'}")
        db.commit()
    except svc.LogisticsError as exc:
        raise _map_error(exc) from exc
    return svc.record_dict(row)


@router.post("/api/logistics/records/{record_id}/cancel")
def cancel_record(record_id: int,
                  payload: Any = Body(default=None),
                  tenant_id: int = Query(default=None),
                  session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "logistics.write")
    _require(tid, principal, allowed, "logistics.write")
    _body(payload)
    try:
        row = svc.cancel_record(db, tid, record_id,
                                actor=_operator(db, user))
        # 审计与业务同一次提交（理由见文件头 _audit 上方说明）。
        _audit(db, tid, action="cancel", principal=principal,
               entity_id=row.id, detail="cancelled")
        db.commit()
    except svc.LogisticsError as exc:
        raise _map_error(exc) from exc
    return svc.record_dict(row)
