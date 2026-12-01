"""模板库与 AI 任务包 API（AI_TEMPLATE_WORKSPACE_01）。"""
from __future__ import annotations

from typing import Optional

from typing import List

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

import rbac as rbac_service
import template_library as lib
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(tags=["template-library"])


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


@router.get("/api/templates/kinds")
def kinds_api(tenant_id: int = Depends(require_legacy_tenant),
              db: Session = Depends(get_db),
              user=Depends(require_password_current)):
    _authz(db, tenant_id, user, "project.read")
    return {"kinds": [{"code": k, "label": v} for k, v in lib.KINDS.items()]}


@router.post("/api/templates")
async def upload_api(file: UploadFile = File(...),
                     name: Optional[str] = Form(None),
                     kind: str = Form("other"),
                     scenario: Optional[str] = Form(None),
                     original_project: Optional[str] = Form(None),
                     tenant_id: int = Depends(require_legacy_tenant),
                     db: Session = Depends(get_db),
                     user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        data = await file.read()
        return lib.create_template(db, tenant_id, filename=file.filename or "template",
                                   data=data, user=user, name=name, kind=kind,
                                   scenario=scenario, original_project=original_project)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/templates/batch")
async def batch_api(files: List[UploadFile] = File(...),
                    kind: str = Form("other"),
                    scenario: Optional[str] = Form(None),
                    original_project: Optional[str] = Form(None),
                    reparse: bool = Form(False),
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        if len(files) > 20:
            raise ValueError("单次最多 20 个文件")
        items = []
        for f in files:
            items.append((f.filename or "template", await f.read()))
        return lib.create_batch(db, tenant_id, items, user=user, kind=kind,
                                scenario=scenario, original_project=original_project,
                                reparse=reparse)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/api/templates/{template_id}/continuations")
def continuations_api(template_id: int,
                      tenant_id: int = Depends(require_legacy_tenant),
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return lib.list_continuations(db, tenant_id, template_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/templates/{template_id}/continuations/{merge_id}/decide")
def decide_continuation_api(template_id: int, merge_id: int,
                            payload: dict = Body(default=None),
                            tenant_id: int = Depends(require_legacy_tenant),
                            db: Session = Depends(get_db),
                            user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        return lib.decide_continuation(db, tenant_id, merge_id,
                                       action=body.get("action") or "",
                                       note=body.get("note") or "", user=user)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/api/templates/{template_id}/reuse")
def reuse_api(template_id: int, project_id: int, score_item_id: int,
              tenant_id: int = Depends(require_legacy_tenant),
              db: Session = Depends(get_db),
              user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return lib.reuse_analysis(db, tenant_id, template_id,
                                  project_id=project_id,
                                  score_item_id=score_item_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/api/templates")
def list_api(kind: Optional[str] = None, q: Optional[str] = None,
             tenant_id: int = Depends(require_legacy_tenant),
             db: Session = Depends(get_db),
             user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return {"templates": lib.list_templates(db, tenant_id, kind=kind, q=q)}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/api/templates/{template_id}")
def detail_api(template_id: int,
               tenant_id: int = Depends(require_legacy_tenant),
               db: Session = Depends(get_db),
               user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return lib.template_detail(db, tenant_id, template_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/templates/{template_id}/confirm")
def confirm_api(template_id: int,
                tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        from models import DocTemplate

        row = (db.query(DocTemplate)
               .filter(DocTemplate.id == template_id,
                       DocTemplate.tenant_id == tenant_id).first())
        if row is None:
            raise LookupError("模板不存在或不属于当前租户")
        row.confirmed = 1
        db.commit()
        return {"id": row.id, "confirmed": True}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/api/templates/match/for-score")
def match_api(project_id: int, score_item_id: int,
              tenant_id: int = Depends(require_legacy_tenant),
              db: Session = Depends(get_db),
              user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return lib.match_templates(db, tenant_id, project_id, score_item_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/workbench/projects/{project_id}/taskpack")
def taskpack_api(project_id: int, payload: dict = Body(default=None),
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.read")
        score_item_id = body.get("score_item_id")
        if not score_item_id:
            raise ValueError("必须指定评分项")
        return lib.build_taskpack(db, tenant_id, project_id,
                                  score_item_id=int(score_item_id),
                                  template_id=body.get("template_id"))
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/workbench/tasks/{task_id}/import-external")
def import_external_api(task_id: int, payload: dict = Body(default=None),
                        tenant_id: int = Depends(require_legacy_tenant),
                        db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        return lib.import_external(db, tenant_id, task_id,
                                   content=body.get("content") or "",
                                   note=body.get("note") or "", user=user)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
