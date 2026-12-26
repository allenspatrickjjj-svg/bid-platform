"""质量预警与整改 API（AI_QUALITY_DASHBOARD_02）。"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import quality_governance as qg
import rbac as rbac_service
from auth import require_password_current
from config import get_settings
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant
from router_errors import authorization_status

logger = logging.getLogger(__name__)

FEATURE_CODE_DISABLED = "QUALITY_REMEDIATION_NOT_INCLUDED"
FEATURE_CODE_STORAGE = "QUALITY_REMEDIATION_STORAGE_UNAVAILABLE"


def require_quality_remediation() -> None:
    """质量整改功能闸门（144026 模块未纳入本次发布时一律 503）。

    只看显式功能开关，不看数据库里是否残留 ``remediation_tasks``——
    否则历史库会因为留着表而意外开放该功能。
    """
    if not get_settings().quality_remediation_enabled:
        raise HTTPException(503, {
            "code": FEATURE_CODE_DISABLED,
            "message": "本次发布未包含质量整改功能",
        })


router = APIRouter(prefix="/api/quality", tags=["quality-governance"],
                   dependencies=[Depends(require_quality_remediation)])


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
    # REPAIR-47A-17：``PermissionError`` 继承 ``OSError``，既不是 ``LookupError``
    # 也不是 ``ValueError``，授权拒绝会漏过上面两个分支，落到末尾的
    # 500 QUALITY_GOVERNANCE_ERROR（并被 api_errors 当服务器故障）。
    # 这里在**保留本模块既有 SQLAlchemyError→503 与业务码兜底**的前提下，
    # 先把授权/身份类异常按统一判定转到 401/403。
    auth_status = authorization_status(exc)
    if auth_status is not None:
        return HTTPException(auth_status, str(exc))
    # 数据库异常不得回显 SQL/堆栈（曾经把完整 SELECT 与参数写进 detail）。
    if isinstance(exc, SQLAlchemyError):
        logger.exception("quality governance db error", extra={
            "event": "quality_gov.db_error",
            "error_code": type(exc).__name__})
        return HTTPException(503, {
            "code": FEATURE_CODE_STORAGE,
            "message": "质量整改数据表不可用，请联系管理员",
        })
    logger.exception("quality governance unexpected error", extra={
        "event": "quality_gov.error",
        "error_code": type(exc).__name__})
    return HTTPException(500, {
        "code": "QUALITY_GOVERNANCE_ERROR",
        "message": "服务内部错误",
    })


@router.get("/alerts")
def alerts_api(project_id: Optional[int] = None, category: Optional[str] = None,
               grade: Optional[str] = None, status: Optional[str] = None,
               tenant_id: int = Depends(require_legacy_tenant),
               db: Session = Depends(get_db),
               user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qg.build_alerts(db, tenant_id, project_id=project_id,
                               category=category, grade=grade, status=status)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/remediations")
def remediations_api(status: Optional[str] = None, project_id: Optional[int] = None,
                     tenant_id: int = Depends(require_legacy_tenant),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qg.remediation_list(db, tenant_id, status=status, project_id=project_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/remediations")
def create_remediation_api(payload: dict = Body(default=None),
                           tenant_id: int = Depends(require_legacy_tenant),
                           db: Session = Depends(get_db),
                           user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        if not body.get("task_id") or not body.get("alert_key"):
            raise ValueError("task_id 与 alert_key 必填")
        return qg.upsert_remediation(db, tenant_id,
                                     task_id=int(body["task_id"]),
                                     alert_key=body["alert_key"],
                                     title=body.get("title") or "",
                                     detail=body.get("detail") or "",
                                     suggestion=body.get("suggestion") or "",
                                     category=body.get("category") or "",
                                     level=body.get("level") or "medium",
                                     status=body.get("status") or "pending",
                                     note=body.get("note") or "",
                                     assignee=body.get("assignee") or "",
                                     user=user)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.patch("/remediations/{remediation_id}")
def update_remediation_api(remediation_id: int, payload: dict = Body(default=None),
                           tenant_id: int = Depends(require_legacy_tenant),
                           db: Session = Depends(get_db),
                           user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        from models import RemediationTask

        row = (db.query(RemediationTask)
               .filter(RemediationTask.id == remediation_id,
                       RemediationTask.tenant_id == tenant_id).first())
        if row is None:
            raise LookupError("整改任务不存在或不属于当前租户")
        return qg.upsert_remediation(db, tenant_id, task_id=row.task_id,
                                     alert_key=row.alert_key,
                                     status=body.get("status") or row.status,
                                     note=body.get("note") or "",
                                     assignee=body.get("assignee") or "",
                                     user=user)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/tasks/{task_id}/compare")
def compare_api(task_id: int, from_id: Optional[int] = None,
                to_id: Optional[int] = None,
                tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return qg.compare(db, tenant_id, task_id, from_id=from_id, to_id=to_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
