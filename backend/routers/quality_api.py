"""评分点覆盖分析 API（AI_AUTHORING_QUALITY_01）。"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

import quality_analysis as qa
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/quality", tags=["quality"])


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


@router.get("/projects/{project_id}/items/{item_id}")
def item_coverage(project_id: int, item_id: int,
                  tenant_id: int = Depends(require_legacy_tenant),
                  db: Session = Depends(get_db),
                  user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qa.analyze_item(db, tenant_id, project_id, item_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/projects/{project_id}")
def project_coverage(project_id: int,
                     tenant_id: int = Depends(require_legacy_tenant),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qa.analyze_project(db, tenant_id, project_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/skeletons/{kind}")
def skeleton_api(kind: str,
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    _authz(db, tenant_id, user, "project.read")
    return {"skeleton": qa.skeleton_for(kind), "text": qa.skeleton_text(kind)}


@router.get("/dashboard")
def dashboard_api(tenant_id: int = Depends(require_legacy_tenant),
                  db: Session = Depends(get_db),
                  user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qa.dashboard(db, tenant_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/tasks/{task_id}/submit-check")
def submit_check(task_id: int,
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qa.submit_gate(db, tenant_id, task_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/tasks/{task_id}/override")
def override_api(task_id: int, payload: dict = Body(default=None),
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "agent.review")
        return qa.create_override(db, tenant_id, task_id,
                                  reason=body.get("reason") or "", user=user)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/tasks/{task_id}/history")
def history_api(task_id: int,
                tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qa.history(db, tenant_id, task_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/tasks/{task_id}/score")
def task_score(task_id: int,
               tenant_id: int = Depends(require_legacy_tenant),
               db: Session = Depends(get_db),
               user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qa.score_task(db, tenant_id, task_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/projects/{project_id}/items/{item_id}/brief")
def brief_api(project_id: int, item_id: int,
              tenant_id: int = Depends(require_legacy_tenant),
              db: Session = Depends(get_db),
              user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return {"text": qa.missing_brief(qa.analyze_item(db, tenant_id, project_id, item_id))}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
