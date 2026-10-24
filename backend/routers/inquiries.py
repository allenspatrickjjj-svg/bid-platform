"""Phase 39.2 — 问询函（澄清函）HTTP 面。

安全约束（与 milestones/logistics 同范式）：
- 会话身份 ``require_password_current``；``sent_by`` 由 ``_operator`` 派生，
  **绝不取请求体**（spec：发函/递交确认带身份+审计）；
- 租户：``X-Tenant-ID`` 经 ``require_legacy_tenant`` 解析，请求体 tenant_id 仅为选择项；
- 跨租户 404 / 权限不足 403 / 生命周期冲突 409 / 参数非法 400；
- AI 起草为 advisory：只写 draft_body，**不自动发函**；``ai_engine``/``ai_note``
  如实暴露（llm / simulated）。

端点：
  POST   /api/inquiry-letters                 新建（DRAFT）            inquiry.write
  GET    /api/inquiry-letters                 列举 + 跟踪概览           inquiry.read
  GET    /api/inquiry-letters/summary         状态计数                  inquiry.read
  PATCH  /api/inquiry-letters/{id}            编辑草稿（仅 DRAFT）       inquiry.write
  POST   /api/inquiry-letters/{id}/draft      AI 起草（advisory）        inquiry.write
  POST   /api/inquiry-letters/{id}/send       发函（服务端身份）         inquiry.write
  POST   /api/inquiry-letters/{id}/reply      登记回函                  inquiry.write
  POST   /api/inquiry-letters/{id}/close      关闭                      inquiry.write
  POST   /api/inquiry-letters/{id}/cancel     取消（仅 DRAFT）           inquiry.write
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import inquiry_service as svc
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from models import User

router = APIRouter(tags=["inquiries"])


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


def _int_opt(value, field: str):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"{field} 必须为整数") from None


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.InquiryTenancyError):
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, svc.InquiryNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, svc.InquiryLifecycleError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, svc.InquiryValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="问询函请求未通过服务端校验")


def _audit(db: Session, tenant_id: int, *, action: str, principal,
           entity_id: int | None = None, detail: str = ""):
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type="inquiry_letter", entity_id=entity_id,
        action=action, detail=detail)


@router.post("/api/inquiry-letters")
def create_letter(payload: Any = Body(default=None),
                  session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id") or session_tenant, "inquiry.write")
    _require(tenant_id, principal, allowed, "inquiry.write")
    try:
        row = svc.create_letter(
            db, tenant_id, actor=_operator(db, user),
            topic=body.get("topic"), question=body.get("question"),
            tender_id=_int_opt(body.get("tender_id"), "tender_id"),
            project_id=_int_opt(body.get("project_id"), "project_id"),
            source_ref=body.get("source_ref"),
            reference_no=body.get("reference_no"),
            draft_body=body.get("draft_body"))
        db.commit()
    except svc.InquiryError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="create", principal=principal,
           entity_id=row.id, detail=f"tender={row.tender_id}")
    return svc.letter_dict(row)


@router.get("/api/inquiry-letters")
def list_letters(tender_id: int = Query(default=None),
                 status: str = Query(default=None),
                 tenant_id: int = Query(default=None),
                 session_tenant: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "inquiry.read")
    _require(tid, principal, allowed, "inquiry.read")
    rows = svc.list_letters(db, tid, tender_id=tender_id, status=status)
    return {
        "items": [svc.letter_dict(r) for r in rows],
        "total": len(rows),
        "summary": svc.summary(db, tid, tender_id=tender_id),
    }


@router.get("/api/inquiry-letters/summary")
def summary(tender_id: int = Query(default=None),
            tenant_id: int = Query(default=None),
            session_tenant: int = Depends(require_legacy_tenant),
            user=Depends(require_password_current),
            db: Session = Depends(get_db)):
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "inquiry.read")
    _require(tid, principal, allowed, "inquiry.read")
    return svc.summary(db, tid, tender_id=tender_id)


@router.patch("/api/inquiry-letters/{letter_id}")
def update_letter(letter_id: int,
                  payload: Any = Body(default=None),
                  tenant_id: int = Query(default=None),
                  session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "inquiry.write")
    _require(tid, principal, allowed, "inquiry.write")
    body = _body(payload)
    editable = ("topic", "question", "source_ref", "reference_no", "draft_body")
    if not any(k in body for k in editable):
        raise HTTPException(status_code=400, detail="未提供任何可编辑字段")
    # 状态机只走专用端点
    for forbidden in ("status", "sent_by", "sent_at", "reply_body", "replied_at"):
        if forbidden in body:
            raise HTTPException(
                status_code=400,
                detail=f"{forbidden} 不可直接写入，请使用 send/reply/close/cancel 端点")
    try:
        row = svc.update_letter(
            db, tid, letter_id, actor=_operator(db, user),
            **{k: body[k] for k in editable if k in body})
        db.commit()
    except svc.InquiryError as exc:
        raise _map_error(exc) from exc
    _audit(db, tid, action="update", principal=principal, entity_id=row.id,
           detail=",".join(k for k in editable if k in body))
    return svc.letter_dict(row)


@router.post("/api/inquiry-letters/{letter_id}/draft")
def generate_draft(letter_id: int,
                   payload: Any = Body(default=None),
                   tenant_id: int = Query(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """AI 起草（advisory）：只写正文，不发函；如实返回 engine/note。"""
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "inquiry.write")
    _require(tid, principal, allowed, "inquiry.write")
    _body(payload)
    try:
        out = svc.generate_draft(db, tid, letter_id,
                                 actor=_operator(db, user))
        db.commit()
    except svc.InquiryError as exc:
        raise _map_error(exc) from exc
    row = out["letter"]
    _audit(db, tid, action="ai_draft", principal=principal, entity_id=row.id,
           detail=f"engine={out['engine']}")
    data = svc.letter_dict(row)
    data["engine"] = out["engine"]
    data["note"] = out["note"]
    return data


@router.post("/api/inquiry-letters/{letter_id}/send")
def send_letter(letter_id: int,
                payload: Any = Body(default=None),
                tenant_id: int = Query(default=None),
                session_tenant: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "inquiry.write")
    _require(tid, principal, allowed, "inquiry.write")
    body = _body(payload)
    try:
        row = svc.send_letter(db, tid, letter_id,
                              sent_by=_operator(db, user),
                              sent_channel=body.get("sent_channel") or "email")
        db.commit()
    except svc.InquiryError as exc:
        raise _map_error(exc) from exc
    _audit(db, tid, action="send", principal=principal, entity_id=row.id,
           detail=f"channel={row.sent_channel} by={row.sent_by}")
    return svc.letter_dict(row)


@router.post("/api/inquiry-letters/{letter_id}/reply")
def record_reply(letter_id: int,
                 payload: Any = Body(default=None),
                 tenant_id: int = Query(default=None),
                 session_tenant: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "inquiry.write")
    _require(tid, principal, allowed, "inquiry.write")
    body = _body(payload)
    try:
        row = svc.record_reply(db, tid, letter_id,
                               actor=_operator(db, user),
                               reply_body=body.get("reply_body"),
                               reply_ref=body.get("reply_ref"))
        db.commit()
    except svc.InquiryError as exc:
        raise _map_error(exc) from exc
    _audit(db, tid, action="reply", principal=principal, entity_id=row.id,
           detail=f"ref={row.reply_ref or '-'}")
    return svc.letter_dict(row)


@router.post("/api/inquiry-letters/{letter_id}/close")
def close_letter(letter_id: int,
                 payload: Any = Body(default=None),
                 tenant_id: int = Query(default=None),
                 session_tenant: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "inquiry.write")
    _require(tid, principal, allowed, "inquiry.write")
    _body(payload)
    try:
        row = svc.close_letter(db, tid, letter_id,
                               actor=_operator(db, user))
        db.commit()
    except svc.InquiryError as exc:
        raise _map_error(exc) from exc
    _audit(db, tid, action="close", principal=principal, entity_id=row.id,
           detail="closed")
    return svc.letter_dict(row)


@router.post("/api/inquiry-letters/{letter_id}/cancel")
def cancel_letter(letter_id: int,
                  payload: Any = Body(default=None),
                  tenant_id: int = Query(default=None),
                  session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "inquiry.write")
    _require(tid, principal, allowed, "inquiry.write")
    _body(payload)
    try:
        row = svc.cancel_letter(db, tid, letter_id,
                                actor=_operator(db, user))
        db.commit()
    except svc.InquiryError as exc:
        raise _map_error(exc) from exc
    _audit(db, tid, action="cancel", principal=principal, entity_id=row.id,
           detail="cancelled")
    return svc.letter_dict(row)
