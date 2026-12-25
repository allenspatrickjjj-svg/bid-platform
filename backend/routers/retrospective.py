"""REPAIR-24 — 飞轮复盘 API。

路由前缀 ``/api``（与 workbench/workspace 一致）。

端点
    GET    /api/retrospectives                         列表（tenant 内，可 project/tender/status 过滤）
    POST   /api/retrospectives                         创建草稿（同招标幂等）
    GET    /api/retrospectives/{id}                    详情（含条目）
    PATCH  /api/retrospectives/{id}                    改 outcome/summary（仅 DRAFT/REJECTED）
    POST   /api/retrospectives/{id}/findings           追加条目
    DELETE /api/retrospectives/{id}/findings/{fid}     删除条目
    POST   /api/retrospectives/{id}/submit             提交审核（需 ≥1 条目）
    POST   /api/retrospectives/{id}/confirm            人工确认（提交人不得自确）
    POST   /api/retrospectives/{id}/reject             驳回（需原因）
    POST   /api/retrospectives/{id}/deposit            沉淀知识库（仅 CONFIRMED，幂等）

安全
    * 租户来自会话成员关系（resolve_tenant_for_user），body 的 tenant 仅为选择项；
    * 权限：读 project.read / 写 project.write / 确认 review.accept；
    * 跨租户一律 404；
    * 每次状态变化写审计（entity_type='retrospective'）。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from sqlalchemy.orm import Session

import retrospective_service as svc
import rbac as rbac_service
from audit_ops import audit_write, principal_of
from auth import require_password_current
from database import get_db
from legacy_tenant_http import resolve_tenant_for_user

router = APIRouter(tags=["retrospective"])


def _tenant(user, db, tenant_id):
    return resolve_tenant_for_user(db, user.id, tenant_id)


def _require(db, tenant_id, user, code: str) -> str:
    principal = principal_of(db, tenant_id, user)
    if not rbac_service.has_permission(db, tenant_id, principal.id, code):
        raise HTTPException(status_code=403, detail=f"缺少 {code} 权限")
    return principal


def _label(principal) -> str:
    """审计/落库用的人名标签：principal 是对象，不能直接写进 String 列。"""
    for attr in ("name", "username", "code"):
        val = getattr(principal, attr, None)
        if val:
            return str(val)
    pid = getattr(principal, "id", None)
    return f"principal:{pid}" if pid is not None else "unknown"


def _err(exc: Exception):
    if isinstance(exc, svc.RetrospectiveNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, svc.RetrospectiveConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, svc.RetrospectiveValidation):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail="复盘操作失败")


def _audit(db, tenant_id, user, action, retro_id=None, detail=""):
    audit_write(db, tenant_id, entity_type="retrospective", action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=retro_id, detail=detail)


@router.get("/api/cases")
def cases_api(kind: str | None = None, project_id: int | None = None,
              q: str | None = None, limit: int = 50, offset: int = 0,
              tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
              user=Depends(require_password_current), db: Session = Depends(get_db)):
    """案例中心统一读取（仅来源为复盘的案例）。"""
    tid = _tenant(user, db, tenant_id)
    _require(db, tid, user, "project.read")
    if kind not in (None, "success", "failure"):
        raise HTTPException(status_code=400, detail="kind 必须为 success/failure")
    return svc.list_cases(db, tid, kind=kind, project_id=project_id, q=q,
                          limit=max(1, min(limit, 200)), offset=max(0, offset))


@router.get("/api/cases/{kind}/{case_id}")
def case_detail_api(kind: str, case_id: int,
                    tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
                    user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    _require(db, tid, user, "project.read")
    if kind not in ("success", "failure"):
        raise HTTPException(status_code=400, detail="kind 必须为 success/failure")
    try:
        return svc.case_detail(db, tid, kind, case_id)
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc


@router.get("/api/retrospectives")
def list_api(project_id: int | None = None, tender_id: int | None = None,
             status: str | None = None, limit: int = 50, offset: int = 0,
             tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
             user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    _require(db, tid, user, "project.read")
    return svc.list_retros(db, tid, project_id=project_id, tender_id=tender_id,
                           status=status, limit=max(1, min(limit, 200)),
                           offset=max(0, offset))


@router.post("/api/retrospectives")
def create_api(payload: dict = Body(...),
               tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
               user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    principal = _require(db, tid, user, "project.write")
    tender_id = payload.get("tender_id")
    if not tender_id:
        raise HTTPException(status_code=400, detail="tender_id 必填")
    try:
        row, created = svc.create_or_get(
            db, tid, int(tender_id), outcome=payload.get("outcome") or "unknown",
            summary=payload.get("summary") or "", actor=_label(principal))
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc
    _audit(db, tid, user, "create" if created else "create_idempotent", row.id)
    return {"created": created, **svc.retro_dict(row)}


@router.get("/api/retrospectives/{retro_id}")
def detail_api(retro_id: int,
               tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
               user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    _require(db, tid, user, "project.read")
    try:
        return svc.retro_dict(svc.get_retro(db, tid, retro_id))
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc


@router.patch("/api/retrospectives/{retro_id}")
def patch_api(retro_id: int, payload: dict = Body(default=None),
              tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
              user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    _require(db, tid, user, "project.write")
    try:
        row = svc.get_retro(db, tid, retro_id)
        row = svc.update_draft(db, row, outcome=payload.get("outcome"),
                               summary=payload.get("summary"))
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc
    _audit(db, tid, user, "update", row.id)
    return svc.retro_dict(row)


@router.post("/api/retrospectives/{retro_id}/findings")
def add_finding_api(retro_id: int, payload: dict = Body(...),
                    tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
                    user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    _require(db, tid, user, "project.write")
    try:
        row = svc.get_retro(db, tid, retro_id)
        item = svc.add_finding(db, row, kind=payload.get("kind", ""),
                               content=payload.get("content", ""),
                               title=payload.get("title", ""),
                               evidence_kind=payload.get("evidence_kind", ""),
                               evidence_id=payload.get("evidence_id"),
                               evidence_note=payload.get("evidence_note", ""))
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc
    _audit(db, tid, user, "add_finding", row.id, f"{item.kind}#{item.id}")
    return {"id": item.id, "kind": item.kind}


@router.delete("/api/retrospectives/{retro_id}/findings/{finding_id}")
def del_finding_api(retro_id: int, finding_id: int,
                    tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
                    user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    _require(db, tid, user, "project.write")
    try:
        row = svc.get_retro(db, tid, retro_id)
        svc.delete_finding(db, row, finding_id)
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc
    _audit(db, tid, user, "remove_finding", retro_id, f"finding#{finding_id}")
    return {"deleted": finding_id}


@router.post("/api/retrospectives/{retro_id}/submit")
def submit_api(retro_id: int,
               tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
               user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    principal = _require(db, tid, user, "project.write")
    try:
        row = svc.submit(db, svc.get_retro(db, tid, retro_id), _label(principal))
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc
    _audit(db, tid, user, "submit", row.id)
    return svc.retro_dict(row)


@router.post("/api/retrospectives/{retro_id}/confirm")
def confirm_api(retro_id: int,
                tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
                user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    principal = _require(db, tid, user, "review.accept")
    try:
        row = svc.confirm(db, svc.get_retro(db, tid, retro_id), _label(principal))
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc
    self_review = bool(row.submitted_by) and row.submitted_by == row.confirmed_by
    _audit(db, tid, user, "confirm", row.id,
           f"self_review={str(self_review).lower()}")
    return svc.retro_dict(row)


@router.post("/api/retrospectives/{retro_id}/reject")
def reject_api(retro_id: int, payload: dict = Body(default=None),
               tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
               user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    principal = _require(db, tid, user, "review.accept")
    try:
        row = svc.reject(db, svc.get_retro(db, tid, retro_id), _label(principal),
                         (payload or {}).get("reason", ""))
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc
    _audit(db, tid, user, "reject", row.id)
    return svc.retro_dict(row)


@router.post("/api/retrospectives/{retro_id}/deposit")
def deposit_api(retro_id: int,
                tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
                user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid = _tenant(user, db, tenant_id)
    _require(db, tid, user, "project.write")
    try:
        row = svc.get_retro(db, tid, retro_id)
        result = svc.deposit_knowledge(db, row)
    except svc.RetrospectiveError as exc:
        raise _err(exc) from exc
    _audit(db, tid, user, "deposit", row.id,
           f"doc#{result.get('knowledge_document_id')} idempotent={result.get('idempotent')}")
    return result
