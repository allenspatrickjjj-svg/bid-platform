"""Reusable Provider recovery acceptance runner.

Real execution requires ALL of:
  --execute-real-provider --expected-provider ID --expected-model ID
  --authorization-reference NONEMPTY_CONTROLLER_REFERENCE

The authorization reference identifies an external, explicit Controller grant;
this program cannot create that grant. Its local ledger atomically consumes one
Transport attempt for the unique run. A second process cannot consume it again.
Without the real-execution switch the runner always uses a controlled Transport
and a newly allocated offline run id, so it cannot accidentally call a Provider.

Only the caller-designated temporary directory is used for the isolated SQLite
ledger, acceptance database and redacted result. Offline fixtures never read
Provider credentials or production configuration. Real mode uses the existing
service only after the explicit flags above and never changes configuration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import uuid
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

RUN_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{7,79}$")
EXPECTED_BUSINESS_FIELDS = (
    "title", "outline", "content", "key_points", "materials_needed",
    "engine", "note",
)
LEDGER_TABLE = "provider_call_ledger"
LEDGER_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {LEDGER_TABLE} (
    run_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    authorization_reference TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('CONSUMED', 'COMPLETED')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
)
"""
RUN_SCOPED_TABLES = (
    "ai_executions", "ai_execution_events", "ai_execution_reviews",
    "ai_execution_token_usage", "audit_logs", "tenants", "users", "tenant_users",
    "legacy_user_memberships", "memberships", "organizations", "projects",
)


class AcceptanceError(RuntimeError):
    """Safe, stable acceptance preparation or verification failure."""


def _validate_run_id(run_id: str) -> str:
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise AcceptanceError("RUN_ID_INVALID")
    return run_id


def _temporary_directory(path: str | Path) -> Path:
    target = Path(path).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if not target.is_dir():
        raise AcceptanceError("TEMP_DIRECTORY_INVALID")
    return target


def _claim_run_workspace(root: Path, run_id: str) -> Path:
    """Reserve a unique run directory before Fixture or Transport preparation."""
    workspace = root / run_id
    try:
        workspace.mkdir()
        return workspace
    except FileExistsError as exc:
        raise AcceptanceError("RUN_ID_ALREADY_CLAIMED") from exc


def _reject_previously_consumed_run(root: Path, run_id: str) -> None:
    """Real authorization outlives its run database and blocks offline replay."""
    ledger_path = root / "authorization.sqlite3"
    if not ledger_path.is_file():
        return
    ledger = sqlite3.connect(str(ledger_path))
    try:
        table = ledger.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (LEDGER_TABLE,),
        ).fetchone()
        if table is None:
            raise AcceptanceError("AUTHORIZATION_LEDGER_INVALID")
        consumed = ledger.execute(
            f"SELECT 1 FROM {LEDGER_TABLE} WHERE run_id=?", (run_id,),
        ).fetchone()
        if consumed is not None:
            raise AcceptanceError("AUTHORIZATION_ALREADY_CONSUMED")
    finally:
        ledger.close()


def _fingerprint(provider_id: str, model_id: str, max_tokens: int) -> str:
    safe_request = {
        "capability": "module_rewrite", "provider_id": provider_id,
        "model_id": model_id, "max_tokens": max_tokens,
        "temperature": 0, "legacy_chat_json": None,
    }
    return hashlib.sha256(json.dumps(
        safe_request, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()


def consume_authorization(
    ledger_path: Path, *, run_id: str, provider_id: str, model_id: str,
    authorization_reference: str, max_tokens: int,
) -> str:
    """Atomically claim exactly one Transport attempt, including across processes."""
    _validate_run_id(run_id)
    if not authorization_reference.strip():
        raise AcceptanceError("CONTROLLER_AUTHORIZATION_REQUIRED")
    fingerprint = _fingerprint(provider_id, model_id, max_tokens)
    connection = sqlite3.connect(str(ledger_path), timeout=5, isolation_level=None)
    try:
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute(LEDGER_SCHEMA)
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO provider_call_ledger "
                "(run_id, provider_id, model_id, authorization_reference, "
                "request_fingerprint, state) VALUES (?, ?, ?, ?, ?, 'CONSUMED')",
                (run_id, provider_id, model_id,
                 authorization_reference.strip(), fingerprint),
            )
            connection.execute("COMMIT")
        except sqlite3.IntegrityError as exc:
            connection.execute("ROLLBACK")
            raise AcceptanceError("AUTHORIZATION_ALREADY_CONSUMED") from exc
        except sqlite3.OperationalError as exc:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise AcceptanceError("AUTHORIZATION_LEDGER_BUSY") from exc
        return fingerprint
    finally:
        connection.close()


def complete_authorization(ledger_path: Path, run_id: str) -> None:
    connection = sqlite3.connect(str(ledger_path), timeout=0, isolation_level=None)
    try:
        cursor = connection.execute(
            "UPDATE provider_call_ledger SET state='COMPLETED', "
            "completed_at=CURRENT_TIMESTAMP WHERE run_id=? AND state='CONSUMED'",
            (run_id,),
        )
        if cursor.rowcount != 1:
            raise AcceptanceError("AUTHORIZATION_COMPLETION_MISMATCH")
    finally:
        connection.close()


class SingleAttemptTransport:
    """Delegate only to an injected controlled or explicitly authorized Transport."""

    def __init__(self, delegate):
        self.delegate = delegate
        self.calls = []
        self.entered = False

    def post(self, url, headers, json_payload, timeout_seconds):
        if self.entered:
            raise AcceptanceError("TRANSPORT_ATTEMPT_EXCEEDED")
        self.entered = True
        # Keep only non-sensitive request facts; never log headers or payload.
        self.calls.append({
            "max_tokens": json_payload.get("max_tokens"),
            "temperature": json_payload.get("temperature"),
            "timeout_seconds": timeout_seconds,
        })
        if self.calls != [{
            "max_tokens": 3000, "temperature": 0,
            "timeout_seconds": timeout_seconds,
        }]:
            raise AcceptanceError("REQUEST_BUDGET_MISMATCH")
        return self.delegate.post(url, headers, json_payload, timeout_seconds)


def _controlled_transport(*, failure: str | None):
    from ai.adapters.transport import TransportResponse
    from helpers import FakeHttpTransport, openai_body

    if failure == "provider":
        body = {"error": {"type": "controlled_provider_failure"}}
        return FakeHttpTransport(response=TransportResponse(
            status_code=503, text=json.dumps(body), json_body=body,
        ))
    content = json.dumps({
        "title": "Controlled offline title", "outline": ["Controlled outline"],
        "content": "Controlled offline content", "key_points": ["Controlled point"],
        "materials_needed": ["Controlled material"],
    })
    if failure == "schema":
        body = openai_body(content='{"title": "missing-content"}')
    else:
        body = openai_body(content=content)
    return FakeHttpTransport(response=TransportResponse(
        status_code=200, text=json.dumps(body), json_body=body,
    ))


def _new_session(database_path: Path):
    from database import Base

    engine = create_engine(
        "sqlite:///" + database_path.as_posix(),
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(bind=engine)


def _seed_identities(db, run_id: str):
    import rbac
    from models import (
        LegacyUserMembership, Membership, Organization, Project, Tenant,
        TenantUser, User,
    )

    tenant = Tenant(code=run_id, name="Isolated Provider Acceptance")
    other = Tenant(code=run_id + "-other", name="Isolated Other Tenant")
    creator = User(username=run_id + "-creator", name="Creator", role="member", password_hash="unused")
    reviewer = User(username=run_id + "-reviewer", name="Reviewer", role="member", password_hash="unused")
    outsider = User(username=run_id + "-outsider", name="Outsider", role="member", password_hash="unused")
    db.add_all([tenant, other, creator, reviewer, outsider])
    db.flush()
    principal = TenantUser(
        tenant_id=tenant.id, username=run_id + "-principal", name="Reviewer",
        password_hash="unused", status="active",
    )
    db.add(principal)
    db.flush()
    db.add_all([
        LegacyUserMembership(user_id=creator.id, tenant_id=tenant.id, role_code="member"),
        LegacyUserMembership(
            user_id=reviewer.id, tenant_id=tenant.id, role_code="member",
            tenant_user_id=principal.id,
        ),
        LegacyUserMembership(user_id=outsider.id, tenant_id=other.id, role_code="member"),
    ])
    db.add(Project(name=run_id, tenant_id=tenant.id))
    rbac.ensure_system_rbac(db)
    role = rbac.create_role(db, tenant.id, run_id + "-review", "Isolated reviewer")
    rbac.assign_permission_to_role(db, role.id, "agent.review")
    organization = Organization(tenant_id=tenant.id, code=run_id + "-org", name="Isolated org")
    db.add(organization)
    db.flush()
    db.add(Membership(
        tenant_id=tenant.id, organization_id=organization.id,
        user_id=principal.id, role_code=role.code,
    ))
    db.commit()
    assert rbac.has_review_permission(db, tenant.id, reviewer)
    assert not rbac.has_review_permission(db, tenant.id, creator)
    assert not rbac.has_review_permission(db, tenant.id, outsider)
    db.info["legacy_tenant_id"] = tenant.id
    project = db.query(Project).filter_by(name=run_id).one()
    return tenant, project, creator, reviewer, outsider


def _safe_error(exc: Exception) -> dict:
    cause = getattr(exc, "__cause__", None)
    return {
        "class": type(exc).__name__,
        "http_status": getattr(exc, "status_code", None),
        "error_code": getattr(exc, "detail", None),
        "cause_class": type(cause).__name__ if cause else None,
        "cause_error_code": getattr(cause, "error_code", None),
        "cause_http_status": (
            getattr(cause, "metadata", {}).get("http_status") if cause else None
        ),
        "unavailable_reason": (
            "AI_SERVICE_UNAVAILABLE" if type(cause).__name__ == "AIServiceUnavailableError" else None
        ),
    }


def run_acceptance(
    workspace: Path, *, run_id: str, provider_id: str, model_id: str,
    transport_factory=None, service_factory=None, authorized=False,
) -> dict:
    """Run one real business path and verify success or the exact failure contract."""
    if transport_factory is None and not authorized:
        # Only the CLI's atomically consumed real branch may set this flag.
        raise AcceptanceError("REAL_SERVICE_REQUIRES_CONSUMED_AUTHORIZATION")
    import audit_ops
    from ai.execution_persistence import ExecutionPersistenceService, _event_hash
    from ai.human_gate import HumanGateService
    from models import (
        AIExecution, AIExecutionEvent, AIExecutionReviewRecord,
        AIExecutionTokenUsage, AuditLog,
    )
    from routers import ai as route
    from structured_logging import bind_request_context, reset_request_context

    original_service = route.get_service()
    service = service_factory() if service_factory else original_service
    original_service_generate = service.generate_with_fallback
    engine, Session = _new_session(workspace / "acceptance.sqlite3")
    db = Session()
    tenant = project = creator = reviewer = outsider = None
    metadata = {}
    counted = None
    original_audit_write = audit_ops.audit_write
    original_load_config = route.load_config
    tokens = None
    result = {
        "run_id": run_id, "expected_provider": provider_id,
        "expected_model": model_id, "outcome": "FAIL", "transport_calls": 0,
        "real_provider_calls": 0, "review_lifecycle": "NOT_EXECUTED",
        "authorization_state": "CONTROLLED_OFFLINE" if transport_factory else "CONSUMED",
        "diagnostics": {},
    }
    try:
        tenant, project, creator, reviewer, outsider = _seed_identities(db, run_id)
        decision = service.router.route(__import__("ai.entities", fromlist=["RoutingRequest"]).RoutingRequest(
            capability="module_rewrite",
        ))
        if (decision.provider_id, decision.model_id) != (provider_id, model_id):
            raise AcceptanceError("PROVIDER_MODEL_ROUTE_MISMATCH")
        if not service.is_available("module_rewrite"):
            raise AcceptanceError("PROVIDER_NOT_AVAILABLE")
        adapter = service.runtime.get("openai_compat")
        from ai.adapters.openai_compat import OpenAICompatibleAdapter
        from ai.entities import AdapterType

        if transport_factory is not None:
            # A controlled Adapter instance avoids sharing any state with the
            # router's real Service, even when both are used in one process.
            adapter = OpenAICompatibleAdapter(
                transport_factory(), adapter._secrets,
            )
            service.runtime.remove(AdapterType.OPENAI_COMPAT)
            service.runtime.register(AdapterType.OPENAI_COMPAT, adapter)
        counted = SingleAttemptTransport(adapter._transport)
        adapter._transport = counted
        route.get_service = lambda: service
        # Legacy is explicitly disabled; this is only non-secret execution
        # metadata for the preflight and initial Execution projection.
        route.load_config = lambda: {
            "provider": provider_id, "model": model_id,
            "enabled": False, "api_key": "", "base_url": "",
        }
        original_service_generate = service.generate_with_fallback

        def bounded_call(capability, **kwargs):
            kwargs.update(
                max_tokens=3000, temperature=0, legacy_chat_json=None,
                request_id=run_id, trace_id=run_id + "-trace",
            )
            # Keep the route-owned metadata object: it is also passed to the
            # production review persistence path below.
            result = original_service_generate(capability, **kwargs)
            metadata.clear()
            metadata.update(kwargs.get("execution_metadata") or {})
            return result

        service.generate_with_fallback = bounded_call
        tokens = bind_request_context(run_id, run_id + "-trace")
        try:
            generated = route.rewrite({
                "project_id": project.id, "module": "isolated-minimal",
                "category": "technical",
            }, db)
            assert counted.entered and len(counted.calls) == 1
            for field in EXPECTED_BUSINESS_FIELDS:
                assert field in generated
            assert isinstance(generated["content"], str) and generated["content"].strip()
            for field in ("outline", "key_points", "materials_needed"):
                assert isinstance(generated[field], list)
                assert all(isinstance(item, str) for item in generated[field])
            assert generated["engine"] == "llm"
            assert generated["execution_id"] == generated["request_id"] == run_id
            execution = db.query(AIExecution).filter_by(request_id=run_id).one()
            review = db.query(AIExecutionReviewRecord).filter_by(request_id=run_id).one()
            assert execution.id == review.execution_id
            assert execution.tenant_id == review.tenant_id == tenant.id
            assert execution.status == review.state == "WAITING_HUMAN"
            assert execution.provider_id == provider_id and execution.model_id == model_id
            assert execution.finish_reason == metadata.get("finish_reason")
            assert execution.total_input_tokens == metadata.get("input_tokens")
            assert execution.total_output_tokens == metadata.get("output_tokens")
            assert execution.total_tokens == metadata.get("total_tokens")
            assert "estimated_input_tokens" not in metadata
            digest = hashlib.sha256(json.dumps(
                {key: generated[key] for key in EXPECTED_BUSINESS_FIELDS},
                ensure_ascii=False, sort_keys=True,
            ).encode("utf-8")).hexdigest()
            assert execution.output_digest == review.content_hash == digest
            assert db.query(AIExecutionEvent).filter_by(
                execution_id=run_id, event_type="HUMAN_REVIEW_REQUIRED",
            ).count() == 1
            assert review.reviewer is None and review.reviewed_at is None
            if all(metadata.get(key) is not None for key in (
                "input_tokens", "output_tokens", "total_tokens",
            )):
                ExecutionPersistenceService(db).record_token_usage(
                    run_id, tenant.id, metadata["input_tokens"], metadata["output_tokens"],
                )
                db.commit()
                usage = db.query(AIExecutionTokenUsage).filter_by(request_id=run_id).one()
                assert usage.execution_id == execution.id
                assert (usage.input_tokens, usage.output_tokens, usage.total_tokens) == (
                    metadata["input_tokens"], metadata["output_tokens"], metadata["total_tokens"],
                )
            reviewer_id, creator_id, outsider_id = reviewer.id, creator.id, outsider.id
            tenant_id = tenant.id
            user_model = type(reviewer)
            db.close()
            db = Session()
            db.info["request_id"] = run_id
            gate = HumanGateService(ExecutionPersistenceService(db))
            assert gate.get_review(run_id).state.value == "WAITING_HUMAN"
            reviewer = db.get(user_model, reviewer_id)
            creator = db.get(user_model, creator_id)
            outsider = db.get(user_model, outsider_id)
            denied = 0
            for user in (creator, outsider):
                try:
                    gate.approve(run_id, tenant_id, user, "must be denied")
                except Exception as exc:
                    assert type(exc).__name__ == "PermissionDeniedError"
                    denied += 1
                    db.rollback()
                else:
                    raise AssertionError("unauthorized approval was allowed")
            assert denied == 2
            assert gate.get_review(run_id).state.value == "WAITING_HUMAN"
            assert db.query(AuditLog).filter_by(entity_type="ai_review").count() == 0

            def fail_audit(*args, **kwargs):
                raise RuntimeError("controlled isolated audit failure")

            audit_ops.audit_write = fail_audit
            try:
                gate.approve(run_id, tenant_id, reviewer, "must roll back")
            except RuntimeError as exc:
                assert str(exc) == "controlled isolated audit failure"
            else:
                raise AssertionError("controlled audit failure did not propagate")
            audit_ops.audit_write = original_audit_write
            assert gate.get_review(run_id).state.value == "WAITING_HUMAN"
            assert db.query(AIExecutionReviewRecord).filter_by(request_id=run_id).one().version == 1
            assert not db.query(AIExecutionEvent).filter_by(
                execution_id=run_id, event_type="HUMAN_APPROVED",
            ).all()
            assert db.query(AuditLog).filter_by(entity_type="ai_review").count() == 0
            approved = gate.approve(run_id, tenant_id, reviewer, "explicit human approval")
            assert approved.state.value == "APPROVED"
            assert approved.reviewer == reviewer.username and approved.reviewed_at is not None
            audit = db.query(AuditLog).filter_by(entity_type="ai_review", action="approve").one()
            assert audit.tenant_id == tenant_id
            events = db.query(AIExecutionEvent).filter_by(execution_id=run_id).all()
            assert {"EXECUTION_CREATED", "HUMAN_REVIEW_REQUIRED", "HUMAN_APPROVED"}.issubset(
                {row.event_type for row in events},
            )
            for row in events:
                expected_hash = _event_hash({
                    "event_id": row.event_id, "execution_id": row.execution_id,
                    "event_type": row.event_type, "tenant_id": row.tenant_id,
                    "timestamp": row.timestamp, "actor": row.actor,
                    "details": json.loads(row.details_json),
                })
                assert row.integrity_hash == expected_hash
            result["outcome"] = "PASS"
            result["review_lifecycle"] = "VERIFIED"
        except Exception as exc:
            db.rollback()
            execution = db.query(AIExecution).filter_by(request_id=run_id).first()
            reviews = db.query(AIExecutionReviewRecord).filter_by(request_id=run_id).count()
            if execution is None or execution.status != "FAILED" or reviews != 0:
                raise AssertionError("failure did not preserve FAILED execution and Review=0") from exc
            failed_events = db.query(AIExecutionEvent).filter_by(
                execution_id=run_id, event_type="EXECUTION_FAILED",
            ).all()
            assert len(failed_events) == 1
            details = json.loads(failed_events[0].details_json)
            assert details["failure_stage"] != "UNKNOWN"
            assert execution.error_code == "AI_EXECUTION_FAILED"
            result["failure"] = _safe_error(exc)
            result["failure_stage"] = details["failure_stage"]
        result["diagnostics"] = {
            "provider_id": metadata.get("provider_id"),
            "model_id": metadata.get("model"),
            "finish_reason": metadata.get("finish_reason"),
            "input_tokens": metadata.get("input_tokens"),
            "output_tokens": metadata.get("output_tokens"),
            "total_tokens": metadata.get("total_tokens"),
        }
        assert len(counted.calls) == 1
        result["transport_calls"] = len(counted.calls)
        return result
    finally:
        route.get_service = lambda: original_service
        route.load_config = original_load_config
        if original_service_generate is not None:
            service.generate_with_fallback = original_service_generate
        audit_ops.audit_write = original_audit_write
        if tokens is not None:
            reset_request_context(tokens)
        db.close()
        engine.dispose()


def verify_cleanup(
    workspace: Path, run_id: str, ledger_path: Path, *, authorized: bool,
) -> dict:
    """A fresh process reads this exact file; it must never create a replacement DB."""
    _validate_run_id(run_id)
    database_path = workspace / "acceptance.sqlite3"
    if not database_path.is_file():
        raise AcceptanceError("ACCEPTANCE_DATABASE_MISSING")
    uri = database_path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'",
        )}
        missing = set(RUN_SCOPED_TABLES) - tables
        if missing:
            raise AcceptanceError("ACCEPTANCE_DATABASE_SCHEMA_INCOMPLETE")
        # Every scoped fixture contains the unique run id in its natural key.
        checks = {
            "ai_executions": ("request_id", run_id),
            "ai_execution_events": ("execution_id", run_id),
            "ai_execution_reviews": ("request_id", run_id),
            "ai_execution_token_usage": ("request_id", run_id),
            "audit_logs": ("detail", "%" + run_id + "%"),
            "tenants": ("code", run_id + "%"),
            "users": ("username", run_id + "%"),
            "tenant_users": ("username", run_id + "%"),
            "organizations": ("code", run_id + "%"),
            "projects": ("name", run_id),
        }
        residue = {}
        for table, (column, value) in checks.items():
            operator = "LIKE" if "%" in value else "="
            residue[table] = connection.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE "{column}" {operator} ?',
                (value,),
            ).fetchone()[0]
        tenant_ids = [row[0] for row in connection.execute(
            "SELECT id FROM tenants WHERE code LIKE ?", (run_id + "%",),
        )]
        for table in ("legacy_user_memberships", "memberships"):
            residue[table] = 0 if not tenant_ids else connection.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE tenant_id IN '
                f'({",".join("?" for _ in tenant_ids)})', tenant_ids,
            ).fetchone()[0]
        if any(residue.values()):
            return {"same_database": True, "residue": residue, "clean": False}
    finally:
        connection.close()
    if authorized:
        ledger = sqlite3.connect(str(ledger_path))
        try:
            state = ledger.execute(
                "SELECT state FROM provider_call_ledger WHERE run_id=?", (run_id,),
            ).fetchone()
            if state != ("COMPLETED",):
                raise AcceptanceError("AUTHORIZATION_COMPLETION_MISMATCH")
        finally:
            ledger.close()
    return {
        "same_database": True, "residue": residue, "clean": True,
        "authorization_state": "COMPLETED" if authorized else "CONTROLLED_OFFLINE",
    }


def cleanup_acceptance(workspace: Path, run_id: str, ledger_path: Path) -> None:
    """Delete only this run's rows in the designated temporary SQLite file.

    The caller must retain the file for an independent read-back. The operation
    is fail-closed when the run is incomplete or its expected fixtures mismatch.
    """
    _validate_run_id(run_id)
    database_path = workspace / "acceptance.sqlite3"
    connection = sqlite3.connect(str(database_path), timeout=5, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("BEGIN IMMEDIATE")
        execution = connection.execute(
            "SELECT id, tenant_id FROM ai_executions WHERE request_id=?", (run_id,),
        ).fetchone()
        review = connection.execute(
            "SELECT execution_id, tenant_id FROM ai_execution_reviews WHERE request_id=?",
            (run_id,),
        ).fetchone()
        if execution is None or review is None or review != execution:
            raise AcceptanceError("CLEANUP_OWNERSHIP_MISMATCH")
        execution_pk, tenant_id = execution
        tenant_ids = [row[0] for row in connection.execute(
            "SELECT id FROM tenants WHERE code LIKE ?", (run_id + "%",),
        )]
        if sorted(tenant_ids) != sorted([tenant_id, tenant_id + 1]):
            raise AcceptanceError("CLEANUP_TENANT_MISMATCH")
        for table in ("ai_execution_token_usage", "ai_execution_reviews"):
            connection.execute(f"DELETE FROM {table} WHERE request_id=?", (run_id,))
        connection.execute("DELETE FROM ai_execution_events WHERE execution_id=?", (run_id,))
        connection.execute("DELETE FROM ai_executions WHERE id=?", (execution_pk,))
        connection.execute("DELETE FROM audit_logs WHERE tenant_id=?", (tenant_id,))
        connection.execute(
            "DELETE FROM role_permissions WHERE role_id IN "
            "(SELECT id FROM roles WHERE tenant_id=?)", (tenant_id,),
        )
        connection.execute("DELETE FROM roles WHERE tenant_id=?", (tenant_id,))
        for table in ("legacy_user_memberships", "memberships"):
            connection.execute(f"DELETE FROM {table} WHERE tenant_id=?", (tenant_id,))
        for table in ("projects", "organizations", "tenant_users"):
            connection.execute(f"DELETE FROM {table} WHERE tenant_id=?", (tenant_id,))
        connection.execute("DELETE FROM users WHERE username LIKE ?", (run_id + "%",))
        connection.execute(
            "DELETE FROM tenants WHERE code LIKE ?", (run_id + "%",),
        )
        if connection.total_changes < 10:
            raise AcceptanceError("CLEANUP_INCOMPLETE")
        connection.execute("COMMIT")
    except Exception:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    finally:
        connection.close()
    result_path = workspace / "result.json"
    if result_path.is_file():
        result_path.unlink()


def remove_temporary_artifacts(
    workspace: Path, run_id: str, ledger_path: Path, *, authorized: bool,
) -> None:
    """Remove named temporary files only after a successful independent read-back."""
    _validate_run_id(run_id)
    if authorized:
        ledger = sqlite3.connect(str(ledger_path), timeout=5, isolation_level=None)
        try:
            ledger.execute("BEGIN IMMEDIATE")
            cursor = ledger.execute(
                "DELETE FROM provider_call_ledger WHERE run_id=? AND state='COMPLETED'",
                (run_id,),
            )
            if cursor.rowcount != 1:
                raise AcceptanceError("AUTHORIZATION_COMPLETION_MISMATCH")
            ledger.execute("COMMIT")
        finally:
            ledger.close()
    (workspace / "acceptance.sqlite3").unlink()
    workspace.rmdir()
    if ledger_path.parent != workspace and not any(ledger_path.parent.iterdir()):
        ledger_path.unlink()
        ledger_path.parent.rmdir()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-root", required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--execute-real-provider", action="store_true")
    parser.add_argument("--expected-provider")
    parser.add_argument("--expected-model")
    parser.add_argument("--authorization-reference")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--offline-failure", choices=("schema", "provider"))
    args = parser.parse_args(argv)
    root = _temporary_directory(args.work_root)
    run_id = _validate_run_id(args.run_id or "offline-" + uuid.uuid4().hex)
    if args.verify_only or args.cleanup:
        workspace = _temporary_directory(root / run_id)
        ledger_path = workspace / "authorization.sqlite3"
        report = verify_cleanup(
            workspace, run_id, ledger_path, authorized=args.execute_real_provider,
        )
        if args.cleanup:
            cleanup_acceptance(workspace, run_id, ledger_path)
            report = verify_cleanup(
                workspace, run_id, ledger_path, authorized=args.execute_real_provider,
            )
            remove_temporary_artifacts(
                workspace, run_id, ledger_path, authorized=args.execute_real_provider,
            )
            report["temporary_files_removed"] = True
        print(json.dumps(report, sort_keys=True))
        return 0
    workspace = _claim_run_workspace(root, run_id)
    ledger_path = workspace / "authorization.sqlite3"
    if not args.execute_real_provider and args.run_id:
        _reject_previously_consumed_run(root, run_id)
    if args.execute_real_provider:
        if not args.expected_provider or not args.expected_model:
            raise AcceptanceError("EXPECTED_PROVIDER_AND_MODEL_REQUIRED")
        provider_id, model_id = args.expected_provider, args.expected_model
        fingerprint = consume_authorization(
            ledger_path, run_id=run_id, provider_id=provider_id, model_id=model_id,
            authorization_reference=args.authorization_reference or "", max_tokens=3000,
        )
        service_factory = transport_factory = None
    else:
        if args.authorization_reference:
            raise AcceptanceError("OFFLINE_RUN_MUST_NOT_USE_REAL_AUTHORIZATION")
        provider_id, model_id = "svcprov", "svc-model"
        from test_ai_service import ServiceFixture
        os.environ["TEST_AI_API_KEY"] = "controlled-offline-not-a-secret"
        fixture = ServiceFixture()
        service_factory = lambda: fixture.service
        transport_factory = lambda: _controlled_transport(failure=args.offline_failure)
        fingerprint = _fingerprint(provider_id, model_id, 3000)
    try:
        report = run_acceptance(
            workspace, run_id=run_id, provider_id=provider_id, model_id=model_id,
            transport_factory=transport_factory, service_factory=service_factory,
            authorized=args.execute_real_provider,
        )
        if args.execute_real_provider:
            report["real_provider_calls"] = report["transport_calls"]
            complete_authorization(ledger_path, run_id)
        report["request_fingerprint"] = fingerprint
        report["cleanup_command"] = (
            f"{Path(sys.executable)} {Path(__file__).resolve()} "
            f"--work-root {root} --run-id {run_id} --cleanup"
        )
        (workspace / "result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return 0 if report["outcome"] == "PASS" else 2
    except Exception:
        # A real Provider result is never guessed or replaced by a fake result.
        if args.execute_real_provider:
            complete_authorization(ledger_path, run_id)
        raise


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AcceptanceError as exc:
        print(json.dumps({"error": str(exc)}, sort_keys=True), file=sys.stderr)
        raise SystemExit(64)
