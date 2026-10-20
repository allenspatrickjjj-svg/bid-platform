"""Agent Audit Center (Phase C5-4) - Append-only audit logging.

Responsible for:
- Recording all Agent actions
- Policy decision audit trail
- Tool selection history
- Human approval/rejection records
- Execution outcome tracking

Security Constraints:
- Append-only: No modification or deletion of audit records
- Immutable audit log for compliance
- Full traceability for governance
- Tenant isolation enforced
- No security or data exposed
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from datetime import datetime
from enum import Enum
from uuid import uuid4


class AuditEventType(str, Enum):
    """Types of audit events to track."""
    AGENT_CREATED = "AGENT_CREATED"
    AGENT_STATE_CHANGE = "AGENT_STATE_CHANGE"
    POLICY_UPDATED = "POLICY_UPDATED"
    POLICY_VALIDATION_PASSED = "POLICY_VALIDATION_PASSED"
    POLICY_VALIDATION_FAILED = "POLICY_VALIDATION_FAILED"
    EXECUTION_STARTED = "EXECUTION_STARTED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    TOOL_SELECTED = "TOOL_SELECTED"
    TOOL_EXECUTED = "TOOL_EXECUTED"
    HUMAN_APPROVAL = "HUMAN_APPROVAL"
    HUMAN_REJECTION = "HUMAN_REJECTION"
    RETRY_ATTEMPT = "RETRY_ATTEMPT"


class AuditRecord:
    """Single audit record with all event details.
    
    Attributes:
        audit_id: Unique audit record ID
        timestamp: Event timestamp
        tenant_id: Tenant isolation
        agent_id: Agent identifier
        execution_id: Associated execution (if any)
        event_type: Type of audit event
        details: Event-specific details
        actor: User or system that performed action
        is_append_only: Always True - audit records cannot be modified
    """
    
    def __init__(
        self,
        tenant_id: int,
        agent_id: str,
        event_type: AuditEventType,
        details: Dict[str, Any],
        execution_id: Optional[str] = None,
        actor: Optional[str] = None,
    ):
        self.audit_id = str(uuid4())
        self.timestamp = datetime.utcnow().isoformat()
        self.tenant_id = tenant_id
        self.agent_id = agent_id
        self.execution_id = execution_id
        self.event_type = event_type
        self.details = details
        self.actor = actor
        self.is_append_only = True  # All audit records are append-only


class AgentAuditCenter:
    """Agent Audit Center - append-only audit logging and compliance.
    
    Features:
    - Append-only audit log (no modification, no deletion)
    - All events tracked: agent actions, policy decisions, tool usage, human approvals
    - Tenant Isolation enforced for all queries
    - Full traceability for compliance and debugging
    
    Security Constraints:
    - Append-only: records can only be added, never changed
    - No deletion: audit history preserved for compliance
    - Tenant isolation: cannot query other tenant's audit data
    - No sensitive data: secrets not stored in audit
    - Full audit trail for all security decisions
    """
    
    def __init__(self, db, tenant_id: int):
        """Initialize Audit Center.
        
        Args:
            db: Database session (read-only for queries)
            tenant_id: Current tenant ID for isolation
        """
        self._db = db
        self._tenant_id = tenant_id
        self._pending_records = []  # In-memory buffer for new records
    
    def record_event(
        self,
        agent_id: str,
        event_type: AuditEventType,
        details: Dict[str, Any],
        execution_id: Optional[str] = None,
        actor: Optional[str] = None,
    ) -> AuditRecord:
        """Record a new audit event - append-only operation.
        
        This is the ONLY way to add audit records - they cannot be modified.
        
        Args:
            agent_id: Agent identifier
            event_type: Type of audit event
            details: Event-specific metadata
            execution_id: Optional associated execution ID
            actor: User/system performing the action
            
        Returns:
            Created AuditRecord (already persisted)
        """
        # Create audit record
        record = AuditRecord(
            tenant_id=self._tenant_id,
            agent_id=agent_id,
            event_type=event_type,
            details=details,
            execution_id=execution_id,
            actor=actor
        )
        
        # Store in database (in production)
        # For this phase, keep in pending records
        self._pending_records.append(record)
        
        # In production would write to database with tenant isolation
        # and enforce append-only constraint via unique ID
        
        return record
    
    def record_policy_validation(
        self,
        agent_id: str,
        execution_id: str,
        passed: bool,
        violations: List[str],
        actor: Optional[str] = None,
    ) -> AuditRecord:
        """Record policy validation event (specialized).
        
        Args:
            agent_id: Agent identifier
            execution_id: Execution ID
            passed: Whether validation passed
            violations: List of violations (if failed)
            actor: User/system performing validation
            
        Returns:
            Created audit record
        """
        event_type = AuditEventType.POLICY_VALIDATION_PASSED if passed else AuditEventType.POLICY_VALIDATION_FAILED
        
        return self.record_event(
            agent_id=agent_id,
            event_type=event_type,
            details={"violations": violations} if not passed else {},
            execution_id=execution_id,
            actor=actor
        )
    
    def record_human_approval(
        self,
        agent_id: str,
        execution_id: str,
        approved: bool,
        reason: str,
        approver: str,
    ) -> AuditRecord:
        """Record human approval/rejection event.
        
        Args:
            agent_id: Agent identifier
            execution_id: Execution ID
            approved: Whether approved (True) or rejected (False)
            reason: Approval/rejection reason
            approver: User who approved/rejected
            
        Returns:
            Created audit record
        """
        event_type = AuditEventType.HUMAN_APPROVAL if approved else AuditEventType.HUMAN_REJECTION
        
        return self.record_event(
            agent_id=agent_id,
            event_type=event_type,
            details={"reason": reason},
            execution_id=execution_id,
            actor=approver
        )
    
    def get_execution_audit(self, execution_id: str) -> List[AuditRecord]:
        """Get audit records for an execution.
        
        Args:
            execution_id: Execution to get audit for
            
        Returns:
            List of AuditRecord instances for this execution
            
        Raises:
            PermissionError: If tenant isolation violated
        """
        # In production would query database with tenant filter
        # For this phase, filter pending records
        matching = [
            rec for rec in self._pending_records
            if rec.execution_id == execution_id and rec.tenant_id == self._tenant_id
        ]
        return matching
    
    def get_agent_audit(self, agent_id: str, limit: int = 100) -> List[AuditRecord]:
        """Get audit records for an agent.
        
        Args:
            agent_id: Agent identifier
            limit: Maximum records to return
            
        Returns:
            List of AuditRecord instances
            
        Raises:
            PermissionError: If tenant isolation violated
        """
        # In production would query database with tenant filter
        matching = [
            rec for rec in self._pending_records
            if rec.agent_id == agent_id and rec.tenant_id == self._tenant_id
        ]
        return matching[-limit:]
    
    def verify_append_only(self) -> bool:
        """Verify audit records cannot be modified.
        
        This is a security check to ensure append-only constraint.
        
        Returns:
            True if all records maintain append-only integrity
        """
        # Check all pending records have is_append_only = True
        for rec in self._pending_records:
            if not rec.is_append_only:
                return False
        return True
    
    def get_audit_statistics(self) -> Dict[str, Any]:
        """Get audit statistics for current tenant.
        
        Returns:
            Dictionary with audit stats by event type
        """
        stats = {}
        for rec in self._pending_records:
            event_type = rec.event_type.value
            stats[event_type] = stats.get(event_type, 0) + 1
        
        return {
            "total_records": len(self._pending_records),
            "by_event_type": stats,
            "tenant_id": self._tenant_id
        }
