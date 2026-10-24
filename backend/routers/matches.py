"""Phase 39.3 — 指标自动比对 HTTP 面（product_match 接线）。

语义：全部 **advisory（只读）**——返回确定性比对建议与 AI 建议，不写
``product_requirement_matches``；正式匹配结论仍须走 Phase 35 ``upsert_match``
+ 人工复核（Human Match Review）。

端点：
  POST /api/matches/evaluate    某选型版本的 requirement↔spec 全量比对（selection.read）
  POST /api/matches/ai-assist   单对 (requirement, candidate) 的 AI 建议（selection.read）

安全：会话身份 + 租户解析（X-Tenant-ID 优先、请求体 tenant_id 仅选择项）；
跨租户 404、参数非法 400；AI 调用落审计（成本可追溯）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

import match_service as svc
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from models import User

router = APIRouter(tags=["matches"])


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


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.MatchTenancyError):
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, svc.MatchNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, svc.MatchValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="比对请求未通过服务端校验")


@router.post("/api/matches/evaluate")
def evaluate(payload: Any = Body(default=None),
             session_tenant: int = Depends(require_legacy_tenant),
             user=Depends(require_password_current),
             db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id") or session_tenant, "selection.read")
    _require(tenant_id, principal, allowed, "selection.read")
    version_id = body.get("selection_version_id")
    tender_id = body.get("tender_id")
    try:
        if version_id is None and tender_id is None:
            raise HTTPException(
                status_code=400,
                detail="需提供 selection_version_id 或 tender_id")
        resolved = (svc.resolve_version_for_tender(
            db, tenant_id, _int(tender_id, "tender_id"))
            if version_id is None else _int(version_id, "selection_version_id"))
        return svc.evaluate_version(db, tenant_id, resolved)
    except svc.MatchError as exc:
        raise _map_error(exc) from exc


@router.post("/api/matches/ai-assist")
def ai_assist(payload: Any = Body(default=None),
              session_tenant: int = Depends(require_legacy_tenant),
              user=Depends(require_password_current),
              db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id") or session_tenant, "selection.read")
    _require(tenant_id, principal, allowed, "selection.read")

    version_id = _int(body.get("selection_version_id"), "selection_version_id")
    requirement_id = _int(body.get("requirement_id"), "requirement_id")
    candidate_id = _int(body.get("candidate_id"), "candidate_id")
    try:
        out = svc.ai_assist(db, tenant_id, version_id=version_id,
                            requirement_id=requirement_id,
                            candidate_id=candidate_id)
    except svc.MatchError as exc:
        raise _map_error(exc) from exc

    from observability import record_audit
    record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type="product_match", entity_id=candidate_id,
        action="ai_assist",
        detail=f"version={version_id} req={requirement_id} engine={out['engine']}")
    return out
