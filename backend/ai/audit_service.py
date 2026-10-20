"""Audit Runtime — Execution audit logging and integrity verification.

Responsible for:
1. Append-only audit event logging
2. Execution lifecycle tracking
3. Security audit trail
4. Compliance reporting

Security:
- Strict append-only constraint - no updates/deletes
- All events immutable
- Full execution traceability
- No sensitive data in audit logs
- Tenant-isolated audit records
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from datetime import datetime
from enum import Enum
import logging
import json

from .errors import AuditIntegrityError
from .execution_persistence import ExecutionAuditEvent, ExecutionPersistenceService

logger = logging.getLogger("ai.audit")


class AuditEventType(str, Enum):
    """Audit event types for complete lifecycle tracking."""
    # Execution lifecycle
    EXECUTION_CREATED = "EXECUTION_CREATED"
    EXECUTION_STARTED = "EXECUTION_STARTED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    
    # Provider operations
    PROVIDER_SELECTED = "PROVIDER_SELECTED"
    PROVIDER_FAILED = "PROVIDER_FAILED"
    FALLBACK_USED = "FALLBACK_USED"
    
    # Human review
    HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"
    HUMAN_APPROVED = "HUMAN_APPROVED"
    HUMAN_REJECTED = "HUMAN_REJECTED"
    
    # Security events
    TENANT_ISOLATION_VIOLATION = "TENANT_ISOLATION_VIOLATION"
    SECRET_MASKING_APPLIED = "SECRET_MASKING_APPLIED"
    ANONYMOUS_EXECUTION_BLOCKED = "ANONYMOUS_EXECUTION_BLOCKED"


class AuditEvent:
    """Single audit event in append-only log.
    
    Attributes:
        event_id: Unique event identifier
        execution_id: Related execution
        event_type: Type of audit event
        tenant_id: Tenant identifier (enforced)
        timestamp: Event timestamp
        actor: Actor causing the event
        details: Event metadata (sanitized)
        integrity_hash: Hash for tamper verification
    """
    
    def __init__(
        self,
        event_id: str,
        execution_id: str,
        event_type: AuditEventType,
        tenant_id: int,
        actor: str,
        details: Dict[str, Any],
    ):
        self.event_id = event_id
        self.execution_id = execution_id
        self.event_type = event_type
        self.tenant_id = tenant_id
        self.timestamp = datetime.now()
        self.actor = actor
        self.details = self._sanitize_details(details)
        self.integrity_hash = self._compute_integrity_hash()
    
    def _sanitize_details(self, details: Dict[str, Any]) -> Dict[str, Any]:
        """Sanitize sensitive data in event details.
        
        Args:
            details: Raw event details
            
        Returns:
            Sanitized details without sensitive data
        """
        if not details:
            return {}
            
        sanitized = details.copy()
        
        # Remove or mask sensitive fields
        sensitive_patterns = ["api_key", "secret", "token", "password", "credential"]
        
        for key in list(sanitized.keys()):
            key_lower = key.lower()
            if any(p in key_lower for p in sensitive_patterns):
                del sanitized[key]
            elif isinstance(sanitized[key], dict):
                sanitized[key] = self._sanitize_details(sanitized[key])
        
        return sanitized
    
    def _compute_integrity_hash(self) -> str:
        """Compute integrity hash for tamper verification.
        
        Returns:
            SHA-256 hash of event data
        """
        import hashlib
        import json
        
        # Create stable string representation for hashing
        data_string = json.dumps({
            "event_id": self.event_id,
            "execution_id": self.execution_id,
            "event_type": self.event_type,
            "tenant_id": self.tenant_id,
            "timestamp": self.timestamp.isoformat(),
            "actor": self.actor,
        }, sort_keys=True)
        
        return hashlib.sha256(data_string.encode()).hexdigest()
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for storage/transmission.
        
        Returns:
            Dictionary representation
        """
        return {
            "event_id": self.event_id,
            "execution_id": self.execution_id,
            "event_type": self.event_type,
            "tenant_id": self.tenant_id,
            "timestamp": self.timestamp.isoformat(),
            "actor": self.actor,
            "details": self.details,
            "integrity_hash": self.integrity_hash,
        }
    
    def verify_integrity(self) -> bool:
        """Verify event integrity hash.
        
        Returns:
            True if hash is valid
        """
        computed = self._compute_integrity_hash()
        return computed == self.integrity_hash


class ExecutionAuditService:
    """Execution Audit Service - integrates with persistence layer.
    
    This is the production-ready Audit Service that connects with
    ExecutionPersistenceService for database integration.
    
    Features:
    - Append-only audit logging with database persistence
    - Full execution lifecycle tracking
    - Security event tracking
    - Tamper-proof integrity verification
    - Tenant-isolated audit records
    - Integration with execution persistence
    - Execution timeline visualization data
    - Provider history tracking
    - Fallback history tracking
    - Human approval history
    
    Security:
    - No updates/deletes allowed (append-only)
    - All events immutable once persisted
    - Integrity hash for each event
    - No sensitive data in audit logs
    - Tenant isolation enforced
    """
    
    def __init__(self, persistence: ExecutionPersistenceService):
        """Initialize Execution Audit Service.
        
        Args:
            persistence: Execution persistence service for database integration
        """
        self._persistence = persistence
    
    def get_execution_events(self, execution_id: str) -> List[Dict[str, Any]]:
        """Get all audit events for an execution from database.
        
        Args:
            execution_id: Execution identifier
            
        Returns:
            List of audit events as dictionaries
        """
        return self._persistence.get_execution_audit(execution_id)
    
    def get_tenant_events(self, tenant_id: int) -> List[Dict[str, Any]]:
        """Get all audit events for a tenant.
        
        Args:
            tenant_id: Tenant identifier
            
        Returns:
            List of audit events as dictionaries
        """
        return self._persistence.get_tenant_audit_events(tenant_id)
    
    def log_event(
        self,
        execution_id: str,
        event_type: AuditEventType,
        tenant_id: int,
        actor: str,
        details: Dict[str, Any],
    ) -> AuditEvent:
        """Log a new audit event (append-only, persisted to database).
        
        Args:
            execution_id: Related execution
            event_type: Type of audit event
            tenant_id: Tenant identifier
            actor: Actor causing the event
            details: Event metadata (will be sanitized)
            
        Returns:
            Created AuditEvent
            
        Raises:
            AuditIntegrityError: If append-only constraint violated
        """
        # Create event with integrity hash
        import uuid
        event_id = f"audit-{uuid.uuid4().hex[:16]}"
        
        event = AuditEvent(
            event_id=event_id,
            execution_id=execution_id,
            event_type=event_type,
            tenant_id=tenant_id,
            actor=actor,
            details=details,
        )
        
        # Persist to database via persistence service
        self._persistence.persist_audit_event(event.to_dict())
        
        logger.debug(
            f"Audit event logged: {event_type.value} for execution {execution_id}, event_id={event_id}"
        )
        return event
    
    def verify_execution_integrity(self, execution_id: str) -> Dict[str, bool]:
        """Verify integrity of all events for an execution.
        
        Args:
            execution_id: Execution identifier
            
        Returns:
            Dictionary of event_id -> integrity status
        """
        events = self.get_execution_events(execution_id)
        results = {}
        
        for event_data in events:
            # Reconstruct event for verification
            event = AuditEvent(
                event_id=event_data["event_id"],
                execution_id=event_data["execution_id"],
                event_type=AuditEventType(event_data["event_type"]),
                tenant_id=event_data["tenant_id"],
                actor=event_data["actor"],
                details=event_data["details"],
            )
            event.timestamp = datetime.fromisoformat(event_data["timestamp"])
            event.integrity_hash = event_data["integrity_hash"]
            
            results[event.event_id] = event.verify_integrity()
        
        return results
    
    # --- Specialized Audit Center Methods (Phase 3) ---
    
    def get_execution_timeline(self, execution_id: str) -> List[Dict[str, Any]]:
        """Get execution timeline for visualization.
        
        Args:
            execution_id: Execution identifier
            
        Returns:
            Timeline events ordered by timestamp
        """
        events = self.get_execution_events(execution_id)
        # Sort by timestamp for timeline (newest first)
        events.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return events
    
    def get_provider_history(self, tenant_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        """Get provider usage history for tenant.
        
        Args:
            tenant_id: Tenant identifier
            limit: Maximum number of events to return
            
        Returns:
            Provider selection and usage events
        """
        events = self.get_tenant_events(tenant_id)
        # Filter provider-related events
        provider_events = [
            e for e in events 
            if e.get("event_type") in [
                AuditEventType.PROVIDER_SELECTED.value,
                AuditEventType.PROVIDER_FAILED.value,
                AuditEventType.FALLBACK_USED.value,
            ]
        ]
        # Sort by timestamp, limit results
        provider_events.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return provider_events[:limit]
    
    def get_fallback_history(self, tenant_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        """Get fallback history for tenant.
        
        Args:
            tenant_id: Tenant identifier
            limit: Maximum number of events to return
            
        Returns:
            Fallback usage events
        """
        events = self.get_tenant_events(tenant_id)
        # Filter fallback events
        fallback_events = [
            e for e in events 
            if e.get("event_type") == AuditEventType.FALLBACK_USED.value
        ]
        # Sort by timestamp, limit results
        fallback_events.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return fallback_events[:limit]
    
    def get_human_approval_history(self, tenant_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        """Get human approval/rejection history for tenant.
        
        Args:
            tenant_id: Tenant identifier
            limit: Maximum number of events to return
            
        Returns:
            Human review events (approve/reject)
        """
        events = self.get_tenant_events(tenant_id)
        # Filter human review events
        human_events = [
            e for e in events 
            if e.get("event_type") in [
                AuditEventType.HUMAN_APPROVED.value,
                AuditEventType.HUMAN_REJECTED.value,
                AuditEventType.HUMAN_REVIEW_REQUIRED.value,
            ]
        ]
        # Sort by timestamp, limit results
        human_events.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return human_events[:limit]
    
    def get_security_events(self, tenant_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        """Get security-related events for tenant.
        
        Args:
            tenant_id: Tenant identifier
            limit: Maximum number of events to return
            
        Returns:
            Security audit events
        """
        events = self.get_tenant_events(tenant_id)
        # Filter security events
        security_events = [
            e for e in events 
            if e.get("event_type") in [
                AuditEventType.TENANT_ISOLATION_VIOLATION.value,
                AuditEventType.SECRET_MASKING_APPLIED.value,
                AuditEventType.ANONYMOUS_EXECUTION_BLOCKED.value,
            ]
        ]
        # Sort by timestamp, limit results
        security_events.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return security_events[:limit]
    
    def log_event(
        self,
        execution_id: str,
        event_type: AuditEventType,
        tenant_id: int,
        actor: str,
        details: Dict[str, Any],
    ) -> AuditEvent:
        """Log a new audit event (append-only).
        
        Args:
            execution_id: Related execution
            event_type: Type of event
            tenant_id: Tenant identifier
            actor: Actor causing the event
            details: Event metadata (will be sanitized)
            
        Returns:
            Created AuditEvent
            
        Raises:
            AuditIntegrityError: If append-only constraint violated
        """
        if not self._allow_updates:
            # Verify append-only constraint - this is a new event
            event_id = f"audit-{datetime.now().strftime('%Y%m%d%H%M%S')}-{execution_id[:8]}"
            
            event = AuditEvent(
                event_id=event_id,
                execution_id=execution_id,
                event_type=event_type,
                tenant_id=tenant_id,
                actor=actor,
                details=details,
            )
            
            # Store event
            self._events[event_id] = event
            
            # Link to execution
            if execution_id not in self._execution_events:
                self._execution_events[execution_id] = []
            self._execution_events[execution_id].append(event_id)
            
            logger.info(
                f"Audit event logged: {event_type.value} for execution {execution_id}, event_id={event_id}"
            )
            return event
        else:
            raise AuditIntegrityError("Update not allowed - audit is append-only")
    
    def get_execution_audit(self, execution_id: str) -> List[AuditEvent]:
        """Get all audit events for an execution.
        
        Args:
            execution_id: Execution identifier
            
        Returns:
            List of AuditEvent for this execution
        """
        event_ids = self._execution_events.get(execution_id, [])
        return [self._events[eid] for eid in event_ids if eid in self._events]
    
    def get_events_by_type(self, event_type: AuditEventType) -> List[AuditEvent]:
        """Get all events of specific type.
        
        Args:
            event_type: Type to filter
            
        Returns:
            List of matching AuditEvents
        """
        return [
            event for event in self._events.values()
            if event.event_type == event_type
        ]
    
    def verify_event_integrity(self, event_id: str) -> bool:
        """Verify integrity of a specific event.
        
        Args:
            event_id: Event identifier
            
        Returns:
            True if event is intact (not tampered)
        """
        event = self._events.get(event_id)
        if not event:
            return False
        
        return event.verify_integrity()
    
    def verify_execution_integrity(self, execution_id: str) -> Dict[str, bool]:
        """Verify integrity of all events for an execution.
        
        Args:
            execution_id: Execution identifier
            
        Returns:
            Dictionary of event_id -> integrity status
        """
        events = self.get_execution_audit(execution_id)
        return {
            event.event_id: event.verify_integrity()
            for event in events
        }
    
    def get_security_audit(self, tenant_id: int) -> List[AuditEvent]:
        """Get security-related audit events for tenant.
        
        Args:
            tenant_id: Tenant identifier
            
        Returns:
            List of security audit events
        """
        security_types = [
            AuditEventType.TENANT_ISOLATION_VIOLATION,
            AuditEventType.SECRET_MASKING_APPLIED,
            AuditEventType.ANONYMOUS_EXECUTION_BLOCKED,
        ]
        
        return [
            event for event in self._events.values()
            if event.tenant_id == tenant_id and
            event.event_type in security_types
        ]
    
    # --- Append-only constraint enforcement ---
    
    def _assert_append_only(self) -> None:
        """Assert that audit maintains append-only constraint.
        
        Raises:
            AuditIntegrityError: If constraint violated
        """
        if not self._allow_updates:
            raise AuditIntegrityError(
                "Audit log is append-only - no updates allowed"
            )
    
    # --- For testing only - never used in production ---
    def _test_allow_updates(self) -> None:
        """Test-only method to allow updates for validation."""
        self._allow_updates = True
    
    def _test_disallow_updates(self) -> None:
        """Test-only method to restore append-only constraint."""
        self._allow_updates = False
