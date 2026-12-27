"""Phase 36 bid assembly HTTP API."""
from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

import bid_assembly_service as svc
import rbac as rbac_service
from artifact_store import LocalArtifactStore, ArtifactStoreError
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import resolve_tenant_for_user, tenant_ids_for_user
from models import BidArtifact, BidValidationFinding, User
from observability import record_audit

router = APIRouter(tags=["bid-assembly"])


def _body(payload: Any) -> dict:
    if not isinstance(payload, dict): raise HTTPException(400, "请求体必须为 JSON 对象")
    return payload


def _actor(db, user, requested, permission):
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None or not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限或未绑定身份主体")
    auth_user = db.query(User).filter(User.id == user.id).first()
    return tenant_id, principal, (auth_user.username if auth_user else f"user:{user.id}")


def _error(exc):
    if isinstance(exc, (svc.AssemblyTenancyError, svc.AssemblyNotFound)): return HTTPException(404, "资源不存在或不属于当前租户")
    if isinstance(exc, svc.AssemblyLifecycleError): return HTTPException(409, str(exc))
    if isinstance(exc, (svc.AssemblyValidationError, ArtifactStoreError)): return HTTPException(400, str(exc))
    return HTTPException(400, "投标文件组装请求未通过校验")


def _audit(db, tenant_id, principal, action, entity_id, detail=""):
    record_audit(db, tenant_id, user_id=principal.id, entity_type="bid_assembly", entity_id=entity_id, action=action, detail=detail)


@router.post("/api/bid-assemblies")
def ensure(payload: Any = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.write")
    try:
        row = svc.ensure_assembly(db, tid, int(body["tender_id"]), actor, body.get("name")); db.commit(); _audit(db, tid, principal, "create", row.id)
        return svc.assembly_dict(db, row)
    except svc.AssemblyError as exc: db.rollback(); raise _error(exc) from exc


@router.get("/api/bid-assemblies/{assembly_id}")
def get(assembly_id: int, tenant_id: int = Query(None), user=Depends(require_password_current), db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    tid, _, _ = _actor(db, user, tenant_id, "bid_assembly.read")
    try: return svc.assembly_dict(db, svc.get_assembly(db, tid, assembly_id))
    except svc.AssemblyError as exc: raise _error(exc) from exc


@router.post("/api/bid-assemblies/{assembly_id}/versions")
def create_version(assembly_id: int, payload: Any = Body(default={}), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.write")
    try:
        row = svc.create_version(db, tid, assembly_id, actor, body.get("note", "")); db.commit(); _audit(db, tid, principal, "create_version", assembly_id, f"v{row.version_no}")
        return svc.version_dict(db, row)
    except svc.AssemblyError as exc: db.rollback(); raise _error(exc) from exc


@router.post("/api/bid-assembly-versions/{version_id}/revision")
def revision(version_id: int, payload: Any = Body(default={}), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.write")
    try:
        row = svc.create_revision(db, tid, version_id, actor); db.commit(); _audit(db, tid, principal, "revise", row.bid_assembly_id, f"v{row.version_no}")
        return svc.version_dict(db, row)
    except svc.AssemblyError as exc: db.rollback(); raise _error(exc) from exc


@router.post("/api/bid-assembly-versions/{version_id}/manifest")
def add_item(version_id: int, payload: Any = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.write")
    try:
        row = svc.add_manifest_item(db, tid, version_id, item_key=str(body["item_key"]), title=str(body["title"]), category=str(body.get("category", "TECHNICAL")), sequence_no=int(body.get("sequence_no", 1)), required=bool(body.get("required", True)), manual_content=body.get("manual_content")); db.commit(); _audit(db, tid, principal, "manifest_add", version_id, row.item_key)
        return svc.version_dict(db, svc.get_version(db, tid, version_id))
    except (svc.AssemblyError, KeyError, ValueError) as exc: db.rollback(); raise _error(exc) from exc


@router.post("/api/bid-manifest-items/{item_id}/sources")
def bind(item_id: int, payload: Any = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.write")
    try:
        row = svc.bind_source(db, tid, item_id, str(body["source_type"]), int(body["source_id"])); db.commit(); _audit(db, tid, principal, "source_bind", item_id, f"{row.source_type}#{row.source_id}")
        return {"id": row.id, "source_type": row.source_type, "source_id": row.source_id, "source_version": row.source_version, "source_digest": row.source_digest}
    except (svc.AssemblyError, KeyError, ValueError) as exc: db.rollback(); raise _error(exc) from exc


@router.post("/api/bid-assembly-versions/{version_id}/validate")
def validate(version_id: int, payload: Any = Body(default={}), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.review")
    try:
        run = svc.validate(db, tid, version_id, actor); db.commit(); findings = db.query(BidValidationFinding).filter_by(validation_run_id=run.id, tenant_id=tid).all(); _audit(db, tid, principal, "validate", version_id, run.status)
        return {"id": run.id, "status": run.status, "findings": [{"id": f.id, "severity": f.severity, "code": f.code, "message": f.message, "acknowledged_by": f.acknowledged_by} for f in findings]}
    except svc.AssemblyError as exc: db.rollback(); raise _error(exc) from exc


@router.post("/api/bid-validation-findings/{finding_id}/acknowledge")
def acknowledge(finding_id: int, payload: Any = Body(...), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.review")
    try:
        row = svc.acknowledge_warning(db, tid, finding_id, actor, str(body.get("reason", ""))); db.commit(); _audit(db, tid, principal, "acknowledge_warning", finding_id, row.acknowledged_reason)
        return {"id": row.id, "acknowledged_by": row.acknowledged_by}
    except svc.AssemblyError as exc: db.rollback(); raise _error(exc) from exc


@router.post("/api/bid-assembly-versions/{version_id}/submit-review")
def submit_review(version_id: int, payload: Any = Body(default={}), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.review")
    try:
        svc.submit_review(db, tid, version_id, actor); db.commit(); _audit(db, tid, principal, "submit_review", version_id)
        return svc.version_dict(db, svc.get_version(db, tid, version_id))
    except svc.AssemblyError as exc: db.rollback(); raise _error(exc) from exc


@router.post("/api/bid-assembly-versions/{version_id}/freeze")
def freeze(version_id: int, payload: Any = Body(default={}), user=Depends(require_password_current), db: Session = Depends(get_db)):
    body = _body(payload); tid, principal, actor = _actor(db, user, body.get("tenant_id"), "bid_assembly.freeze")
    try:
        snap, artifact = svc.freeze(db, tid, version_id, actor); db.commit(); _audit(db, tid, principal, "freeze", version_id, artifact.sha256)
        return {"version": svc.version_dict(db, svc.get_version(db, tid, version_id)), "snapshot": {"id": snap.id, "digest": snap.snapshot_digest}, "artifact": {"id": artifact.id, "file_name": artifact.file_name, "sha256": artifact.sha256, "size_bytes": artifact.size_bytes}}
    except Exception as exc:
        db.rollback()
        if isinstance(exc, (svc.AssemblyError, ArtifactStoreError)): raise _error(exc) from exc
        raise


# ---------------------------------------------------------------------------
# 制品下载的租户解析与授权（TENANT_ARTIFACT_ACCESS_FIX_01）
# ---------------------------------------------------------------------------
# 背景：`GET /api/bid-artifacts/{id}/download` 原先要求客户端必须显式给出租户，
# 否则走 ``resolve_tenant_for_user`` 的「唯一成员关系」分支 → 多租户用户恒定 403。
# 制品下载是**资源寻址**（URL 里已带 artifact_id），租户可由资源自身锚定，
# 再与调用者的有效成员关系求交；这不是放宽校验，而是把「请求里没写租户」这一
# 信息缺失补上，跨租户仍然取不到任何数据。
#
# 授权仍分两层，且**不做管理员越权**：
#   1) 租户层：artifact.tenant_id ∈ 调用者的「已激活租户成员关系」集合；
#   2) 权限层：已绑定身份主体 → 严格 RBAC（bid_assembly.read）；
#      未绑定 → 仅 legacy admin/manager 回退（与 rbac.has_review_permission
#      同规则：桥接缺失是数据问题，不等于该用户在其所属租户内没有读权限）。
_LEGACY_READ_FALLBACK_ROLES = frozenset({"admin", "manager"})


def _download_tenant_id(db: Session, user, requested, artifact_id: int) -> int:
    """解析本次下载的租户：显式指定优先，缺省时由制品自身租户锚定。"""
    if requested is not None:
        # 显式选择：必须属于调用者，否则 404（不泄露租户存在性）。
        return resolve_tenant_for_user(db, user.id, requested)
    allowed = set(tenant_ids_for_user(db, user.id))
    owner = (db.query(BidArtifact.tenant_id)
             .filter(BidArtifact.id == artifact_id).first())
    if owner is None or owner[0] not in allowed:
        # 制品不存在 与 制品属于他人租户 返回同一响应，避免枚举。
        raise HTTPException(404, "制品不存在或不属于当前租户")
    return owner[0]


def _authorize_download(db: Session, user, tenant_id: int) -> None:
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is not None:
        if not rbac_service.has_permission(db, tenant_id, principal.id, "bid_assembly.read"):
            raise HTTPException(403, "缺少 bid_assembly.read 权限")
        return
    if getattr(user, "role", None) in _LEGACY_READ_FALLBACK_ROLES:
        return
    raise HTTPException(403, "缺少 bid_assembly.read 权限或未绑定身份主体")


@router.get("/api/bid-artifacts/{artifact_id}/download")
def download(artifact_id: int, tenant_id: int = Query(None),
             x_tenant_id: int | None = Header(default=None, alias="X-Tenant-ID"),
             user=Depends(require_password_current), db: Session = Depends(get_db)):
    # 查询参数与 X-Tenant-ID 头同义（前端两者都发）；查询参数优先。
    requested = tenant_id if tenant_id is not None else x_tenant_id
    tid = _download_tenant_id(db, user, requested, artifact_id)
    _authorize_download(db, user, tid)
    row = db.query(BidArtifact).filter_by(id=artifact_id, tenant_id=tid).first()
    if row is None: raise HTTPException(404, "制品不存在或不属于当前租户")
    try: data = LocalArtifactStore().read_verified(tid, row.storage_key, row.sha256)
    except (ArtifactStoreError, FileNotFoundError) as exc: raise HTTPException(409, "制品完整性验证失败") from exc
    return Response(data, media_type=row.media_type, headers={"Content-Disposition": f'attachment; filename="{row.file_name}"', "X-Artifact-SHA256": row.sha256})
