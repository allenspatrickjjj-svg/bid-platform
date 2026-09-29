"""Immutable, server-controlled Bid Commander command registry.

The registry is a module-level constant. It is intentionally NOT loadable from
browser input, request JSON, a database row, an environment variable, or an
external AI result (test AG). The exact 13 command IDs are frozen by the
Architecture Controller; unknown command / unknown version / duplicate ID all
fail closed.
"""

from __future__ import annotations

from commander.contracts import (
    COMMAND_BASE_IDS,
    COMMAND_IDS,
    CommandAvailability,
    CommandDefinition,
    CommandType,
    EXPECTED_COMMAND_COUNT,
    FailClosedError,
    FailClosedReason,
    SideEffectClass,
)

# ---------------------------------------------------------------------------
# Frozen 13-command definitions
# ---------------------------------------------------------------------------
# Availability is taken verbatim from the sealed contract (docs/architecture/
# TASK-AI-CORE-006B-R-CONTRACT.md §19): AVAILABLE = 01,02,03,04,05,09,11,12,13;
# PARTIAL = 06 (Inquiry authority exists, candidate-materialize sub-capability
# absent); UNAVAILABLE = 07,08,10 (no canonical owner).
_DEFINITIONS: tuple[CommandDefinition, ...] = (
    CommandDefinition(
        command_id="commander.situation.inspect.v1",
        command_type=CommandType.SITUATION,
        intent="Build/read the project-scoped Commander Situation from existing authorities.",
        execution_owner="commander application read-model",
        required_permissions=frozenset({"project.read"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.NONE,
        human_gate=None,
        result_authority=None,
    ),
    CommandDefinition(
        command_id="commander.attention.list.v1",
        command_type=CommandType.ATTENTION,
        intent="Derive project-scoped attention items from Situation and authority state.",
        execution_owner="commander application projection",
        required_permissions=frozenset({"project.read"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.NONE,
        human_gate=None,
        result_authority=None,
    ),
    CommandDefinition(
        command_id="commander.next-actions.plan.v1",
        command_type=CommandType.NEXT_ACTION,
        intent="Derive permitted next actions from Situation/Attention/RBAC/scope/lifecycle.",
        execution_owner="commander application projection",
        required_permissions=frozenset({"project.read"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.NONE,
        human_gate=None,
        result_authority=None,
    ),
    CommandDefinition(
        command_id="advisory.reanalyze.v1",
        command_type=CommandType.ADVISORY,
        intent="Request governed AI-assisted reanalysis/advisory via existing Business AI authority.",
        execution_owner="business_ai (routers/business_ai.py + ai_task_registry.py)",
        required_permissions=frozenset({"analysis.read"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.REQUEST_ONLY,
        human_gate="ai_advisory",
        result_authority="business_ai (advisory)",
    ),
    CommandDefinition(
        command_id="advisory.human-review.request.v1",
        command_type=CommandType.ADVISORY,
        intent="Request/route a case to existing human-review authority (NOT Human Accept).",
        execution_owner="human_review (jobs.py / workspace.py / result_pipeline.py)",
        required_permissions=frozenset({"project.read"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.REQUEST_ONLY,
        human_gate="review.accept",
        result_authority="review.accept (human)",
    ),
    CommandDefinition(
        command_id="inquiry.candidate.materialize.request.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="Request materialization of an inquiry candidate via existing Inquiry authority.",
        execution_owner="inquiry (models.Inquiry + routers/canonical.py)",
        required_permissions=frozenset({"inquiry.write"}),
        availability=CommandAvailability.PARTIAL,  # candidate-materialize sub-capability absent
        side_effect=SideEffectClass.NONE,
        human_gate=None,
        result_authority=None,
        fail_closed_reason=FailClosedReason.SOURCE_CAPABILITY_UNAVAILABLE,
    ),
    CommandDefinition(
        command_id="automated-bid.observe.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="Observe existing automated-bid/execution state (read/observe only).",
        execution_owner="NONE",
        required_permissions=frozenset(),
        availability=CommandAvailability.UNAVAILABLE,  # no canonical automated-bid runtime
        side_effect=SideEffectClass.NONE,
        human_gate=None,
        result_authority=None,
        fail_closed_reason=FailClosedReason.NO_AUTOMATED_BID_RUNTIME,
    ),
    CommandDefinition(
        command_id="automated-bid.retry.request.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="Request retry through an EXISTING governed execution owner only (not a second engine).",
        execution_owner="NONE",
        required_permissions=frozenset(),
        availability=CommandAvailability.UNAVAILABLE,  # no safe retry owner
        side_effect=SideEffectClass.NONE,
        human_gate=None,
        result_authority=None,
        fail_closed_reason=FailClosedReason.NO_GOVERNED_RETRY_OWNER,
    ),
    CommandDefinition(
        command_id="workflow.observe.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="Observe existing workflow/project-lifecycle state (read/observe only).",
        execution_owner="workflow (workflow_runtime.py + routers/workflow.py GET)",
        required_permissions=frozenset({"project.read"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.NONE,
        human_gate=None,
        result_authority=None,
    ),
    CommandDefinition(
        command_id="reminder.create.request.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="Request reminder creation via an existing reminder authority IF such authority exists.",
        execution_owner="NONE",
        required_permissions=frozenset(),
        availability=CommandAvailability.UNAVAILABLE,  # no canonical reminder authority
        side_effect=SideEffectClass.NONE,
        human_gate=None,
        result_authority=None,
        fail_closed_reason=FailClosedReason.REMINDER_CAPABILITY_NOT_AVAILABLE,
    ),
    CommandDefinition(
        command_id="external-execution.prepare.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="Prepare governed external execution via existing ExternalDispatch control plane.",
        execution_owner="external_dispatch (routers/external_dispatch.py + task_package.py)",
        required_permissions=frozenset({"project.read"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.REQUEST_ONLY,
        human_gate="external_dispatch",
        result_authority="ExternalDispatch",
    ),
    CommandDefinition(
        command_id="proposal.external-result-apply.request.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="Request application of an external result to proposal/solution flow (REQUEST only).",
        execution_owner="solution (models.Solution) + routes to review.accept",
        required_permissions=frozenset({"solution.write"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.REQUEST_ONLY,
        human_gate="review.accept",
        result_authority="review.accept (human)",
    ),
    CommandDefinition(
        command_id="commercial.external-result-apply.request.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="Request application of an external result to commercial/pricing flow (REQUEST only).",
        execution_owner="pricing (routers/pricing.py) + routes to quote.review/quote.lock",
        required_permissions=frozenset({"quote.write"}),
        availability=CommandAvailability.AVAILABLE,
        side_effect=SideEffectClass.REQUEST_ONLY,
        human_gate="quote.lock",
        result_authority="quote.lock/review (human)",
    ),
)

# Exact-command-id keyed registry (immutable).
REGISTRY: dict[str, CommandDefinition] = {d.command_id: d for d in _DEFINITIONS}

# Base-id (version-stripped) keyed registry for unknown-version detection.
_BASE_REGISTRY: dict[str, CommandDefinition] = {
    d.command_id.rsplit(".v", 1)[0]: d for d in _DEFINITIONS
}


def _split_version(command_id: str) -> tuple[str, Optional[str]]:
    parts = command_id.rsplit(".v", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return parts[0], "v" + parts[1]
    return command_id, None


def get_command(command_id: str) -> CommandDefinition:
    """Return the frozen definition, failing closed on unknown command/version."""
    if command_id in REGISTRY:
        return REGISTRY[command_id]
    base, _version = _split_version(command_id)
    if base in _BASE_REGISTRY:
        raise FailClosedError(
            FailClosedReason.UNKNOWN_VERSION,
            f"command base known but version unsupported: {command_id}",
        )
    raise FailClosedError(
        FailClosedReason.UNKNOWN_COMMAND,
        f"unknown command: {command_id}",
    )


def list_commands() -> list[CommandDefinition]:
    # Preserve the frozen CMD-01..CMD-13 ordering.
    return [REGISTRY[cid] for cid in COMMAND_IDS]


def validate_registry() -> None:
    """Assert exactly 13 unique command IDs and the frozen ordering/bases."""
    if len(REGISTRY) != EXPECTED_COMMAND_COUNT:
        raise FailClosedError(
            FailClosedReason.DUPLICATE_COMMAND_ID,
            f"expected {EXPECTED_COMMAND_COUNT} commands, found {len(REGISTRY)}",
        )
    if set(REGISTRY) != set(COMMAND_IDS):
        raise FailClosedError(
            FailClosedReason.DUPLICATE_COMMAND_ID,
            "registry command IDs diverge from the frozen COMMAND_IDS",
        )
    if set(_BASE_REGISTRY) != set(COMMAND_BASE_IDS):
        raise FailClosedError(
            FailClosedReason.DUPLICATE_COMMAND_ID,
            "registry base IDs diverge from the frozen COMMAND_BASE_IDS",
        )


# Validate at import time so any accidental drift fails loudly and early.
validate_registry()


# Convenience constants for availability reporting.
AVAILABLE_COMMANDS: tuple[str, ...] = tuple(
    d.command_id for d in _DEFINITIONS if d.availability == CommandAvailability.AVAILABLE
)
PARTIAL_COMMANDS: tuple[str, ...] = tuple(
    d.command_id for d in _DEFINITIONS if d.availability == CommandAvailability.PARTIAL
)
UNAVAILABLE_COMMANDS: tuple[str, ...] = tuple(
    d.command_id for d in _DEFINITIONS if d.availability == CommandAvailability.UNAVAILABLE
)
