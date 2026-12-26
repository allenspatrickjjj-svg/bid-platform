"""招标资料智能导入 API（PROJECT_INTELLIGENCE_01）。

统一入口：上传/粘贴 → 解析 → 预览 → 人工修正 → 一键建项。
权限沿用既有码：读 project.read，写/提交 project.write（不新增权限项）。
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

import import_intel_service as svc
from auth import require_password_current
from models import BizProject, ImportSession, ImportSource
from database import get_db
from legacy_tenant_http import require_legacy_tenant
import rbac as rbac_service
from identity_bridge import resolve_principal
from router_errors import domain_error

logger = logging.getLogger(__name__)


def _audit(db: Session, tenant_id: int, user, *, action: str,
           entity_id: int, detail: str = "") -> None:
    """导入会话的写操作留审计（与评分/交付同口径）。"""
    try:
        from audit_ops import audit_write, principal_of

        audit_write(db, tenant_id, entity_type="import_session", action=action,
                    principal=principal_of(db, tenant_id, user),
                    entity_id=entity_id, detail=detail)
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-21：原为 ``pass``，而注释却承诺"会在结构化日志里留下异常"
        # —— 实际一行日志都没有，审计丢失完全不可观测（``test_phase42_audit_coverage``
        # 只做 AST 静态检查，能证明审计调用写在代码里，证明不了运行时真写进去了）。
        #
        # 为什么仍然不抛：调用点之前的 service 已经 commit，此处失败的真实语义是
        # "业务已落库、审计缺失"。改成抛错会让一个**已经成功**的写操作返回 5xx，
        # 客户端重试反而产生重复数据（比审计缺失更糟）。
        # 所以保留吞异常，但必须留下可检索的 ERROR 日志；只记类名与代码内常量
        # （action 是调用点字面量），不记 detail / 异常原文，避免 SQL、路径外泄。
        logger.error(
            "audit write failed: entity_type=import_session action=%s",
            action,
            extra={"event": "audit.write_failed",
                   "error_code": type(exc).__name__},
        )


def _authz(db: Session, tenant_id: int, user, permission: str) -> None:
    """沿用 canonical 授权链：身份桥 → RBAC 权限点；未绑定一律 403。"""
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(403, "未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限")

router = APIRouter(prefix="/api/import", tags=["project-intelligence"])


def _err(exc: Exception) -> HTTPException:
    # REPAIR-47A-17：委托统一映射（见 router_errors 模块文档）。
    return domain_error(exc)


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


@router.get("/sessions")
def list_sessions_api(project_id: int = Query(default=None),
                      limit: int = Query(default=50, ge=1, le=200),
                      tenant_id: int = Depends(require_legacy_tenant),
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    """导入会话列表（M1B）。

    真实关联：``ImportSession.committed_project_id → biz_projects.id``。
    未建项的会话该列为 NULL，**不会**被归属到任何项目（不臆造关联）。
    指定 project_id 时同时校验项目属于当前租户，否则 404（与不存在同形）。
    """
    try:
        _authz(db, tenant_id, user, "project.read")
        q = db.query(ImportSession).filter(ImportSession.tenant_id == tenant_id)
        if project_id is not None:
            owned = (db.query(BizProject.id)
                     .filter(BizProject.id == project_id,
                             BizProject.tenant_id == tenant_id).first())
            if owned is None:
                raise HTTPException(404, "项目不存在或不属于当前租户")
            q = q.filter(ImportSession.committed_project_id == project_id)
        rows = q.order_by(ImportSession.id.desc()).limit(limit).all()
        out = []
        for s_ in rows:
            srcs = (db.query(ImportSource)
                    .filter(ImportSource.tenant_id == tenant_id,
                            ImportSource.session_id == s_.id).all())
            out.append({
                "session_id": s_.id,
                "project_id": s_.committed_project_id,
                "status": s_.status,
                "created_at": s_.created_at,
                "sources": [
                    {"id": x.id, "filename": x.filename, "kind": x.kind, "sha256": x.sha256}
                    for x in srcs
                ],
            })
        return {"tenant_id": tenant_id, "project_id": project_id, "count": len(out), "items": out}
    except HTTPException:
        raise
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
    except svc.DuplicateProjectCode as exc:
        # M1B：编号冲突 → 409 + 已有项目信息（供前端"查看已有项目"），不静默建第二个
        raise HTTPException(409, detail={
            "code": "DUPLICATE_PROJECT_CODE",
            "message": str(exc),
            "project_code": exc.code,
            "existing_project_id": exc.existing_id,
            "existing_project_name": exc.existing_name,
            "session_id": session_id,
        })
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
