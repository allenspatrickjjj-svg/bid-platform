"""多格式成果生成 API（MULTIFORMAT_AUTHORING_01）。"""
from __future__ import annotations

import re

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from sqlalchemy.orm import Session

import multiformat_export as mf
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/multiformat", tags=["multiformat"])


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


@router.get("/projects/{project_id}/options")
def options_api(project_id: int,
                tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return mf.options(db, tenant_id, project_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/projects/{project_id}/preview")
def preview_api(project_id: int, payload: dict = Body(default=None),
                tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.read")
        return mf.preview(db, tenant_id, project_id, payload or {})
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/projects/{project_id}/generate")
def generate_api(project_id: int, payload: dict = Body(default=None),
                 tenant_id: int = Depends(require_legacy_tenant),
                 db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.read")
        if not body.get("acknowledged"):
            raise ValueError("导出前必须确认风险提示")
        blob, ext, media = mf.generate(db, tenant_id, project_id, body)
        raw = (body.get("filename") or f"export-{project_id}").replace("/", "_").strip()
        ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", raw) or f"export-{project_id}"
        # 中文名用 RFC5987 附带；ASCII 名兜底，避免响应头编码错误
        from urllib.parse import quote

        disp = (f'attachment; filename="{ascii_name}.{ext}"; '
                f"filename*=UTF-8''{quote(raw)}.{ext}")
        return Response(content=blob, media_type=media,
                        headers={"Content-Disposition": disp})
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
