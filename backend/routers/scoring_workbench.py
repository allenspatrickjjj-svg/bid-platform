"""投标评分工作台 API（SCORING_WORKBENCH_01）。

只读既有评分卡/评分项；新增的是「总结 / 章节框架 / 编写任务 / 审核」。
权限沿用 project.read / project.write。
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

import rbac as rbac_service
import scoring_workbench as wb
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant
from router_errors import domain_error

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/workbench", tags=["scoring-workbench"])


def _authz(db: Session, tenant_id: int, user, permission: str) -> None:
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(403, "未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限")


def _audit(db: Session, tenant_id: int, user, *, action: str,
           entity_id: int, entity: str = "workbench", detail: str = "") -> None:
    try:
        from audit_ops import audit_write, principal_of

        audit_write(db, tenant_id, entity_type=entity, action=action,
                    principal=principal_of(db, tenant_id, user),
                    entity_id=entity_id, detail=detail)
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-21：原为裸 ``pass`` —— 审计丢失既无回应也无日志，不可观测。
        # 不抛的理由同 import_intel._audit：调用点之前 service 已 commit，抛错会让
        # 一个**已经成功**的写操作返回 5xx，客户端重试反而产生重复数据。
        # 只记类名与代码内常量（entity/action 均为调用点字面量），不记 detail。
        logger.error(
            "audit write failed: entity_type=%s action=%s",
            entity, action,
            extra={"event": "audit.write_failed",
                   "error_code": type(exc).__name__},
        )


def _err(exc: Exception) -> HTTPException:
    # REPAIR-47A-17：委托统一映射（见 router_errors 模块文档）。
    return domain_error(exc)


@router.get("/projects/{project_id}")
def overview_api(project_id: int,
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return wb.overview(db, tenant_id, project_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/projects/{project_id}/summary")
def get_summary_api(project_id: int,
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return wb.get_summary(db, tenant_id, project_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/projects/{project_id}/summary/generate")
def generate_summary_api(project_id: int,
                         tenant_id: int = Depends(require_legacy_tenant),
                         db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return {"content": wb.build_summary_text(db, tenant_id, project_id)}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/projects/{project_id}/summary.docx")
def summary_docx_api(project_id: int,
                     tenant_id: int = Depends(require_legacy_tenant),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    from fastapi import Response

    try:
        _authz(db, tenant_id, user, "project.read")
        blob = wb.summary_docx(db, tenant_id, project_id)
        return Response(
            content=blob,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="summary-{project_id}.docx"'})
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.put("/projects/{project_id}/summary")
def save_summary_api(project_id: int, payload: dict = Body(default=None),
                     tenant_id: int = Depends(require_legacy_tenant),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        out = wb.save_summary(db, tenant_id, project_id, body.get("content") or "", user)
        _audit(db, tenant_id, user, action="save_summary", entity_id=project_id)
        return out
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/projects/{project_id}/outline")
def get_outline_api(project_id: int,
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return wb.list_outline(db, tenant_id, project_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/projects/{project_id}/outline")
def generate_outline_api(project_id: int,
                         tenant_id: int = Depends(require_legacy_tenant),
                         db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        out = wb.generate_outline(db, tenant_id, project_id)
        _audit(db, tenant_id, user, action="generate_outline", entity_id=project_id,
               detail=f"chapters={out.get('count')}")
        return out
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/projects/{project_id}/tasks")
def list_tasks_api(project_id: int,
                   tenant_id: int = Depends(require_legacy_tenant),
                   db: Session = Depends(get_db),
                   user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return {"tasks": wb.list_tasks(db, tenant_id, project_id)}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/projects/{project_id}/tasks")
def create_task_api(project_id: int, payload: dict = Body(default=None),
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        out = wb.create_task(db, tenant_id, project_id,
                             score_item_id=body.get("score_item_id"),
                             chapter_id=body.get("chapter_id"),
                             title=body.get("title"), user=user)
        _audit(db, tenant_id, user, action="create_task", entity_id=out["id"],
               entity="workbench_task")
        return out
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.patch("/tasks/{task_id}")
def update_task_api(task_id: int, payload: dict = Body(default=None),
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        out = wb.update_task(db, tenant_id, task_id,
                             content=body.get("content"), status=body.get("status"),
                             assignee=body.get("assignee"),
                             review_note=body.get("review_note"), user=user)
        _audit(db, tenant_id, user, action="update_task", entity_id=task_id,
               entity="workbench_task", detail=f"status={out.get('status')}")
        return out
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/tasks/{task_id}/draft.docx")
def task_docx_api(task_id: int,
                  tenant_id: int = Depends(require_legacy_tenant),
                  db: Session = Depends(get_db),
                  user=Depends(require_password_current)):
    from fastapi import Response

    try:
        _authz(db, tenant_id, user, "project.read")
        blob = wb.task_docx(db, tenant_id, task_id)
        return Response(
            content=blob,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="draft-{task_id}.docx"'})
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/tasks/{task_id}/diff")
def task_diff_api(task_id: int, from_version: Optional[int] = None,
                  to_version: Optional[int] = None,
                  tenant_id: int = Depends(require_legacy_tenant),
                  db: Session = Depends(get_db),
                  user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return wb.task_diff(db, tenant_id, task_id,
                            from_version=from_version, to_version=to_version)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/tasks/{task_id}/versions")
def versions_api(task_id: int,
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return {"versions": wb.task_versions(db, tenant_id, task_id)}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/projects/{project_id}/progress")
def progress_api(project_id: int,
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return wb.progress(db, tenant_id, project_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
