"""Human Gate Runtime — AI output review and human approval workflow.

Responsible for:
1. Marking AI outputs for human review
2. Managing approval/rejection workflow
3. Preventing automatic business data application
4. Audit logging of all review actions

Security:
- No automatic business data application
- All AI outputs require explicit human review
- Review state tracked for audit
- No Agent modification of business data
"""

from __future__ import annotations

from typing import Any

from typing import Dict, Optional, Any, Union
from enum import Enum
import time
import logging
from datetime import datetime

from .errors import (
    HumanGateError,
    ApprovalRequiredError,
    RejectedError,
)
from .execution_persistence import (
    ExecutionAuditEvent,
    ExecutionPersistenceService,
)

logger = logging.getLogger("ai.human_gate")


class ReviewAction(str, Enum):
    """Human review action types."""
    APPROVE = "approve"
    REJECT = "reject"
    PENDING = "pending"


class AIOutputState(str, Enum):
    """AI output state classification."""
    AI_GENERATED = "AI_GENERATED"
    WAITING_HUMAN = "WAITING_HUMAN"  # Pending human gate review (W2-B03: aligns with codebase-wide human-gate vocabulary)
    HUMAN_REVIEW = "HUMAN_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    APPLIED = "APPLIED"  # Only after human approval and application


class AIExecutionReview:
    """Execution review record for human gate.

    Attributes:
        execution_id: Related execution
        request_id: Request identifier
        tenant_id: Tenant identifier
        output_type: Type of AI output (e.g., solution, decision)
        state: Current review state
        content_hash: Hash of content (for integrity)
        ai_generated_at: When AI output was generated
        reviewed_at: When review was completed
        reviewer: Reviewer identifier
        action: Review action
        comments: Review comments
        applied: Whether applied to business data
        applied_at: When applied
    """

    def __init__(
        self,
        execution_id: str,
        request_id: str,
        tenant_id: int,
        output_type: str,
        content_hash: str,
    ):
        self.execution_id = execution_id
        self.request_id = request_id
        self.tenant_id = tenant_id
        self.output_type = output_type
        self.state = AIOutputState.AI_GENERATED
        self.content_hash = content_hash
        self.ai_generated_at = datetime.now()
        self.reviewed_at: Optional[datetime] = None
        self.reviewer: Optional[str] = None
        self.action: ReviewAction = ReviewAction.PENDING
        self.comments: Optional[str] = None
        self.applied = False
        self.applied_at: Optional[datetime] = None


class HumanGateService:
    """Human Gate Service — manages AI output review workflow.

    Features:
    - Auto-marking of AI outputs for review
    - Approval/rejection tracking
    - Prevention of automatic business data application
    - Audit logging of all review actions

    Security:
    - ❌ No automatic business data application - all require review
    - ❌ No Agent modification of business data - only human action
    - ✅ All review actions logged and auditable
    - ✅ Review state enforced at all stages
    """

    def __init__(
        self,
        persistence: ExecutionPersistenceService,
    ):
        """Initialize Human Gate Service.

        Args:
            persistence: Execution persistence service for audit
        """
        self._persistence = persistence
        self._reviews: Dict[str, AIExecutionReview] = {}  # execution_id -> review

    def mark_for_review(
        self,
        execution_id: str,
        request_id: str,
        tenant_id: int,
        output_type: str,
        content_hash: str,
    ) -> AIExecutionReview:
        """Mark AI execution output for human review.

        Called automatically after AI execution completes.

        Args:
            execution_id: Execution identifier
            request_id: Request identifier
            tenant_id: Tenant identifier
            output_type: Type of AI output
            content_hash: Content integrity hash

        Returns:
            Created review record

        Security:
        - Enforces that all AI outputs require human review
        - Never allows automatic application
        """
        review = AIExecutionReview(
            execution_id=execution_id,
            request_id=request_id,
            tenant_id=tenant_id,
            output_type=output_type,
            content_hash=content_hash,
        )

        self._reviews[execution_id] = review

        # Update execution status to WAITING_HUMAN
        self._persistence.update_execution_status(
            execution_id=execution_id,
            status="WAITING_HUMAN",
        )

        # Log audit event
        self._persistence._log_audit_event(
            execution_id=execution_id,
            event_type=ExecutionAuditEvent.HUMAN_REVIEW_REQUIRED,
            tenant_id=tenant_id,
            metadata={
                "output_type": output_type,
                "content_hash": content_hash[:16],  # Only hash prefix in audit
                "state": AIOutputState.HUMAN_REVIEW,
            }
        )

        logger.info(f"Marked execution {execution_id} for human review (output: {output_type})")
        return review

    # ---- BP-SEC-FIX-11：Review 列表查询（ORM，遵守租户会话 loader criteria）----
    _STATE_TO_ACTION = {
        "WAITING_HUMAN": ReviewAction.PENDING,
        "APPROVED": ReviewAction.APPROVE,
        "REJECTED": ReviewAction.REJECT,
        "APPLIED": ReviewAction.APPROVE,
    }

    def _row_to_review(self, row: Any) -> AIExecutionReview:
        review = AIExecutionReview(
            execution_id=row.request_id,
            request_id=row.request_id,
            tenant_id=row.tenant_id,
            output_type=row.output_type,
            content_hash=row.content_hash,
        )
        try:
            review.state = AIOutputState(row.state)
        except ValueError:
            review.state = AIOutputState.AI_GENERATED
        review.ai_generated_at = (
            datetime.fromisoformat(row.created_at) if row.created_at else datetime.now()
        )
        review.reviewed_at = (
            datetime.fromisoformat(row.reviewed_at) if row.reviewed_at else None
        )
        review.reviewer = row.reviewer
        review.comments = row.comments
        review.action = self._STATE_TO_ACTION.get(row.state, ReviewAction.PENDING)
        review.applied = row.state == AIOutputState.APPLIED.value
        review.applied_at = (
            datetime.fromisoformat(row.applied_at) if row.applied_at else None
        )
        return review

    def list_reviews(
        self, tenant_id: int, state: Optional[str] = None,
        skip: int = 0, limit: int = 20,
    ) -> tuple[int, list[AIExecutionReview]]:
        """按租户分页列出审核记录（ORM 查询，租户作用域由会话 loader criteria 强制）。"""
        from models import AIExecutionReviewRecord

        session = getattr(self._persistence, "_session", None)
        if session is None:
            raise RuntimeError("HumanGateService.list_reviews 需要可用的数据库会话")

        query = session.query(AIExecutionReviewRecord).filter(
            AIExecutionReviewRecord.tenant_id == tenant_id,
        )
        if state:
            query = query.filter(AIExecutionReviewRecord.state == state)

        total = query.count()
        rows = (query.order_by(AIExecutionReviewRecord.id)
                .offset(max(0, skip)).limit(max(1, min(limit, 100))).all())
        return int(total), [self._row_to_review(r) for r in rows]

    def get_review(self, execution_id: str) -> Optional[AIExecutionReview]:
        """Get review record for execution.

        Args:
            execution_id: Execution identifier

        Returns:
            Review record if exists
        """
        return self._reviews.get(execution_id)

    def approve(
        self,
        execution_id: str,
        tenant_id: int,
        reviewer: str,
        comments: Optional[str] = None,
    ) -> AIExecutionReview:
        """Approve AI output for application.

        Args:
            execution_id: Execution identifier
            tenant_id: Tenant identifier
            reviewer: Reviewer user identifier
            comments: Optional review comments

        Returns:
            Updated review record

        Raises:
            ApprovalRequiredError: If no review exists
            HumanGateError: If review already completed
        """
        review = self.get_review(execution_id)
        if not review:
            raise ApprovalRequiredError(f"No review found for execution: {execution_id}")

        if review.action != ReviewAction.PENDING:
            raise HumanGateError(f"Review already {review.action} for execution: {execution_id}")

        # Update review
        review.action = ReviewAction.APPROVE
        review.state = AIOutputState.APPROVED
        review.reviewer = reviewer
        review.reviewed_at = datetime.now()
        review.comments = comments

        # Update execution status
        self._persistence.update_execution_status(
            execution_id=execution_id,
            status="WAITING_HUMAN",  # Still waiting for application
        )

        # Log audit event
        self._persistence.log_human_review(
            execution_id=execution_id,
            tenant_id=tenant_id,
            action="approve",
            reviewer=reviewer,
            comments=comments,
        )

        logger.info(f"Execution {execution_id} approved by {reviewer}")
        return review

    def reject(
        self,
        execution_id: str,
        tenant_id: int,
        reviewer: str,
        comments: Optional[str] = None,
    ) -> AIExecutionReview:
        """Reject AI output.

        Args:
            execution_id: Execution identifier
            tenant_id: Tenant identifier
            reviewer: Reviewer user identifier
            comments: Optional rejection comments

        Returns:
            Updated review record

        Raises:
            ApprovalRequiredError: If no review exists
            HumanGateError: If review already completed
        """
        review = self.get_review(execution_id)
        if not review:
            raise ApprovalRequiredError(f"No review found for execution: {execution_id}")

        if review.action != ReviewAction.PENDING:
            raise HumanGateError(f"Review already {review.action} for execution: {execution_id}")

        # Update review
        review.action = ReviewAction.REJECT
        review.state = AIOutputState.REJECTED
        review.reviewer = reviewer
        review.reviewed_at = datetime.now()
        review.comments = comments

        # Update execution status
        self._persistence.update_execution_status(
            execution_id=execution_id,
            status="FAILED",
            error="AI output rejected by human review",
        )

        # Log audit event
        self._persistence.log_human_review(
            execution_id=execution_id,
            tenant_id=tenant_id,
            action="reject",
            reviewer=reviewer,
            comments=comments,
        )

        logger.info(f"Execution {execution_id} rejected by {reviewer}")
        return review

    def mark_applied(
        self,
        execution_id: str,
        tenant_id: int,
        applied_by: str,
    ) -> AIExecutionReview:
        """Mark approved output as applied to business data.

        Args:
            execution_id: Execution identifier
            tenant_id: Tenant identifier
            applied_by: User applying the output

        Returns:
            Updated review record

        Raises:
            HumanGateError: If review not approved
        """
        review = self.get_review(execution_id)
        if not review:
            raise HumanGateError(f"No review found for execution: {execution_id}")

        if review.action != ReviewAction.APPROVE:
            raise HumanGateError(f"Cannot apply: review not approved (action: {review.action})")

        # Update review
        review.applied = True
        review.applied_at = datetime.now()
        review.state = AIOutputState.APPLIED

        # Update execution status
        self._persistence.update_execution_status(
            execution_id=execution_id,
            status="COMPLETED",
        )

        logger.info(f"Execution {execution_id} marked as applied by {applied_by}")
        return review

    def is_ready_for_application(
        self,
        execution_id: str,
    ) -> bool:
        """Check if execution is ready for business data application.

        Args:
            execution_id: Execution identifier

        Returns:
            True if approved and not yet applied

        Security:
        - Only returns True for approved, unapplied outputs
        - Never allows auto-application
        """
        review = self.get_review(execution_id)
        if not review:
            return False

        return (
            review.action == ReviewAction.APPROVE and
            not review.applied and
            review.state == AIOutputState.APPROVED
        )
