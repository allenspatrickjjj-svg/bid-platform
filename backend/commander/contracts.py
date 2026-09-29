"""Bid Commander application-layer contracts (pure, framework-free).

This module is intentionally dependency-free: it imports only the Python
standard library. It MUST NEVER reference the FastAPI framework, SQLAlchemy,
provider SDKs, the WorkBuddy client, MCP transport, migrations, or any backend
domain module.

Commander is a NON-AUTHORITATIVE orchestration layer that operates on a
server-resolved :class:`AccessContext` and supplied authoritative snapshots.
The application foundation only *derives / plans / references*; it never
executes final business authority, AI execution, or persistence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, FrozenSet, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Exact 13 command IDs — FROZEN
# ---------------------------------------------------------------------------
# Do NOT rename, duplicate, reorder, expand to 14, or reduce below 13.
COMMAND_IDS: Tuple[str, ...] = (
    "commander.situation.inspect.v1",
    "commander.attention.list.v1",
    "commander.next-actions.plan.v1",
    "advisory.reanalyze.v1",
    "advisory.human-review.request.v1",
    "inquiry.candidate.materialize.request.v1",
    "automated-bid.observe.v1",
    "automated-bid.retry.request.v1",
    "workflow.observe.v1",
    "reminder.create.request.v1",
    "external-execution.prepare.v1",
    "proposal.external-result-apply.request.v1",
    "commercial.external-result-apply.request.v1",
)

EXPECTED_COMMAND_COUNT = 13

# Command IDs expressed without their trailing ".v1" version suffix (registry base keys).
COMMAND_BASE_IDS: Tuple[str, ...] = tuple(_cid.rsplit(".v", 1)[0] for _cid in COMMAND_IDS)


class CommandType(str, Enum):
    SITUATION = "situation"
    ATTENTION = "attention"
    NEXT_ACTION = "next-action"
    ADVISORY = "advisory"
    ORCHESTRATION = "orchestration"


class SourceAvailability(str, Enum):
    """Explicit source-state semantics. DEGRADED / UNAVAILABLE must never be
    converted into 0 / complete / ready / safe / no-risk / no-action-needed."""

    AVAILABLE = "available"
    EMPTY = "empty"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


class CommandAvailability(str, Enum):
    """Frozen command-level availability classification.

    Distinct from :class:`SourceAvailability`: a command may be AVAILABLE,
    PARTIAL (registered but a required sub-capability is absent), or UNAVAILABLE
    (no canonical execution owner). These three states are frozen by contract.
    """

    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class SideEffectClass(str, Enum):
    NONE = "none"
    REQUEST_ONLY = "request-only"
    EXISTING_AUTHORITY_MUTATION = "existing-authority-mutation"


class FailClosedReason(str, Enum):
    SOURCE_NOT_WIRED = "source-not-wired"
    SOURCE_CAPABILITY_UNAVAILABLE = "source-capability-unavailable"
    NO_AUTOMATED_BID_RUNTIME = "no-automated-bid-runtime"
    NO_GOVERNED_RETRY_OWNER = "no-governed-retry-owner"
    REMINDER_CAPABILITY_NOT_AVAILABLE = "reminder-capability-not-available"
    PERMISSION_GAP = "permission-gap"
    MISSING_TENANT_SCOPE = "missing-tenant-scope"
    MISSING_PROJECT_SCOPE = "missing-project-scope"
    CROSS_TENANT_MISMATCH = "cross-tenant-mismatch"
    CROSS_PROJECT_MISMATCH = "cross-project-mismatch"
    UNKNOWN_COMMAND = "unknown-command"
    UNKNOWN_VERSION = "unknown-version"
    DUPLICATE_COMMAND_ID = "duplicate-command-id"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class CommanderError(Exception):
    """Base class for Commander application-layer failures."""


class AuthorizationError(CommanderError):
    """Raised when required server-resolved authorization/scope is absent."""


class FailClosedError(CommanderError):
    """Raised when a command/operation must fail closed.

    Carries the deterministic :class:`FailClosedReason` so callers and audits
    can distinguish failure modes without guessing.
    """

    def __init__(self, reason: FailClosedReason, message: str = ""):
        self.reason = reason
        super().__init__(message or reason.value)


# ---------------------------------------------------------------------------
# Server-resolved access context
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AccessContext:
    """Server-resolved identity and scope.

    This context is constructed by the server (006C-R) from authentication,
    the Identity Bridge, and RBAC. The application layer MUST NOT trust any
    client-supplied ``tenant_id``, client role, or client Human-Accept actor.

    ``user_id`` (legacy ``User.id``) and ``tenant_user_id`` (``TenantUser.id``)
    are intentionally separate — they MUST NOT be treated as equal.
    """

    tenant_id: Optional[str] = None
    project_tenant_id: Optional[str] = None  # tenant that owns the project scope
    project_id: Optional[str] = None
    user_id: Optional[str] = None
    tenant_user_id: Optional[str] = None
    permissions: FrozenSet[str] = field(default_factory=frozenset)

    def has_permission(self, permission: str) -> bool:
        return permission in self.permissions

    def require_permission(self, permission: str) -> None:
        if permission not in self.permissions:
            raise AuthorizationError(f"missing required permission: {permission}")

    def require_scope(self, project_scope: str) -> None:
        """Fail closed when tenant/project scope is absent or mismatched."""
        if not self.tenant_id:
            raise AuthorizationError(FailClosedReason.MISSING_TENANT_SCOPE.value)
        if self.project_tenant_id is not None and self.project_tenant_id != self.tenant_id:
            raise AuthorizationError(FailClosedReason.CROSS_TENANT_MISMATCH.value)
        if not self.project_id:
            raise AuthorizationError(FailClosedReason.MISSING_PROJECT_SCOPE.value)
        if self.project_id != project_scope:
            raise AuthorizationError(FailClosedReason.CROSS_PROJECT_MISMATCH.value)


# ---------------------------------------------------------------------------
# Source snapshot
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SourceSnapshot:
    """An authoritative read-model snapshot for one source dimension.

    ``payload`` is an opaque authoritative reference (a ``dict`` projection),
    never a fabricated value. When the source is DEGRADED / UNAVAILABLE the
    ``reason`` explains why and ``payload`` stays ``None``.
    """

    source: str
    availability: SourceAvailability
    reason: Optional[str] = None
    payload: Optional[dict] = None

    def is_usable(self) -> bool:
        return self.availability in (
            SourceAvailability.AVAILABLE,
            SourceAvailability.EMPTY,
        )

    @classmethod
    def available(cls, source: str, payload: Optional[dict] = None) -> "SourceSnapshot":
        return cls(source=source, availability=SourceAvailability.AVAILABLE, payload=payload)

    @classmethod
    def empty(cls, source: str) -> "SourceSnapshot":
        return cls(source=source, availability=SourceAvailability.EMPTY)

    @classmethod
    def degraded(cls, source: str, reason: str) -> "SourceSnapshot":
        return cls(source=source, availability=SourceAvailability.DEGRADED, reason=reason)

    @classmethod
    def unavailable(cls, source: str, reason: str) -> "SourceSnapshot":
        return cls(source=source, availability=SourceAvailability.UNAVAILABLE, reason=reason)


# ---------------------------------------------------------------------------
# Situation / Attention / Next Action projections
# ---------------------------------------------------------------------------
# Situation dimensions required by the frozen contract. Deadlines and milestones
# are Situation DIMENSIONS (read-model inputs), NOT Commander commands.
SITUATION_DIMENSIONS: Tuple[str, ...] = (
    "project",
    "tender_analysis",
    "scoring",
    "strategy",
    "selection",
    "pricing",
    "bid_assembly",
    "ai_external_execution",
    "workflow",
    "deadlines",
    "milestones",
    "results_readiness",
)


@dataclass(frozen=True)
class Situation:
    """Project-scoped, derived, read-only, non-authoritative Commander Situation.

    There is deliberately NO aggregate "ready" / "risk-free" conclusion. Each
    dimension retains its own availability so degraded inputs are surfaced,
    never hidden behind a false green light.
    """

    project_scope: str
    dimensions: Dict[str, SourceSnapshot] = field(default_factory=dict)


@dataclass(frozen=True)
class AttentionItem:
    """A derived, explainable, source-linked attention signal.

    Every item preserves provenance: ``source``, ``reason``, ``evidence``,
    and optionally a related object / command / next-action. Severity/priority
    is left ``None`` unless an explicit deterministic Commander rule supplies it.
    """

    source: str
    reason: str
    evidence: str
    related_object: Optional[str] = None
    related_command_id: Optional[str] = None
    related_next_action: Optional[str] = None
    source_availability: Optional[SourceAvailability] = None
    severity: Optional[str] = None


@dataclass(frozen=True)
class NextAction:
    """A typed next-action plan/projection (NOT final business authority)."""

    command_id: str
    reason: str
    affected_reference: Optional[str] = None
    evidence: Optional[str] = None
    execution_owner: Optional[str] = None
    availability: SourceAvailability = SourceAvailability.AVAILABLE
    human_gate: Optional[str] = None
    result_authority: Optional[str] = None
    fail_closed_reason: Optional[str] = None


@dataclass(frozen=True)
class CommandResolution:
    """Describes whether a command may be resolved and its authority boundaries.

    The application foundation only RESOLVES (plans/references); it never
    executes. ``executable`` reflects authorization + availability, but even
    when ``executable`` is True the command remains request-only / human-gated
    and never performs final Human Accept, final content mutation, or deposit.
    """

    command_id: str
    executable: bool
    availability: CommandAvailability
    execution_owner: Optional[str]
    side_effect: SideEffectClass
    human_gate: Optional[str]
    result_authority: Optional[str]
    fail_closed_reason: Optional[str] = None


@dataclass(frozen=True)
class CommandDefinition:
    """Immutable, server-controlled command metadata.

    Loaded from the frozen module-level registry only. Never supplied,
    overridden, or replaced by client input.
    """

    command_id: str
    command_type: CommandType
    intent: str
    execution_owner: str  # actual existing service/module, or "NONE"
    required_permissions: FrozenSet[str]
    availability: CommandAvailability  # AVAILABLE / PARTIAL / UNAVAILABLE (frozen)
    side_effect: SideEffectClass
    human_gate: Optional[str]
    result_authority: Optional[str]
    fail_closed_reason: Optional[FailClosedReason] = None
