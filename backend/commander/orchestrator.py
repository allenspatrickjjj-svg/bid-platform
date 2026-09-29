"""Commander application orchestrator (non-authoritative, dependency-injected).

The orchestrator derives the Situation, Attention, and Next-Action projections
and resolves commands. It produces governed execution *references/plans* but
NEVER executes final business authority, AI execution, or persistence.

It imports only stdlib + its own sibling modules. No FastAPI, SQLAlchemy, ORM
write, provider SDK, httpx, WorkBuddy client, or MCP transport is referenced
anywhere in this package.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from commander.contracts import (
    AccessContext,
    AttentionItem,
    AuthorizationError,
    CommandAvailability,
    CommandResolution,
    FailClosedError,
    FailClosedReason,
    NextAction,
    SideEffectClass,
    SourceAvailability,
    SourceSnapshot,
    Situation,
    SITUATION_DIMENSIONS,
)
from commander.ports import SourceProvider
from commander.registry import (
    COMMAND_IDS,
    REGISTRY,
    get_command,
)


class CommanderOrchestrator:
    """Pure application orchestrator.

    ``providers`` maps a Situation dimension name to a concrete
    :class:`SourceProvider` (wired by 006C-R). Dimensions without a provider
    resolve to DEGRADED(source-not-wired) — surfaced, never hidden.
    """

    def __init__(self, providers: Optional[Dict[str, SourceProvider]] = None):
        self._providers: Dict[str, SourceProvider] = providers or {}

    # -- Situation ----------------------------------------------------------
    def build_situation(self, ctx: AccessContext, project_scope: str) -> Situation:
        """Build the derived, read-only, project-scoped Situation.

        Fails closed when the caller lacks ``project.read`` or required scope.
        Every required dimension (including deadlines / milestones) is present;
        unwired dimensions are DEGRADED, never converted to ready/complete.
        """
        ctx.require_permission("project.read")
        ctx.require_scope(project_scope)

        dimensions: Dict[str, SourceSnapshot] = {}
        for dim in SITUATION_DIMENSIONS:
            provider = self._providers.get(dim)
            if provider is None:
                dimensions[dim] = SourceSnapshot.degraded(
                    source=dim, reason=FailClosedReason.SOURCE_NOT_WIRED.value
                )
            else:
                dimensions[dim] = provider.provide(ctx, project_scope)
        return Situation(project_scope=project_scope, dimensions=dimensions)

    # -- Attention ----------------------------------------------------------
    def derive_attention(self, situation: Situation) -> List[AttentionItem]:
        """Derive explainable, source-linked attention items.

        One item per non-AVAILABLE dimension. No severity is invented; each item
        preserves provenance (source / reason / evidence / related command).
        """
        items: List[AttentionItem] = []
        for dim, snapshot in situation.dimensions.items():
            if snapshot.availability == SourceAvailability.AVAILABLE:
                continue
            if snapshot.availability == SourceAvailability.EMPTY:
                items.append(
                    AttentionItem(
                        source=dim,
                        reason="authoritative source returned no data yet",
                        evidence="EMPTY",
                        related_command_id="commander.situation.inspect.v1",
                        source_availability=snapshot.availability,
                    )
                )
                continue
            # DEGRADED or UNAVAILABLE
            items.append(
                AttentionItem(
                    source=dim,
                    reason=snapshot.reason or snapshot.availability.value,
                    evidence=(
                        f"{snapshot.availability.value}:"
                        f"{snapshot.reason or 'no authoritative payload'}"
                    ),
                    related_command_id="commander.situation.inspect.v1",
                    source_availability=snapshot.availability,
                )
            )
        return items

    # -- Next actions -------------------------------------------------------
    def plan_next_actions(
        self,
        ctx: AccessContext,
        project_scope: str,
        situation: Situation,
        attention: List[AttentionItem],
    ) -> List[NextAction]:
        """Plan permitted next actions derived from Situation/Attention/registry.

        Fails closed on missing permission / scope. Commands whose required
        permission is absent, or whose availability is UNAVAILABLE / PARTIAL,
        are surfaced as non-executable NextActions (never silently executable).
        """
        ctx.require_permission("project.read")
        ctx.require_scope(project_scope)

        actions: List[NextAction] = []
        for command_id in COMMAND_IDS:
            definition = REGISTRY[command_id]
            # Permission gate (fail closed → not executable, transparent).
            missing = [p for p in definition.required_permissions if not ctx.has_permission(p)]
            if missing:
                actions.append(
                    NextAction(
                        command_id=command_id,
                        reason=f"not executable: missing permission(s) {sorted(missing)}",
                        execution_owner=definition.execution_owner,
                        availability=SourceAvailability.UNAVAILABLE,
                        human_gate=definition.human_gate,
                        result_authority=definition.result_authority,
                        fail_closed_reason=FailClosedReason.PERMISSION_GAP.value,
                    )
                )
                continue
            if definition.availability == SourceAvailability.UNAVAILABLE:
                actions.append(
                    NextAction(
                        command_id=command_id,
                        reason=f"not executable: {definition.fail_closed_reason.value}",
                        execution_owner=definition.execution_owner,
                        availability=SourceAvailability.UNAVAILABLE,
                        human_gate=definition.human_gate,
                        result_authority=definition.result_authority,
                        fail_closed_reason=(
                            definition.fail_closed_reason.value
                            if definition.fail_closed_reason
                            else None
                        ),
                    )
                )
                continue
            if definition.availability == CommandAvailability.PARTIAL:
                actions.append(
                    NextAction(
                        command_id=command_id,
                        reason=(
                            "registered but not executable: required sub-capability "
                            f"unavailable ({definition.fail_closed_reason.value})"
                        ),
                        execution_owner=definition.execution_owner,
                        availability=SourceAvailability.UNAVAILABLE,
                        human_gate=definition.human_gate,
                        result_authority=definition.result_authority,
                        fail_closed_reason=(
                            definition.fail_closed_reason.value
                            if definition.fail_closed_reason
                            else None
                        ),
                    )
                )
                continue
            # AVAILABLE and authorized → executable plan/reference (not execution).
            actions.append(
                NextAction(
                    command_id=command_id,
                    reason=definition.intent,
                    affected_reference=project_scope,
                    evidence=f"registry:{command_id}",
                    execution_owner=definition.execution_owner,
                    availability=SourceAvailability.AVAILABLE,
                    human_gate=definition.human_gate,
                    result_authority=definition.result_authority,
                )
            )
        return actions

    # -- Command resolution -------------------------------------------------
    def resolve_command(
        self,
        ctx: AccessContext,
        project_scope: str,
        command_id: str,
    ) -> CommandResolution:
        """Resolve a single command's authority boundaries without executing it.

        Fails closed on unknown command / version / missing scope. Unavailable
        and PARTIAL commands resolve as non-executable. Even when a command is
        executable, it remains REQUEST_ONLY / human-gated — the orchestrator
        provides no code path that performs Human Accept, final content
        mutation, or knowledge deposit.
        """
        definition = get_command(command_id)  # raises UNKNOWN_COMMAND / UNKNOWN_VERSION
        ctx.require_scope(project_scope)

        missing = [p for p in definition.required_permissions if not ctx.has_permission(p)]
        if missing:
            return CommandResolution(
                command_id=command_id,
                executable=False,
                availability=definition.availability,
                execution_owner=definition.execution_owner,
                side_effect=definition.side_effect,
                human_gate=definition.human_gate,
                result_authority=definition.result_authority,
                fail_closed_reason=FailClosedReason.PERMISSION_GAP.value,
            )
        if definition.availability in (
            CommandAvailability.UNAVAILABLE,
            CommandAvailability.PARTIAL,
        ):
            return CommandResolution(
                command_id=command_id,
                executable=False,
                availability=definition.availability,
                execution_owner=definition.execution_owner,
                side_effect=definition.side_effect,
                human_gate=definition.human_gate,
                result_authority=definition.result_authority,
                fail_closed_reason=(
                    definition.fail_closed_reason.value
                    if definition.fail_closed_reason
                    else None
                ),
            )
        return CommandResolution(
            command_id=command_id,
            executable=True,
            availability=definition.availability,
            execution_owner=definition.execution_owner,
            side_effect=definition.side_effect,
            human_gate=definition.human_gate,
            result_authority=definition.result_authority,
        )

    # -- Governed execution reference (no execution) ------------------------
    def build_execution_reference(
        self,
        ctx: AccessContext,
        project_scope: str,
        command_id: str,
    ) -> dict:
        """Build a governed execution *reference* for an advisory/external command.

        This returns a descriptor of the existing execution owner and the
        request-only boundary. It performs NO execution: no provider call, no
        WorkBuddy call, no DB write, no Human Accept, no final content mutation.
        006C-R later wires the actual governed execution through the existing
        Business AI / ExternalDispatch authorities.
        """
        resolution = self.resolve_command(ctx, project_scope, command_id)
        if not resolution.executable:
            raise FailClosedError(
                FailClosedReason(resolution.fail_closed_reason or "unknown"),
                f"cannot build execution reference for non-executable command: {command_id}",
            )
        return {
            "command_id": command_id,
            "execution_owner": resolution.execution_owner,
            "side_effect": resolution.side_effect.value,
            "human_gate": resolution.human_gate,
            "result_authority": resolution.result_authority,
            "executed": False,
            "note": (
                "reference only — actual governed execution is owned by the existing "
                "authority referenced above; Commander performs no execution here"
            ),
        }
