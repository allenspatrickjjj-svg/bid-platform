"""Batch Human Gate (Phase C-5.7, D-16) — bulk approve/reject for Agent results.

Design constraints (docs/authorization-decisions-v1.2.md D-16 §1):

1. **Compose, never modify** — every item still flows through the Phase C-2
   :class:`~agent_runtime.gate.HumanGate` ``approve()`` / ``reject()``. No bulk
   ORM ``UPDATE`` may skip the gate, and no single "batch audit" row may
   replace per-item decision evidence.
2. **Pre-validation is fail closed and side-effect free** — if any id is out of
   tenant scope or not ``WAITING_HUMAN``, the whole batch is refused *before* a
   single row changes (no partial write on a rejected request).
3. **Honest reporting** — a mid-run failure (concurrent review by another
   operator, or a row that vanished between validation and execution) flips
   ``partial`` to True together with the per-item reason. The service never
   claims a full success it did not achieve.

Bulk approval is **not** a review relaxation: ``requires_human_review``, the
``WAITING_HUMAN`` precondition, the state machine and per-item audit stay
exactly as in the single-item path. Batch size is bounded to keep one request
from turning into an unbounded write burst.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from .gate import HumanGate
from .models import AgentTask

#: Hard cap for a single batch request (D-16 §1).
MAX_BATCH = 50

_ACTIONS = ("approve", "reject")


class BatchRequestError(ValueError):
    """Malformed batch request — maps to HTTP 400 (D-16 §1)."""


class BatchNotFoundError(LookupError):
    """One or more ids are not visible inside this tenant — maps to HTTP 404."""

    def __init__(self, missing: Iterable[int]):
        self.missing: List[int] = sorted({int(item) for item in missing})
        super().__init__(f"Execution not found: {self.missing}")


class BatchStateError(RuntimeError):
    """One or more ids are not awaiting human review — maps to HTTP 409."""

    def __init__(self, blocked: Dict[int, Optional[str]]):
        self.blocked: Dict[int, Optional[str]] = {int(k): v for k, v in blocked.items()}
        super().__init__(f"Not awaiting human review: {self.blocked}")


class BatchHumanGate:
    """Tenant-bound batch orchestrator over the single-item :class:`HumanGate`.

    The class is deliberately stateless per request: construct it with the
    request-scoped session and the tenant resolved by the canonical dependency
    (``require_legacy_tenant``), then call :meth:`decide` once.
    """

    MAX_BATCH = MAX_BATCH

    def __init__(self, db: Session, tenant_id: int):
        if isinstance(tenant_id, bool) or not isinstance(tenant_id, int) or tenant_id <= 0:
            raise BatchRequestError("tenant_id must be a positive integer")
        self._db = db
        self._tenant_id = tenant_id

    # ------------------------------------------------------------------
    # Structural validation (400)
    # ------------------------------------------------------------------
    def normalize_ids(self, execution_ids: Iterable[Any]) -> List[int]:
        """Validate batch shape and return ids in request order.

        Raises:
            BatchRequestError: empty, over cap, non-positive, non-int or
                duplicated ids (including ``bool`` masquerading as int).
        """
        if execution_ids is None:
            raise BatchRequestError("execution_ids is required")
        if isinstance(execution_ids, (str, bytes, dict)):
            raise BatchRequestError("execution_ids must be a list of integers")
        raw = list(execution_ids)
        if not raw:
            raise BatchRequestError("execution_ids must not be empty")
        if len(raw) > self.MAX_BATCH:
            raise BatchRequestError(
                f"execution_ids exceeds MAX_BATCH={self.MAX_BATCH} (got {len(raw)})"
            )
        ids: List[int] = []
        for value in raw:
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise BatchRequestError(f"invalid execution id: {value!r}")
            ids.append(value)
        if len(set(ids)) != len(ids):
            raise BatchRequestError("execution_ids must not contain duplicates")
        return ids

    # ------------------------------------------------------------------
    # Pre-validation (404 / 409, zero side effects)
    # ------------------------------------------------------------------
    def prevalidate(self, execution_ids: List[int]) -> None:
        """Assert every id is in scope and awaiting review. Never writes."""
        rows = (
            self._db.query(AgentTask.id, AgentTask.status, AgentTask.tenant_id)
            .filter(AgentTask.id.in_(execution_ids))
            .all()
        )
        in_scope: Dict[int, Optional[str]] = {
            int(row.id): row.status
            for row in rows
            if row.tenant_id == self._tenant_id
        }
        missing = [item for item in execution_ids if item not in in_scope]
        if missing:
            raise BatchNotFoundError(missing)
        blocked = {
            item: in_scope[item]
            for item in execution_ids
            if in_scope[item] != HumanGate.STATUS_PENDING
        }
        if blocked:
            raise BatchStateError(blocked)

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def decide(
        self,
        execution_ids: Iterable[Any],
        *,
        action: str,
        actor: str,
        note: Optional[str] = None,
        principal: Any = None,
    ) -> Dict[str, Any]:
        """Apply one human decision to every id in the batch.

        Args:
            execution_ids: Batch ids (validated in request order).
            action: ``"approve"`` or ``"reject"``.
            actor: Reviewer name recorded on the task summary and audit detail.
            note: Review notes (approve) / rejection reason (reject, required).
            principal: Audit principal resolved by the caller (identity bridge).

        Returns:
            Dict with ``success`` / ``batch_id`` / ``requested`` / per-action
            count / ``failed`` / ``partial`` and the per-item ``items`` list.

        Raises:
            BatchRequestError: malformed request.
            BatchNotFoundError: any id outside the tenant.
            BatchStateError: any id not ``WAITING_HUMAN``.
        """
        if action not in _ACTIONS:
            raise BatchRequestError(f"unsupported action: {action!r}")
        ids = self.normalize_ids(execution_ids)
        cleaned_note = (note or "").strip()
        if action == "reject" and not cleaned_note:
            raise BatchRequestError("reason is required for batch reject")

        self.prevalidate(ids)

        batch_id = f"batch-{uuid.uuid4().hex[:12]}"
        gate = HumanGate(self._db)
        items: List[Dict[str, Any]] = []

        for execution_id in ids:
            try:
                # Defence in depth: the tenant guard is re-asserted per item so a
                # scope change between validation and execution cannot slip
                # through (the single-item gate filters by id only).
                if not self._in_scope(execution_id):
                    raise BatchNotFoundError([execution_id])

                def write_audit() -> None:
                    self._audit(
                        execution_id=execution_id,
                        action=action,
                        actor=actor,
                        principal=principal,
                        note=cleaned_note,
                        batch_id=batch_id,
                        batch_size=len(ids),
                    )

                if action == "approve":
                    task = gate.approve(
                        task_id=execution_id,
                        approved_by=actor,
                        notes=cleaned_note or None,
                        audit=write_audit,
                    )
                else:
                    task = gate.reject(
                        task_id=execution_id,
                        rejected_by=actor,
                        reason=cleaned_note,
                        audit=write_audit,
                    )
                items.append(
                    {
                        "execution_id": execution_id,
                        "ok": True,
                        "status": task.status,
                        "error": None,
                    }
                )
            except Exception as exc:  # noqa: BLE001 — reported, never swallowed
                self._db.rollback()
                persisted_status = self._db.query(AgentTask.status).filter(
                    AgentTask.id == execution_id
                ).scalar()
                items.append(
                    {
                        "execution_id": execution_id,
                        "ok": False,
                        "status": persisted_status,
                        "error": str(exc),
                    }
                )

        succeeded = [item for item in items if item["ok"]]
        failed = [item for item in items if not item["ok"]]
        key = "approved" if action == "approve" else "rejected"

        return {
            "success": not failed,
            "batch_id": batch_id,
            "action": action,
            "requested": len(ids),
            key: len(succeeded),
            "failed": len(failed),
            "partial": bool(succeeded) and bool(failed),
            "items": items,
        }

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _in_scope(self, execution_id: int) -> bool:
        row = (
            self._db.query(AgentTask.id)
            .filter(AgentTask.id == execution_id, AgentTask.tenant_id == self._tenant_id)
            .first()
        )
        return row is not None

    def _audit(
        self,
        *,
        execution_id: int,
        action: str,
        actor: str,
        principal: Any,
        note: str,
        batch_id: str,
        batch_size: int,
    ) -> None:
        """Write one audit row per decided execution (D-16 §1: no batch roll-up)."""
        from audit_ops import audit_write

        detail = f"by={actor} batch={batch_id} size={batch_size}"
        if note:
            detail = f"{detail} note={note}"
        audit_write(
            self._db,
            self._tenant_id,
            entity_type="agent_task",
            action=action,
            principal=principal,
            entity_id=execution_id,
            detail=detail,
            commit=False,
        )


__all__ = [
    "MAX_BATCH",
    "BatchHumanGate",
    "BatchRequestError",
    "BatchNotFoundError",
    "BatchStateError",
]
