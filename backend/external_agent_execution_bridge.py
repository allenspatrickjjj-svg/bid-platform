"""Authoritative TASK-005 <-> ExternalDispatch execution bridge.

The collaboration Gateway owns Gate A/B and human import.  This module only
creates server-scoped dispatch records and validates callback provenance.  It
never calls a connector and never approves or imports business content.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from execution_runtime.transaction import commit_or_flush
from models import AITaskPackage, BizProject, ExternalDispatch, ExternalExecutionAttempt
from models_agent_collaboration import ExternalAgentResult, ExternalAgentTask

ATTEMPT_REF_PREFIX = "external-attempt:"


def _package_task_id(task: ExternalAgentTask) -> str:
    return f"external-agent-task-{task.task_id}-r{task.retry_count or 0}"


def dispatch_collaboration_task(db: Session, task: ExternalAgentTask) -> dict[str, Any]:
    """Create the unique execution/package/dispatch/attempt chain after Gate A."""
    project = db.query(BizProject).filter_by(
        id=task.bid_id, tenant_id=task.tenant_id).first()
    if project is None:
        raise HTTPException(403, "PROJECT_SCOPE_REQUIRED")
    package_task_id = _package_task_id(task)
    existing_package = db.query(AITaskPackage).filter_by(
        tenant_id=task.tenant_id, task_id=package_task_id).first()
    if existing_package is not None:
        raise HTTPException(409, "DISPATCH_ALREADY_EXISTS")
    execution_id = f"agent-exec-{task.task_id}-{task.retry_count or 0}-{uuid.uuid4().hex}"
    package = AITaskPackage(
        tenant_id=task.tenant_id,
        project_id=project.id,
        task_id=package_task_id,
        agent=task.provider,
        objective=task.task_instruction,
        allowed_context=json.dumps({
            "external_agent_task_id": task.task_id,
            "project_id": project.id,
            "context_package_id": task.context_package_id,
            "requested_sections": task.requested_sections or [],
        }, ensure_ascii=False),
        input_json=json.dumps({
            "external_agent_task_id": task.task_id,
            "project_id": project.id,
            "execution_id": execution_id,
        }, ensure_ascii=False),
        constraints=json.dumps({"human_gate_b_required": True}),
        output_schema=json.dumps({
            "type": "object",
            "required": ["proposed_sections", "citations"],
        }),
        status="created",
    )
    dispatch = ExternalDispatch(
        tenant_id=task.tenant_id,
        task_id=package_task_id,
        requested_by=str(task.requested_by),
        status="DISPATCHED",
    )
    db.add(package)
    db.flush()
    db.add(dispatch)
    db.flush()
    attempt = ExternalExecutionAttempt(
        tenant_id=task.tenant_id,
        dispatch_id=dispatch.id,
        attempt_no=(task.retry_count or 0) + 1,
        idempotency_key=f"external-agent-{task.task_id}-{task.retry_count or 0}",
        status="DISPATCHED",
    )
    db.add(attempt)
    db.flush()
    return {
        "execution_id": execution_id,
        "task_package_id": package_task_id,
        "dispatch_id": dispatch.id,
        "attempt_id": attempt.id,
    }


def current_attempt(db: Session, tenant_id: int, attempt_id: int) -> tuple[
        ExternalExecutionAttempt, ExternalDispatch, AITaskPackage, ExternalAgentTask]:
    """Resolve and fully validate callback ownership, freshness and execution scope."""
    attempt = db.query(ExternalExecutionAttempt).filter_by(
        id=attempt_id, tenant_id=tenant_id).first()
    if attempt is None:
        raise HTTPException(404, "CALLBACK_ATTEMPT_NOT_FOUND")
    dispatch = db.query(ExternalDispatch).filter_by(
        id=attempt.dispatch_id, tenant_id=tenant_id).first()
    package = None if dispatch is None else db.query(AITaskPackage).filter_by(
        task_id=dispatch.task_id, tenant_id=tenant_id).first()
    if dispatch is None or package is None:
        raise HTTPException(404, "CALLBACK_DISPATCH_NOT_FOUND")
    try:
        task_input = json.loads(package.input_json or "{}")
        task_id = int(task_input["external_agent_task_id"])
        project_id = int(task_input["project_id"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(409, "CALLBACK_SCOPE_INVALID") from exc
    task = db.query(ExternalAgentTask).filter_by(
        task_id=task_id, tenant_id=tenant_id, bid_id=project_id).first()
    if task is None or package.project_id != project_id:
        raise HTTPException(404, "CALLBACK_TASK_NOT_FOUND")
    if package.task_id != _package_task_id(task):
        raise HTTPException(409, "STALE_EXECUTION_CALLBACK")
    latest = db.query(ExternalExecutionAttempt).filter_by(
        tenant_id=tenant_id, dispatch_id=dispatch.id).order_by(
        ExternalExecutionAttempt.attempt_no.desc()).first()
    if latest is None or latest.id != attempt.id:
        raise HTTPException(409, "STALE_EXECUTION_CALLBACK")
    replayable = (attempt.status == "SUBMITTED"
                  and task.status in ("WAITING_RESULT_REVIEW", "ACCEPTED", "REJECTED"))
    if not task.human_gate_a_approved or (
            task.status not in ("QUEUED", "RUNNING") and not replayable):
        raise HTTPException(409, "CALLBACK_EXECUTION_STATE_INVALID")
    if attempt.status not in ("CLAIMED", "RUNNING", "SUBMITTED", "EXPIRED"):
        raise HTTPException(409, "CALLBACK_ATTEMPT_STATE_INVALID")
    if attempt.status == "SUBMITTED":
        return attempt, dispatch, package, task
    from routers.external_dispatch import _lease_active, _settle_expired_lease
    if not _lease_active(attempt):
        if attempt.status == "EXPIRED":
            raise HTTPException(409, "CALLBACK_LEASE_EXPIRED")
        db.info["callback_expiring_attempt_id"] = attempt.id
        _settle_expired_lease(db, attempt, commit=False)
        db.info.pop("callback_expiring_attempt_id", None)
        db.info["callback_expired_attempt_id"] = attempt.id
        raise HTTPException(409, "CALLBACK_LEASE_EXPIRED")
    return attempt, dispatch, package, task


def stage_callback_result(db: Session, tenant_id: int, attempt_id: int,
                          payload: dict[str, Any], *, executor: str,
                          principal_id: int, commit: bool = True) -> dict[str, Any]:
    """Commit callback, attempt and audit together, leaving Gate B untouched."""
    if not executor or not principal_id:
        raise HTTPException(403, "CALLBACK_IDENTITY_REQUIRED")
    attempt, dispatch, package, task = current_attempt(db, tenant_id, attempt_id)
    if attempt.executor != executor:
        raise HTTPException(403, "CALLBACK_EXECUTOR_MISMATCH")
    if not isinstance(payload, dict):
        raise HTTPException(422, "CALLBACK_RESULT_INVALID")
    proposed = payload.get("proposed_sections")
    citations = payload.get("citations")
    if not isinstance(proposed, dict) or not isinstance(citations, list):
        raise HTTPException(422, "CALLBACK_RESULT_SCHEMA_INVALID")
    reference = f"{ATTEMPT_REF_PREFIX}{attempt.id}"
    digest = hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    if attempt.status == "SUBMITTED":
        if attempt.submission_digest != digest:
            raise HTTPException(409, "DUPLICATE_CALLBACK_CONTENT_CONFLICT")
        duplicate = db.query(ExternalAgentResult).filter_by(
            tenant_id=tenant_id, task_id=task.task_id,
            raw_response_ref=reference).first()
        if duplicate is None:
            raise HTTPException(409, "CALLBACK_RESULT_PROVENANCE_MISMATCH")
        return {"success": True, "result_id": duplicate.result_id,
                "task_id": task.task_id, "status": task.status,
                "idempotent": True, "external_result_is_final": False}
    duplicate = db.query(ExternalAgentResult).filter_by(
        tenant_id=tenant_id, raw_response_ref=reference).first()
    if duplicate is not None:
        raise HTTPException(409, "DUPLICATE_CALLBACK")

    # The authenticated Launcher principal is used only for audit attribution;
    # it is not treated as a human Gate B reviewer or importer.
    from external_agent_gateway import AuthorizationContext, ExternalAgentGateway
    auth_context = AuthorizationContext(
        tenant_id=tenant_id, legacy_user_id=0, principal_id=principal_id,
        actor_username="ExternalLauncher", legacy_role=None,
        correlation_id=f"external-callback-{attempt.id}",
    )
    gateway = ExternalAgentGateway(db, auth_context)
    outcome = gateway.persist_external_callback(
        task=task,
        raw_response=payload,
        proposed_sections=proposed,
        citations=citations,
        raw_response_ref=reference,
        execution_metadata={
            "attempt_id": attempt.id,
            "dispatch_id": dispatch.id,
            "task_package_id": package.task_id,
        },
    )
    outcome["submission_digest"] = hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    attempt.status = "SUBMITTED" if outcome["success"] else "FAILED"
    attempt.submission_digest = outcome["submission_digest"]
    attempt.failure = None if outcome["success"] else "RESULT_VALIDATION_FAILED"
    attempt.updated_at = datetime.now().isoformat()
    dispatch.status = attempt.status
    package.status = "completed" if outcome["success"] else "failed"
    commit_or_flush(db, commit=commit)
    return outcome
