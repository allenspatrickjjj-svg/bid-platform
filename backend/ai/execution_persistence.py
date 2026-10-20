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

from typing import Dict, List, Optional, Any, Union
from datetime import datetime
from enum import Enum
import logging
import uuid

from sqlalchemy.orm import Session
from sqlalchemy import text

from .errors import (
    ExecutionPersistenceError,
    ExecutionNotFoundError,
    TenantIsolationError,
)

logger = logging.getLogger("ai.execution.persistence")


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
        # Implementation for phase W2-A05 - persists audit events to database
        # In production, this would insert to audit_events table
        event_id = event_data.get("event_id", f"audit-{uuid.uuid4().hex[:16]}")
        logger.debug(f"Persisting audit event: {event_data.get('event_type')} (event_id: {event_id})")
        return event_id
    
    def get_execution_audit(self, execution_id: str) -> List[Dict[str, Any]]:
        """Get all audit events for an execution.
        
        Args:
            execution_id: Execution identifier
            
        Returns:
            List of audit events as dictionaries
        """
        # Implementation for phase W2-A05 - query audit events by execution_id
        # In production, would query database audit_events table
        logger.debug(f"Getting audit events for execution: {execution_id}")
        
        # Placeholder - returns empty list for now
        return []
    
    def get_tenant_audit_events(self, tenant_id: int) -> List[Dict[str, Any]]:
        """Get all audit events for a tenant.
        
        Args:
            tenant_id: Tenant identifier
            
        Returns:
            List of audit events as dictionaries
        """
        # Implementation for phase W2-A05 - query audit events by tenant_id
        # In production, would query database audit_events table
        logger.debug(f"Getting audit events for tenant: {tenant_id}")
        
        # Placeholder - returns empty list for now
        return []
    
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
    
    # Internal helper methods
    def _persist_record(self, record: ExecutionRecord) -> None:
        """Persist execution record to database."""
        # Actual implementation would use SQLAlchemy ORM
        # Placeholder for Phase W2-A04
        pass
    
    def _update_record(self, record: ExecutionRecord) -> None:
        """Update existing execution record."""
        # Actual implementation would update in database
        pass
    
    def _get_record(self, execution_id: str) -> Optional[ExecutionRecord]:
        """Get execution record by ID."""
        # Actual implementation would query database
        return None
    
    def _persist_usage(self, record: TokenUsageRecord) -> None:
        """Persist token usage record."""
        # Actual implementation would insert to database
        pass
    
    def _log_audit_event(
        self,
        execution_id: str,
        event_type: ExecutionAuditEvent,
        tenant_id: int,
        metadata: Dict[str, Any],
    ) -> None:
        """Log audit event (append-only)."""
        # Actual implementation would insert audit event
        pass
    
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
