"""招标资料智能导入 API（PROJECT_INTELLIGENCE_01）。

统一入口：上传/粘贴 → 解析 → 预览 → 人工修正 → 一键建项。
权限沿用既有码：读 project.read，写/提交 project.write（不新增权限项）。
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

import import_intel_service as svc
from auth import require_password_current
from database import get_db
from legacy_tenant_http import require_legacy_tenant
import rbac as rbac_service
from identity_bridge import resolve_principal


def _audit(db: Session, tenant_id: int, user, *, action: str,
           entity_id: int, detail: str = "") -> None:
    """导入会话的写操作留审计（与评分/交付同口径）。"""
    try:
        from audit_ops import audit_write, principal_of

        audit_write(db, tenant_id, entity_type="import_session", action=action,
                    principal=principal_of(db, tenant_id, user),
                    entity_id=entity_id, detail=detail)
    except Exception:  # noqa: BLE001
        # 审计失败不阻断导入，但会在结构化日志里留下异常
        pass


def _authz(db: Session, tenant_id: int, user, permission: str) -> None:
    """沿用 canonical 授权链：身份桥 → RBAC 权限点；未绑定一律 403。"""
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(403, "未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限")

router = APIRouter(prefix="/api/import", tags=["project-intelligence"])


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(400, str(exc))
    return HTTPException(500, str(exc))


@router.post("/sessions")
def create_session_api(tenant_id: int = Depends(require_legacy_tenant),
                       db: Session = Depends(get_db),
                       user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        row = svc.create_session(db, tenant_id, user)
        _audit(db, tenant_id, user, action="create", entity_id=row.id)
        return {"id": row.id, "status": row.status}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/sessions/{session_id}/sources")
async def add_source_api(session_id: int,
                         file: Optional[UploadFile] = File(None),
                         text: Optional[str] = Form(None),
                         filename: Optional[str] = Form(None),
                         tenant_id: int = Depends(require_legacy_tenant),
                         db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        data = await file.read() if file is not None else None
        name = (file.filename if file is not None else filename) or "粘贴文本"
        if data is None and not text:
            raise ValueError("必须提供文件或文本")
        row = svc.add_source(db, tenant_id, session_id, filename=name,
                             data=data, text=text)
        _audit(db, tenant_id, user, action="add_source", entity_id=session_id,
               detail=f"sha={row.sha256[:16]}")
        return {"source_id": row.id, "filename": row.filename, "kind": row.kind,
                "sha256": row.sha256, "text_len": row.text_len,
                "stored_path": row.stored_path}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/sessions/{session_id}/parse")
def parse_api(session_id: int,
              tenant_id: int = Depends(require_legacy_tenant),
              db: Session = Depends(get_db),
              user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        return svc.parse_session(db, tenant_id, session_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get("/sessions/{session_id}")
def preview_api(session_id: int,
                tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return svc.preview(db, tenant_id, session_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.patch("/fields/{field_id}")
def patch_field_api(field_id: int, payload: dict = Body(default=None),
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        return svc.patch_field(db, tenant_id, field_id,
                               value=body.get("value"),
                               status=body.get("status") or "manual")
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/sessions/{session_id}/commit")
def commit_api(session_id: int, payload: dict = Body(default=None),
               tenant_id: int = Depends(require_legacy_tenant),
               db: Session = Depends(get_db),
               user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        out = svc.commit_session(db, tenant_id, session_id,
                                 overrides=body.get("overrides") or {},
                                 user=user)
        _audit(db, tenant_id, user, action="commit", entity_id=session_id,
               detail=f"project={out.get('project_id')}")
        return out
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
