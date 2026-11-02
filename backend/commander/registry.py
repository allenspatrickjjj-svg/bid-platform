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
        intent="读取并呈现本项目在各权威域的作战态势（只读）。",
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
        intent="根据作战态势与各权威域状态，推导本项目需关注的事项。",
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
        intent="依据作战态势、关注事项、权限与项目阶段，推导当前允许执行的下一步操作。",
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
        intent="通过平台既有 AI 任务体系，请求一次受治理的分析建议（需人工确认）。",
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
        intent="将疑点转交既有的人工评审流程处理（不等于最终确认）。",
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
        intent="通过既有问询流程，将候选疑点正式立项为问询事项。",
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
        intent="查看既有自动执行/协作任务的当前状态（仅查看）。",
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
        intent="通过既有受治理的执行方发起重试（不新建第二执行引擎）。",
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
        intent="查看既有流程与项目阶段状态（仅查看）。",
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
        # D-18（2026-11-02）：冻结前提失效后解冻。原冻结理由「全局检索 reminder
        # 零命中」已不成立——Phase 38 起 canonical 提醒权威存在且受治理（模型 /
        # 服务 / API / 权限点齐全）。契约目的句本身即条件式：「经现有
        # reminder/notification 权威（**若存在**）请求创建提醒」。
        intent="通过既有提醒权威（里程碑提醒）请求创建提醒。",
        execution_owner=(
            "reminder (models.Reminder + reminder_service.py "
            "+ routers/milestones.py POST /api/reminders)"
        ),
        # 最小授权：创建提醒须 reminder.write（与既有 HTTP 端点同一权限点）。
        required_permissions=frozenset({"reminder.write"}),
        availability=CommandAvailability.AVAILABLE,
        # 经既有权威发起请求，对齐同族 external-execution.prepare.v1 /
        # advisory.reanalyze.v1 的形态；Commander 侧不自建执行器（守 006B-R 红线）。
        side_effect=SideEffectClass.REQUEST_ONLY,
        human_gate=None,
        result_authority="Reminder",
        fail_closed_reason=None,
    ),
    CommandDefinition(
        command_id="external-execution.prepare.v1",
        command_type=CommandType.ORCHESTRATION,
        intent="通过既有外部派发控制面，准备一次受治理的外部执行。",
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
        intent="申请将外部执行结果回填到方案/技术方案流程（仅为申请，需人工确认）。",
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
        intent="申请将外部执行结果回填到商务/定价报价流程（仅为申请，需人工确认）。",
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
