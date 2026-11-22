"""Execution Persistence Service — Database integration for AI executions and token usage.

Responsible for:
1. Persisting execution records
2. Tracking token usage and costs
3. Supporting audit requirements
4. Execution lifecycle management

Security:
- No full prompt/response storage
- No secret exposure
- Tenant-isolated records
- Append-only audit logging
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .errors import (
    ExecutionPersistenceError,
    ExecutionNotFoundError,
    TenantIsolationError,
)

logger = logging.getLogger("ai.execution.persistence")

# Diagnostic stages are a closed vocabulary; raw upstream text is never an audit field.
_FAILURE_STAGES = frozenset({
    "PROVIDER_EXECUTION", "PROVIDER_REFUSAL", "RESPONSE_JSON_PARSE",
    "RESPONSE_TRUNCATED", "RESPONSE_SCHEMA_VALIDATION",
    "INPUT_BUDGET_EXCEEDED", "OUTPUT_BUDGET_EXCEEDED", "CONTEXT_BUDGET_EXCEEDED",
})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _event_hash(event: Dict[str, Any]) -> str:
    payload = {
        key: event[key] for key in (
            "event_id", "execution_id", "event_type", "tenant_id",
            "timestamp", "actor", "details",
        )
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class ExecutionStatus(str, Enum):
    """Execution lifecycle status."""
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    WAITING_HUMAN = "WAITING_HUMAN"


class ExecutionAuditEvent(str, Enum):
    """Audit event types for append-only logging."""
    EXECUTION_CREATED = "EXECUTION_CREATED"
    EXECUTION_STARTED = "EXECUTION_STARTED"
    PROVIDER_SELECTED = "PROVIDER_SELECTED"
    PROVIDER_FAILED = "PROVIDER_FAILED"
    FALLBACK_USED = "FALLBACK_USED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"
    HUMAN_APPROVED = "HUMAN_APPROVED"
    HUMAN_REJECTED = "HUMAN_REJECTED"
    HUMAN_APPLIED = "HUMAN_APPLIED"
    EXECUTION_UPDATED = "EXECUTION_UPDATED"


class ExecutionRecord:
    """Execution record in database.
    
    Attributes:
        execution_id: Unique execution identifier
        tenant_id: Tenant identifier (enforced)
        request_id: Request identifier
        provider_id: Provider used
        model: Model identifier
        status: Execution status (lifecycle)
        latency_ms: Execution duration in milliseconds
        prompt_tokens: Prompt token count
        completion_tokens: Completion token count
        total_tokens: Total tokens used
        estimated_cost: Estimated cost
        currency: Cost currency (CNY)
        created_at: Creation timestamp
        updated_at: Last update timestamp
        error: Error message if failed
    """
    
    def __init__(
        self,
        execution_id: str,
        tenant_id: int,
        request_id: str,
        provider_id: str,
        model: str,
        status: ExecutionStatus = ExecutionStatus.CREATED,
        latency_ms: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        estimated_cost: float = 0.0,
        currency: str = "CNY",
        error: Optional[str] = None,
    ):
        self.execution_id = execution_id
        self.tenant_id = tenant_id
        self.request_id = request_id
        self.provider_id = provider_id
        self.model = model
        self.status = status
        self.latency_ms = latency_ms
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.total_tokens = total_tokens
        self.estimated_cost = estimated_cost
        self.currency = currency
        self.error = error
        self.created_at = datetime.now()
        self.updated_at = datetime.now()


class TokenUsageRecord:
    """Token usage record for detailed tracking.
    
    Attributes:
        usage_id: Unique usage record identifier
        execution_id: Related execution
        tenant_id: Tenant identifier
        prompt_tokens: Prompt token count
        completion_tokens: Completion token count
        total_tokens: Total tokens
        estimated_cost: Estimated cost
        currency: Cost currency
        created_at: Timestamp
    """
    
    def __init__(
        self,
        usage_id: str,
        execution_id: str,
        tenant_id: int,
        prompt_tokens: int,
        completion_tokens: int,
        estimated_cost: float = 0.0,
        currency: str = "CNY",
    ):
        self.usage_id = usage_id
        self.execution_id = execution_id
        self.tenant_id = tenant_id
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.total_tokens = prompt_tokens + completion_tokens
        self.estimated_cost = estimated_cost
        self.currency = currency
        self.created_at = datetime.now()


class ExecutionPersistenceService:
    """Execution Persistence Service - manages execution and token storage.
    
    Features:
    - Execution record lifecycle management
    - Token usage tracking
    - Audit event logging
    - Tenant-isolated queries
    - Append-only audit
    
    Security:
    - No full prompt/response storage
    - Secrets automatically masked
    - Tenant isolation enforced
    - Read-only query support
    - Append-only audit events
    """
    
    def __init__(self, db_session: Session):
        """Initialize persistence service with database session.
        
        Args:
            db_session: SQLAlchemy database session
        """
        self._session = db_session
    
    # --- Audit Event Methods (for Audit API) ---
    
    def persist_audit_event(self, event_data: Dict[str, Any]) -> str:
        """Persist an audit event to database.
        
        Args:
            event_data: Audit event data
            
        Returns:
            Event ID
        """
        from models import AIExecutionEvent

        details = event_data.get("details", event_data.get("metadata", {}))
        event = {
            "event_id": event_data.get("event_id", f"audit-{uuid.uuid4().hex[:16]}"),
            "execution_id": str(event_data["execution_id"]),
            "event_type": str(event_data["event_type"]),
            "tenant_id": int(event_data["tenant_id"]),
            "timestamp": event_data.get("timestamp") or _now(),
            "actor": event_data.get("actor") or "system",
            "details": self._sanitize_metadata(details),
        }
        self._session.add(AIExecutionEvent(
            event_id=event["event_id"],
            execution_id=event["execution_id"],
            event_type=event["event_type"],
            tenant_id=event["tenant_id"],
            timestamp=event["timestamp"],
            actor=event["actor"],
            details_json=json.dumps(
                event["details"], ensure_ascii=False, sort_keys=True,
            ),
            integrity_hash=_event_hash(event),
        ))
        self._session.flush()
        return event["event_id"]
    
    def get_execution_audit(self, execution_id: str) -> List[Dict[str, Any]]:
        """Get all audit events for an execution.
        
        Args:
            execution_id: Execution identifier
            
        Returns:
            List of audit events as dictionaries
        """
        from models import AIExecutionEvent

        rows = self._session.query(AIExecutionEvent).filter(
            AIExecutionEvent.execution_id == execution_id,
        ).order_by(AIExecutionEvent.id).all()
        return [self._event_dict(row) for row in rows]
    
    def get_tenant_audit_events(self, tenant_id: int) -> List[Dict[str, Any]]:
        """Get all audit events for a tenant.
        
        Args:
            tenant_id: Tenant identifier
            
        Returns:
            List of audit events as dictionaries
        """
        from models import AIExecutionEvent

        rows = self._session.query(AIExecutionEvent).filter(
            AIExecutionEvent.tenant_id == tenant_id,
        ).order_by(AIExecutionEvent.id).all()
        return [self._event_dict(row) for row in rows]
    
    def create_execution(
        self,
        tenant_id: int,
        request_id: str,
        provider_id: str,
        model: str,
    ) -> ExecutionRecord:
        """Create a new execution record.
        
        Args:
            tenant_id: Tenant identifier (required)
            request_id: Request identifier
            provider_id: Provider identifier
            model: Model identifier
            
        Returns:
            Created ExecutionRecord
            
        Raises:
            TenantIsolationError: If tenant_id is invalid
        """
        if tenant_id is None or tenant_id <= 0:
            raise TenantIsolationError("Invalid tenant_id for execution")
            
        execution_id = f"exec-{uuid.uuid4().hex}"
        
        record = ExecutionRecord(
            execution_id=execution_id,
            tenant_id=tenant_id,
            request_id=request_id,
            provider_id=provider_id,
            model=model,
            status=ExecutionStatus.CREATED,
        )
        
        # Persist to database
        self._persist_record(record)
        
        # Log audit event
        self._log_audit_event(
            execution_id=execution_id,
            event_type=ExecutionAuditEvent.EXECUTION_CREATED,
            tenant_id=tenant_id,
            metadata={
                "provider_id": provider_id,
                "model": model,
                "request_id": request_id,
            }
        )
        
        logger.debug(f"Created execution record: {execution_id} for tenant {tenant_id}")
        return record
    
    def update_execution_status(
        self,
        execution_id: str,
        status: ExecutionStatus,
        **kwargs,
    ) -> ExecutionRecord:
        """Update execution status and metadata.
        
        Args:
            execution_id: Execution identifier
            status: New execution status
            **kwargs: Additional metadata (latency_ms, token counts, etc.)
            
        Returns:
            Updated ExecutionRecord
            
        Raises:
            ExecutionNotFoundError: If execution not found
        """
        # Get existing record
        record = self._get_record(execution_id)
        if not record:
            raise ExecutionNotFoundError(f"Execution not found: {execution_id}")
        
        # Update status and fields
        record.status = status
        record.updated_at = datetime.now()
        
        # Update optional fields
        if "latency_ms" in kwargs:
            record.latency_ms = kwargs["latency_ms"]
        
        if "prompt_tokens" in kwargs:
            record.prompt_tokens = kwargs["prompt_tokens"]
        
        if "completion_tokens" in kwargs:
            record.completion_tokens = kwargs["completion_tokens"]
        
        if "total_tokens" in kwargs:
            record.total_tokens = kwargs["total_tokens"]
        else:
            # Auto-calculate if not provided
            if "prompt_tokens" in kwargs and "completion_tokens" in kwargs:
                record.total_tokens = kwargs["prompt_tokens"] + kwargs["completion_tokens"]
        
        if "estimated_cost" in kwargs:
            record.estimated_cost = kwargs["estimated_cost"]
        
        if "error" in kwargs:
            record.error = kwargs["error"]
        
        # Persist updates
        self._update_record(record)
        
        # Log corresponding audit event
        event_type = {
            ExecutionStatus.RUNNING: ExecutionAuditEvent.EXECUTION_STARTED,
            ExecutionStatus.COMPLETED: ExecutionAuditEvent.EXECUTION_COMPLETED,
            ExecutionStatus.FAILED: ExecutionAuditEvent.EXECUTION_FAILED,
            ExecutionStatus.WAITING_HUMAN: ExecutionAuditEvent.HUMAN_REVIEW_REQUIRED,
        }.get(status, ExecutionAuditEvent.EXECUTION_UPDATED)
        
        self._log_audit_event(
            execution_id=execution_id,
            event_type=event_type,
            tenant_id=record.tenant_id,
            metadata={"status": status, **kwargs}
        )
        
        logger.debug(f"Updated execution {execution_id} to status {status}")
        return record
    
    def record_token_usage(
        self,
        execution_id: str,
        tenant_id: int,
        prompt_tokens: int,
        completion_tokens: int,
        estimated_cost: float = 0.0,
    ) -> TokenUsageRecord:
        """Record token usage details for execution.
        
        Args:
            execution_id: Execution identifier
            tenant_id: Tenant identifier
            prompt_tokens: Prompt token count
            completion_tokens: Completion token count
            estimated_cost: Estimated cost
            
        Returns:
            Created TokenUsageRecord
        """
        usage_id = f"usage-{uuid.uuid4().hex}"
        
        usage_record = TokenUsageRecord(
            usage_id=usage_id,
            execution_id=execution_id,
            tenant_id=tenant_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            estimated_cost=estimated_cost,
        )
        
        self._persist_usage(usage_record)
        
        logger.debug(f"Recorded token usage for execution {execution_id}: {prompt_tokens} prompt, {completion_tokens} completion tokens")
        return usage_record
    
    def log_provider_failure(
        self,
        execution_id: str,
        tenant_id: int,
        provider_id: str,
        error_message: str,
    ) -> None:
        """Log provider failure event.
        
        Args:
            execution_id: Execution identifier
            tenant_id: Tenant identifier
            provider_id: Provider that failed
            error_message: Error details (masked internally)
        """
        # Mask sensitive info in error message
        masked_error = self._mask_error(error_message)
        
        self._log_audit_event(
            execution_id=execution_id,
            event_type=ExecutionAuditEvent.PROVIDER_FAILED,
            tenant_id=tenant_id,
            metadata={
                "provider_id": provider_id,
                "error": masked_error,
            }
        )
        
        logger.warning(f"Provider failure logged for execution {execution_id}: {provider_id}")
    
    def log_fallback_used(
        self,
        execution_id: str,
        tenant_id: int,
        from_provider: str,
        to_provider: str,
    ) -> None:
        """Log fallback usage event.
        
        Args:
            execution_id: Execution identifier
            tenant_id: Tenant identifier
            from_provider: Original provider
            to_provider: Fallback provider
        """
        self._log_audit_event(
            execution_id=execution_id,
            event_type=ExecutionAuditEvent.FALLBACK_USED,
            tenant_id=tenant_id,
            metadata={
                "from_provider": from_provider,
                "to_provider": to_provider,
            }
        )
        
        logger.info(f"Fallback used for execution {execution_id}: {from_provider} → {to_provider}")
    
    def log_human_review(
        self,
        execution_id: str,
        tenant_id: int,
        action: str,
        reviewer: str,
        comments: Optional[str] = None,
    ) -> None:
        """Log human review event.
        
        Args:
            execution_id: Execution identifier
            tenant_id: Tenant identifier
            action: approve/reject
            reviewer: Reviewer identifier
            comments: Review comments (masked if sensitive)
        """
        event_type = {
            "approve": ExecutionAuditEvent.HUMAN_APPROVED,
            "reject": ExecutionAuditEvent.HUMAN_REJECTED,
        }.get(action.lower(), ExecutionAuditEvent.HUMAN_REVIEW_REQUIRED)
        
        self._log_audit_event(
            execution_id=execution_id,
            event_type=event_type,
            tenant_id=tenant_id,
            metadata={
                "action": action,
                "reviewer": reviewer,
                "comments": comments[:200] if comments else None,  # Truncate long comments
            }
        )
        
        logger.info(f"Human review {action} for execution {execution_id} by {reviewer}")
    
    # Internal helpers. All writes flush into the caller's Session; transaction
    # ownership is explicit at the public service boundary.
    def _model(self, execution_id: str):
        from models import AIExecution

        return self._session.query(AIExecution).filter(
            AIExecution.request_id == execution_id,
        ).first()

    def ensure_execution(
        self,
        tenant_id: int,
        request_id: str,
        provider_id: str,
        model: str,
        task_type: str,
    ) -> ExecutionRecord:
        """Create the caller-owned execution id, or verify an unfinished retry."""
        from models import AIExecution

        row = self._model(request_id)
        if row is not None:
            self._session.expire(row)
            if row.tenant_id != tenant_id:
                raise TenantIsolationError("Execution tenant mismatch")
            if row.status != ExecutionStatus.FAILED.value:
                raise ExecutionPersistenceError(
                    f"Execution already active or complete: {request_id}"
                )
            row.status = ExecutionStatus.CREATED.value
            row.provider_id = provider_id
            row.model_id = model
            row.task_type = task_type
            row.error_code = None
            row.error_message = None
            row.completed_at = None
            row.output_digest = None
            row.finish_reason = None
            # 04C：重试重置不得写 None（三列为 NOT NULL）；归零与 server_default 一致。
            row.total_input_tokens = 0
            row.total_output_tokens = 0
            row.total_tokens = 0
            self._session.flush()
        else:
            now = _now()
            self._session.add(AIExecution(
                tenant_id=tenant_id, request_id=request_id, trace_id=request_id,
                provider_id=provider_id, model_id=model, task_type=task_type,
                status=ExecutionStatus.CREATED.value, started_at=now, created_at=now,
            ))
        try:
            self._session.flush()
            self._log_audit_event(
                request_id, ExecutionAuditEvent.EXECUTION_CREATED, tenant_id,
                {"provider_id": provider_id, "model": model, "request_id": request_id},
            )
        except IntegrityError as exc:
            # A concurrent request can win the caller-owned request_id between
            # the existence check and INSERT. Preserve its committed execution.
            self._session.rollback()
            raise ExecutionPersistenceError(
                f"Execution already exists: {request_id}"
            ) from exc
        return self._get_record(request_id)

    def complete_execution(
        self,
        execution_id: str,
        status: ExecutionStatus,
        *,
        output_digest: Optional[str] = None,
        error_code: Optional[str] = None,
        error: Optional[str] = None,
        execution_metadata: Optional[Dict[str, Any]] = None,
        failure_stage: Optional[str] = None,
    ) -> ExecutionRecord:
        """Finish an execution without storing prompt or response content."""
        row = self._model(execution_id)
        if row is None:
            raise ExecutionNotFoundError(f"Execution not found: {execution_id}")
        row.status = status.value
        row.output_digest = output_digest
        row.error_code = error_code
        row.error_message = error
        row.completed_at = _now() if status == ExecutionStatus.FAILED else None
        if execution_metadata is not None:
            provider_id = execution_metadata.get("provider_id")
            model = execution_metadata.get("model")
            if provider_id:
                row.provider_id = str(provider_id)
            if model:
                row.model_id = str(model)
            row.finish_reason = execution_metadata.get("finish_reason")
            for _field, _col in (
                ("input_tokens", "total_input_tokens"),
                ("output_tokens", "total_output_tokens"),
                ("total_tokens", "total_tokens"),
            ):
                _value = execution_metadata.get(_field)
                if _value is not None:
                    setattr(row, _col, _value)
        if status == ExecutionStatus.FAILED:
            self._log_audit_event(
                execution_id, ExecutionAuditEvent.EXECUTION_FAILED, row.tenant_id,
                {"error_code": error_code or "AI_EXECUTION_FAILED",
                 "failure_stage": failure_stage
                 if failure_stage in _FAILURE_STAGES else "UNKNOWN"},
            )
        self._session.flush()
        return self._record(row)

    def _record(self, row: Any) -> ExecutionRecord:
        record = ExecutionRecord(
            execution_id=row.request_id, tenant_id=row.tenant_id,
            request_id=row.request_id, provider_id=row.provider_id,
            model=row.model_id, status=row.status,
            latency_ms=row.duration_ms or 0,
            prompt_tokens=row.total_input_tokens or 0,
            completion_tokens=row.total_output_tokens or 0,
            total_tokens=row.total_tokens or 0,
            estimated_cost=row.estimated_cost or 0.0,
            error=row.error_message,
        )
        return record

    def _persist_record(self, record: ExecutionRecord) -> None:
        from models import AIExecution

        self._session.add(AIExecution(
            tenant_id=record.tenant_id, request_id=record.request_id,
            trace_id=record.request_id, provider_id=record.provider_id,
            model_id=record.model, task_type="human_review",
            status=record.status, started_at=_now(), created_at=_now(),
        ))
        self._session.flush()

    def _update_record(self, record: ExecutionRecord) -> None:
        row = self._model(record.execution_id)
        if row is None:
            raise ExecutionNotFoundError(f"Execution not found: {record.execution_id}")
        row.status = (
            record.status.value
            if isinstance(record.status, ExecutionStatus)
            else str(record.status)
        )
        row.duration_ms = record.latency_ms
        row.total_input_tokens = record.prompt_tokens
        row.total_output_tokens = record.completion_tokens
        row.total_tokens = record.total_tokens
        row.estimated_cost = record.estimated_cost
        row.error_message = record.error
        if record.status in (ExecutionStatus.COMPLETED, ExecutionStatus.FAILED,
                             "COMPLETED", "FAILED"):
            row.completed_at = _now()
        self._session.flush()

    def _get_record(self, execution_id: str) -> Optional[ExecutionRecord]:
        row = self._model(execution_id)
        return self._record(row) if row is not None else None

    def _persist_usage(self, record: TokenUsageRecord) -> None:
        from models import AIExecutionTokenUsage

        execution = self._model(record.execution_id)
        if execution is None:
            raise ExecutionNotFoundError(f"Execution not found: {record.execution_id}")
        if execution.tenant_id != record.tenant_id:
            raise TenantIsolationError("Execution tenant mismatch")
        self._session.add(AIExecutionTokenUsage(
            tenant_id=record.tenant_id, execution_id=execution.id,
            request_id=execution.request_id, provider_id=execution.provider_id,
            model_id=execution.model_id, input_tokens=record.prompt_tokens,
            output_tokens=record.completion_tokens, total_tokens=record.total_tokens,
            total_cost=record.estimated_cost, input_cost_per_1k=0.0,
            output_cost_per_1k=0.0, created_at=_now(),
        ))
        self._session.flush()

    def _sanitize_metadata(self, value: Any) -> Any:
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, dict):
            return {
                str(key): self._sanitize_metadata(item)
                for key, item in value.items()
                if not any(secret in str(key).lower()
                           for secret in ("api_key", "secret", "password", "credential"))
            }
        if isinstance(value, (list, tuple)):
            return [self._sanitize_metadata(item) for item in value]
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    def _event_dict(self, row: Any) -> Dict[str, Any]:
        event = {
            "event_id": row.event_id, "execution_id": row.execution_id,
            "event_type": row.event_type, "tenant_id": row.tenant_id,
            "timestamp": row.timestamp, "actor": row.actor,
            "details": json.loads(row.details_json),
            "integrity_hash": row.integrity_hash,
        }
        return event

    def _log_audit_event(
        self,
        execution_id: str,
        event_type: ExecutionAuditEvent,
        tenant_id: int,
        metadata: Dict[str, Any],
    ) -> None:
        event_type_value = event_type.value if isinstance(event_type, Enum) else str(event_type)
        self.persist_audit_event({
            "execution_id": execution_id, "event_type": event_type_value,
            "tenant_id": tenant_id, "metadata": metadata,
        })
    
    def _mask_error(self, error: str) -> str:
        """Mask sensitive information in error messages.
        
        Args:
            error: Original error message
            
        Returns:
            Error with sensitive data masked
        """
        if not error:
            return ""
            
        # Mask API keys, tokens, and credentials
        import re
        
        patterns = [
            r"(sk-[a-zA-Z0-9]+)",  # OpenAI style keys
            r"(tok-[a-zA-Z0-9]+)",  # Token format
            r"(api[_-]key\s*[:=]\s*['\"]?[a-zA-Z0-9]+['\"]?)",  # API key assignments
            r"Bearer\s+[a-zA-Z0-9._-]+",  # Bearer tokens
        ]
        
        masked = error
        for pattern in patterns:
            try:
                masked = re.sub(pattern, "***MASKED_CREDENTIAL***", masked, flags=re.IGNORECASE)
            except re.error:
                pass  # Skip invalid patterns
        
        return masked
