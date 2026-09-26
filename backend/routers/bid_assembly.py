"""Phase 36 bid assembly HTTP API."""
from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

import bid_assembly_service as svc
import rbac as rbac_service
from artifact_store import LocalArtifactStore, ArtifactStoreError
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import resolve_tenant_for_user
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


@router.get("/api/bid-artifacts/{artifact_id}/download")
def download(artifact_id: int, tenant_id: int = Query(None), user=Depends(require_password_current), db: Session = Depends(get_db)):
    tid, _, _ = _actor(db, user, tenant_id, "bid_assembly.read")
    row = db.query(BidArtifact).filter_by(id=artifact_id, tenant_id=tid).first()
    if row is None: raise HTTPException(404, "制品不存在或不属于当前租户")
    try: data = LocalArtifactStore().read_verified(tid, row.storage_key, row.sha256)
    except (ArtifactStoreError, FileNotFoundError) as exc: raise HTTPException(409, "制品完整性验证失败") from exc
    return Response(data, media_type=row.media_type, headers={"Content-Disposition": f'attachment; filename="{row.file_name}"', "X-Artifact-SHA256": row.sha256})
