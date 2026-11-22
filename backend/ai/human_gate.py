"""Persistent AI output review with authenticated, atomic human decisions.

The service is request-scoped and stateless. ``AIExecution`` owns execution
metadata; ``AIExecutionReviewRecord`` owns the human review lifecycle.
No external AI request is performed while a review row is locked.
"""
from __future__ import annotations

from typing import Optional, Any
from enum import Enum
import logging
from datetime import datetime, timezone

from .errors import HumanGateError, ApprovalRequiredError
from .execution_persistence import (
    ExecutionAuditEvent,
    ExecutionPersistenceService,
    ExecutionStatus,
)

logger = logging.getLogger("ai.human_gate")


class ReviewAction(str, Enum):
    APPROVE = "approve"
    REJECT = "reject"
    PENDING = "pending"


class AIOutputState(str, Enum):
    AI_GENERATED = "AI_GENERATED"
    WAITING_HUMAN = "WAITING_HUMAN"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    APPLIED = "APPLIED"


class AIExecutionReview:
    """Detached API projection of the persisted review row."""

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
        self.state = AIOutputState.WAITING_HUMAN
        self.content_hash = content_hash
        self.ai_generated_at = datetime.now(timezone.utc)
        self.reviewed_at: Optional[datetime] = None
        self.reviewer: Optional[str] = None
        self.action = ReviewAction.PENDING
        self.comments: Optional[str] = None
        self.applied = False
        self.applied_at: Optional[datetime] = None
        self.version = 1
        self.correlation_id: Optional[str] = None


class HumanGateService:
    """Request-scoped service; all mutable review state is database-owned."""

    def __init__(self, persistence: ExecutionPersistenceService):
        self._persistence = persistence

    def _projection(self, row: Any) -> AIExecutionReview:
        review = AIExecutionReview(
            execution_id=row.request_id, request_id=row.request_id,
            tenant_id=row.tenant_id, output_type=row.output_type,
            content_hash=row.content_hash,
        )
        review.state = AIOutputState(row.state)
        review.ai_generated_at = datetime.fromisoformat(row.created_at)
        review.reviewed_at = (
            datetime.fromisoformat(row.reviewed_at) if row.reviewed_at else None
        )
        review.reviewer = row.reviewer
        review.action = {
            AIOutputState.WAITING_HUMAN: ReviewAction.PENDING,
            AIOutputState.APPROVED: ReviewAction.APPROVE,
            AIOutputState.REJECTED: ReviewAction.REJECT,
            AIOutputState.APPLIED: ReviewAction.APPROVE,
        }[review.state]
        review.comments = row.comments
        review.applied = review.state == AIOutputState.APPLIED
        review.applied_at = (
            datetime.fromisoformat(row.applied_at) if row.applied_at else None
        )
        review.version = row.version
        review.correlation_id = (
            self._persistence._session.info.get("request_id") or None
        )
        return review

    def get_review(self, execution_id: str) -> Optional[AIExecutionReview]:
        from models import AIExecutionReviewRecord

        row = self._persistence._session.query(AIExecutionReviewRecord).filter(
            AIExecutionReviewRecord.request_id == execution_id,
        ).first()
        return self._projection(row) if row is not None else None

    def list_reviews(
        self, tenant_id: int, state: Optional[str] = None,
        skip: int = 0, limit: int = 20,
    ) -> tuple[int, list[AIExecutionReview]]:
        from models import AIExecutionReviewRecord

        query = self._persistence._session.query(AIExecutionReviewRecord).filter(
            AIExecutionReviewRecord.tenant_id == tenant_id,
        )
        if state:
            query = query.filter(AIExecutionReviewRecord.state == state)
        total = query.count()
        rows = query.order_by(AIExecutionReviewRecord.id).offset(skip).limit(limit).all()
        return total, [self._projection(row) for row in rows]

    def mark_for_review(
        self,
        execution_id: str,
        request_id: str,
        tenant_id: int,
        output_type: str,
        content_hash: str,
        output_digest: Optional[str] = None,
        content_json: Optional[str] = None,
        execution_metadata: Optional[dict] = None,
        provider_id: str = "legacy",
        model: str = "legacy",
    ) -> AIExecutionReview:
        """Persist a pending review after the external AI call has completed."""
        from models import AIExecutionReviewRecord

        if request_id != execution_id:
            raise HumanGateError("Execution and request identifiers must match")
        db = self._persistence._session
        try:
            from models import AIExecution

            execution = (
                db.query(AIExecution)
                .filter(AIExecution.request_id == execution_id)
                .populate_existing()
                .with_for_update()
                .first()
            )
            if self.get_review(execution_id) is not None:
                raise HumanGateError(f"Review already exists: {execution_id}")
            if execution is None:
                # Compatibility for existing service callers. Production HTTP
                # generation creates the execution before the external AI call.
                self._persistence.create_execution(
                    tenant_id=tenant_id, request_id=execution_id,
                    provider_id=provider_id, model=model,
                )
                execution = self._persistence._model(execution_id)
            elif execution.tenant_id != tenant_id:
                raise HumanGateError("Access denied - tenant mismatch")
            elif execution.status != ExecutionStatus.CREATED.value:
                raise HumanGateError(
                    f"Execution cannot enter review from state: {execution.status}"
                )
            self._persistence.update_execution_status(
                execution_id, ExecutionStatus.WAITING_HUMAN,
            )
            execution.output_digest = output_digest or content_hash
            if execution_metadata:
                provider_id = str(execution_metadata.get("provider_id") or "").strip()
                model = str(execution_metadata.get("model") or "").strip()
                if not provider_id or not model:
                    raise HumanGateError("Provider execution metadata is incomplete")
                execution.provider_id = provider_id
                execution.model_id = model
                execution.finish_reason = execution_metadata.get("finish_reason")
                # 04C：缺失 token 键时不得写 None（列 NOT NULL）；0 是合法值，必须保留。
                for _field, _col in (
                    ("input_tokens", "total_input_tokens"),
                    ("output_tokens", "total_output_tokens"),
                    ("total_tokens", "total_tokens"),
                ):
                    _value = execution_metadata.get(_field)
                    if _value is not None:
                        setattr(execution, _col, _value)
            now = datetime.now(timezone.utc).isoformat()
            db.add(AIExecutionReviewRecord(
                tenant_id=tenant_id, execution_id=execution.id,
                request_id=execution_id, output_type=output_type,
                content_hash=content_hash, content_json=content_json,
                state=AIOutputState.WAITING_HUMAN.value,
                version=1, created_at=now, updated_at=now,
            ))
            db.commit()
            review = self.get_review(execution_id)
            if review is None:
                raise HumanGateError("Persisted review could not be reloaded")
            return review
        except Exception:
            db.rollback()
            raise

    def _pending_review(self, execution_id: str, tenant_id: int, user: Any):
        from models import AIExecutionReviewRecord
        from rbac import require_review_context

        db = self._persistence._session
        context = require_review_context(db, tenant_id, user)
        row = db.query(AIExecutionReviewRecord).filter(
            AIExecutionReviewRecord.request_id == execution_id,
        ).with_for_update().first()
        if row is None:
            raise ApprovalRequiredError(f"No review found for execution: {execution_id}")
        if row.tenant_id != context.tenant_id:
            raise HumanGateError("Access denied - tenant mismatch")
        if row.state != AIOutputState.WAITING_HUMAN.value:
            raise HumanGateError(f"Review already {row.state} for execution: {execution_id}")
        return row, context

    def _write_decision_audit(self, execution_id: str, action: str, context: Any) -> None:
        from audit_ops import audit_write

        detail = f"execution={execution_id} actor={context.actor}"
        request_id = self._persistence._session.info.get("request_id")
        if request_id:
            detail += f" request_id={request_id}"
        audit_write(
            self._persistence._session, context.tenant_id,
            entity_type="ai_review", action=action, principal=context.principal,
            detail=detail, commit=False,
        )

    def _decide(
        self, execution_id: str, tenant_id: int, user: Any,
        comments: Optional[str], action: ReviewAction,
    ) -> AIExecutionReview:
        from models import AIExecutionReviewRecord

        db = self._persistence._session
        try:
            row, context = self._pending_review(execution_id, tenant_id, user)
            # Enforce the row lock before the first flushed ORM write, including
            # databases where SELECT FOR UPDATE is otherwise deferred.
            db.connection()
            state = (AIOutputState.APPROVED if action == ReviewAction.APPROVE
                     else AIOutputState.REJECTED)
            now = datetime.now(timezone.utc).isoformat()
            # The pending row is locked above and its state was checked after
            # lock acquisition. ORM mutation is required by the
            # repository's tenant-scoped Session guard (Core bulk writes are denied).
            row.state = state.value
            row.version += 1
            row.reviewer = context.actor
            row.reviewed_at = now
            row.comments = comments
            row.updated_at = now
            db.flush()
            status = (ExecutionStatus.WAITING_HUMAN if action == ReviewAction.APPROVE
                      else ExecutionStatus.FAILED)
            self._persistence.update_execution_status(
                execution_id, status,
                error="AI output rejected by human review"
                if action == ReviewAction.REJECT else None,
            )
            self._persistence.log_human_review(
                execution_id=execution_id, tenant_id=context.tenant_id,
                action=action.value, reviewer=context.actor, comments=comments,
            )
            self._write_decision_audit(execution_id, action.value, context)
            db.commit()
            return self.get_review(execution_id)
        except Exception:
            db.rollback()
            raise

    def approve(
        self, execution_id: str, tenant_id: int, user: Any,
        comments: Optional[str] = None,
    ) -> AIExecutionReview:
        return self._decide(execution_id, tenant_id, user, comments, ReviewAction.APPROVE)

    def reject(
        self, execution_id: str, tenant_id: int, user: Any,
        comments: Optional[str] = None,
    ) -> AIExecutionReview:
        return self._decide(execution_id, tenant_id, user, comments, ReviewAction.REJECT)

    def decide_batch(
        self, execution_ids: list[str], tenant_id: int, user: Any,
        action: ReviewAction, comments: Optional[str] = None,
    ) -> dict:
        """Decide each review in its own transaction, preserving partial success."""
        if action not in (ReviewAction.APPROVE, ReviewAction.REJECT):
            raise HumanGateError("Batch action must be approve or reject")
        if not execution_ids or len(execution_ids) > 100:
            raise HumanGateError("Batch must contain between 1 and 100 executions")
        if len(set(execution_ids)) != len(execution_ids):
            raise HumanGateError("Batch execution identifiers must be unique")
        items = []
        for execution_id in execution_ids:
            try:
                review = self._decide(
                    execution_id, tenant_id, user, comments, action,
                )
                items.append({
                    "execution_id": execution_id, "success": True,
                    "state": review.state.value, "version": review.version,
                    "reviewer": review.reviewer,
                })
            except Exception as exc:
                items.append({
                    "execution_id": execution_id, "success": False,
                    "error": str(exc)[:300],
                })
        succeeded = sum(item["success"] for item in items)
        return {
            "success": succeeded == len(items), "total": len(items),
            "succeeded": succeeded, "failed": len(items) - succeeded,
            "items": items,
        }

    def mark_applied(
        self, execution_id: str, tenant_id: int, user: Any,
    ) -> AIExecutionReview:
        from models import AIExecutionReviewRecord
        from rbac import require_review_context

        db = self._persistence._session
        try:
            context = require_review_context(db, tenant_id, user)
            row = db.query(AIExecutionReviewRecord).filter(
                AIExecutionReviewRecord.request_id == execution_id,
            ).with_for_update().first()
            if row is None:
                raise HumanGateError(f"No review found for execution: {execution_id}")
            if row.tenant_id != context.tenant_id:
                raise HumanGateError("Access denied - tenant mismatch")
            if row.state != AIOutputState.APPROVED.value:
                raise HumanGateError(f"Cannot apply: review not approved (state: {row.state})")
            db.connection()
            now = datetime.now(timezone.utc).isoformat()
            row.state = AIOutputState.APPLIED.value
            row.version += 1
            row.applied_at = now
            row.updated_at = now
            db.flush()
            self._persistence.update_execution_status(
                execution_id, ExecutionStatus.COMPLETED,
            )
            self._write_decision_audit(execution_id, "apply", context)
            db.commit()
            return self.get_review(execution_id)
        except Exception:
            db.rollback()
            raise

    def is_ready_for_application(self, execution_id: str) -> bool:
        review = self.get_review(execution_id)
        return review is not None and review.state == AIOutputState.APPROVED
