"""承诺核验 API（AI_AUTHORING_QUALITY_01 第2项）。"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

import claim_audit as ca
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/claims", tags=["claims"])


def _authz(db: Session, tenant_id: int, user, permission: str) -> None:
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(403, "未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限")


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(400, str(exc))
    return HTTPException(500, str(exc))


@router.get("/tasks/{task_id}")
def task_claims(task_id: int,
                tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return ca.analyze_task(db, tenant_id, task_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/tasks/{task_id}/status")
def set_status(task_id: int, payload: dict = Body(default=None),
               tenant_id: int = Depends(require_legacy_tenant),
               db: Session = Depends(get_db),
               user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        return ca.set_status(db, tenant_id, task_id,
                             claim_hash=body.get("claim_hash") or "",
                             status=body.get("status") or "",
                             note=body.get("note") or "",
                             claim_text=body.get("claim_text") or "",
                             category=body.get("category") or "",
                             user=user)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/tasks/{task_id}/brief")
def task_brief(task_id: int,
               tenant_id: int = Depends(require_legacy_tenant),
               db: Session = Depends(get_db),
               user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return {"text": ca.brief(ca.analyze_task(db, tenant_id, task_id))}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
