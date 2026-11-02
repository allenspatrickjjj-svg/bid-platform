"""TASK-AI-CORE-006B-R2 — Bid Commander application foundation tests.

Scope: the PURE application layer only (backend/commander). No FastAPI, no DB,
no provider SDK, no WorkBuddy, no MCP. These tests assert the frozen 13-command
contract, fail-closed authorization/scope, source-availability semantics, and
the Situation/Attention/Next-Action projections.

Run from the backend directory (pytest.ini picks up pythonpath = . tests):
    cd backend && python -m pytest tests/test_bid_commander.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

from commander import (
    AVAILABLE_COMMANDS,
    PARTIAL_COMMANDS,
    UNAVAILABLE_COMMANDS,
    COMMAND_IDS,
    CommanderOrchestrator,
    AccessContext,
    AttentionItem,
    AuthorizationError,
    CommandAvailability,
    FailClosedError,
    FailClosedReason,
    NextAction,
    SideEffectClass,
    SourceAvailability,
    SourceSnapshot,
    Situation,
)
from commander.ports import SourceProvider
from commander.registry import REGISTRY, get_command, validate_registry

# Frozen exact 13 command IDs (mirrors docs/architecture/TASK-AI-CORE-006B-R-CONTRACT.md).
FROZEN_IDS = (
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

HUMAN_FINAL_ACTIONS = {
    "analysis.confirm",
    "selection.confirm",
    "strategy.approve",
    "quote.lock",
    "bid_assembly.freeze",
    "review.accept",
    "knowledge.deposit",
}


# ---------------------------------------------------------------------------
# Test helper
# ---------------------------------------------------------------------------
class StubProvider:
    """A minimal SourceProvider for deterministic tests."""

    def __init__(self, dimension: str, snapshot: SourceSnapshot):
        self.dimension = dimension
        self._snapshot = snapshot

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        return self._snapshot


def _ctx(permissions=("project.read",), tenant="t1", project_tenant="t1", project="p1"):
    return AccessContext(
        tenant_id=tenant,
        project_tenant_id=project_tenant,
        project_id=project,
        permissions=frozenset(permissions),
    )


def _read_commander_source() -> str:
    pkg = Path(__file__).resolve().parent.parent / "commander"
    return "\n".join((pkg / f).read_text(encoding="utf-8") for f in sorted(pkg.glob("*.py")))


# ---------------------------------------------------------------------------
# A. Registry contains exactly 13 commands
# ---------------------------------------------------------------------------
def test_A_registry_has_exactly_13_commands():
    assert len(COMMAND_IDS) == 13
    assert len(REGISTRY) == 13
    validate_registry()


# ---------------------------------------------------------------------------
# B. All exact command IDs match the frozen contract
# ---------------------------------------------------------------------------
def test_B_all_ids_match_frozen_contract():
    assert set(COMMAND_IDS) == set(FROZEN_IDS)
    assert tuple(COMMAND_IDS) == FROZEN_IDS  # ordering CMD-01..CMD-13 preserved


# ---------------------------------------------------------------------------
# C. No duplicate command IDs
# ---------------------------------------------------------------------------
def test_C_no_duplicate_ids():
    assert len(set(COMMAND_IDS)) == len(COMMAND_IDS)


# ---------------------------------------------------------------------------
# D. Unknown command fails closed
# ---------------------------------------------------------------------------
def test_D_unknown_command_fails_closed():
    with pytest.raises(FailClosedError) as exc:
        get_command("commander.does-not-exist.v1")
    assert exc.value.reason == FailClosedReason.UNKNOWN_COMMAND


# ---------------------------------------------------------------------------
# E. Unknown version fails closed
# ---------------------------------------------------------------------------
def test_E_unknown_version_fails_closed():
    with pytest.raises(FailClosedError) as exc:
        get_command("commander.situation.inspect.v9")
    assert exc.value.reason == FailClosedReason.UNKNOWN_VERSION


# ---------------------------------------------------------------------------
# F/G/H/I. Availability classification frozen
# ---------------------------------------------------------------------------
def test_F_cmd06_is_partial():
    assert "inquiry.candidate.materialize.request.v1" in PARTIAL_COMMANDS
    d = get_command("inquiry.candidate.materialize.request.v1")
    assert d.availability == CommandAvailability.PARTIAL
    assert d.fail_closed_reason == FailClosedReason.SOURCE_CAPABILITY_UNAVAILABLE


def test_G_cmd07_is_unavailable():
    assert "automated-bid.observe.v1" in UNAVAILABLE_COMMANDS
    d = get_command("automated-bid.observe.v1")
    assert d.availability == CommandAvailability.UNAVAILABLE
    assert d.fail_closed_reason == FailClosedReason.NO_AUTOMATED_BID_RUNTIME


def test_H_cmd08_is_unavailable():
    d = get_command("automated-bid.retry.request.v1")
    assert d.availability == CommandAvailability.UNAVAILABLE
    assert d.fail_closed_reason == FailClosedReason.NO_GOVERNED_RETRY_OWNER


def test_I_cmd10_is_available_after_d18():
    """D-18 解冻：提醒权威已存在 → CMD-10 可用，且不再属 UNAVAILABLE 集合。"""
    assert "reminder.create.request.v1" in AVAILABLE_COMMANDS
    assert "reminder.create.request.v1" not in UNAVAILABLE_COMMANDS
    d = get_command("reminder.create.request.v1")
    assert d.availability == CommandAvailability.AVAILABLE
    # 解冻后不再挂「提醒能力不可用」的失败关闭原因
    assert d.fail_closed_reason is None
    # 必须指向真实提醒权威 + 最小授权（守 006B-R：不自建基础设施）
    assert "reminder_service" in d.execution_owner
    assert "reminder.write" in d.required_permissions


def test_I2_cmd10_permission_gate_fail_closed():
    """缺 reminder.write → 不可执行 + PERMISSION_GAP（不伪造可执行）。"""
    o = CommanderOrchestrator()
    # 仅有 project.read，缺 reminder.write
    ctx = _ctx(permissions=("project.read",))
    actions = o.plan_next_actions(ctx, "p1", o.build_situation(ctx, "p1"), [])
    by_id = {a.command_id: a for a in actions}
    assert by_id["reminder.create.request.v1"].availability == SourceAvailability.UNAVAILABLE
    assert by_id["reminder.create.request.v1"].fail_closed_reason == (
        FailClosedReason.PERMISSION_GAP.value)


def test_I3_cmd10_executable_when_authorized():
    """持 reminder.write → CMD-10 作为可执行计划/引用出现（非执行）。"""
    o = CommanderOrchestrator()
    ctx = _ctx(permissions=("project.read", "reminder.write"))
    actions = o.plan_next_actions(ctx, "p1", o.build_situation(ctx, "p1"), [])
    by_id = {a.command_id: a for a in actions}
    action = by_id["reminder.create.request.v1"]
    assert action.availability == SourceAvailability.AVAILABLE
    assert action.fail_closed_reason is None
    assert "reminder_service" in action.execution_owner


# ---------------------------------------------------------------------------
# J. Unavailable commands cannot execute/resolve as successful actions
# ---------------------------------------------------------------------------
def test_J_unavailable_cannot_resolve_executable():
    o = CommanderOrchestrator()
    ctx = _ctx()
    for cid in UNAVAILABLE_COMMANDS:
        res = o.resolve_command(ctx, "p1", cid)
        assert res.executable is False
        # no fake success reason
        assert res.fail_closed_reason in {
            FailClosedReason.NO_AUTOMATED_BID_RUNTIME.value,
            FailClosedReason.NO_GOVERNED_RETRY_OWNER.value,
            FailClosedReason.REMINDER_CAPABILITY_NOT_AVAILABLE.value,
        }
    # planning also surfaces them as non-executable
    actions = o.plan_next_actions(ctx, "p1", o.build_situation(ctx, "p1"), [])
    by_id = {a.command_id: a for a in actions}
    for cid in UNAVAILABLE_COMMANDS:
        assert by_id[cid].availability == SourceAvailability.UNAVAILABLE


# ---------------------------------------------------------------------------
# K. Missing permission fails closed
# ---------------------------------------------------------------------------
def test_K_missing_permission_fails_closed():
    # base operation requires project.read
    o = CommanderOrchestrator()
    no_read = AccessContext(tenant_id="t1", project_tenant_id="t1", project_id="p1",
                            permissions=frozenset())
    with pytest.raises(AuthorizationError):
        o.build_situation(no_read, "p1")
    # a command requiring a permission the actor lacks is not executable
    ctx_only_project = _ctx(permissions=("project.read",))  # lacks analysis.read
    actions = o.plan_next_actions(ctx_only_project, "p1", o.build_situation(ctx_only_project, "p1"), [])
    by_id = {a.command_id: a for a in actions}
    assert by_id["advisory.reanalyze.v1"].availability == SourceAvailability.UNAVAILABLE
    assert by_id["advisory.reanalyze.v1"].fail_closed_reason == FailClosedReason.PERMISSION_GAP.value


# ---------------------------------------------------------------------------
# L/M/N. Scope fail-closed at the application boundary
# ---------------------------------------------------------------------------
def test_L_missing_tenant_scope_fails_closed():
    o = CommanderOrchestrator()
    ctx = AccessContext(project_id="p1", permissions=frozenset({"project.read"}))
    with pytest.raises(AuthorizationError) as exc:
        o.build_situation(ctx, "p1")
    assert exc.value.args[0] == FailClosedReason.MISSING_TENANT_SCOPE.value


def test_M_missing_project_scope_fails_closed():
    o = CommanderOrchestrator()
    ctx = AccessContext(tenant_id="t1", project_tenant_id="t1",
                        permissions=frozenset({"project.read"}))
    with pytest.raises(AuthorizationError) as exc:
        o.build_situation(ctx, "p1")
    assert exc.value.args[0] == FailClosedReason.MISSING_PROJECT_SCOPE.value


def test_N_cross_tenant_and_cross_project_mismatch_fails_closed():
    o = CommanderOrchestrator()
    # cross-tenant: project owned by a different tenant than the actor
    ctx_x = AccessContext(tenant_id="t1", project_tenant_id="t2", project_id="p1",
                          permissions=frozenset({"project.read"}))
    with pytest.raises(AuthorizationError) as exc:
        o.build_situation(ctx_x, "p1")
    assert exc.value.args[0] == FailClosedReason.CROSS_TENANT_MISMATCH.value
    # cross-project: actor scoped to a different project than the request
    ctx_p = AccessContext(tenant_id="t1", project_tenant_id="t1", project_id="pX",
                          permissions=frozenset({"project.read"}))
    with pytest.raises(AuthorizationError) as exc2:
        o.build_situation(ctx_p, "p1")
    assert exc2.value.args[0] == FailClosedReason.CROSS_PROJECT_MISMATCH.value


# ---------------------------------------------------------------------------
# O/P/Q/R. Situation preserves AVAILABLE / EMPTY / DEGRADED / UNAVAILABLE
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "snap,expected",
    [
        (SourceSnapshot.available("tender_analysis", {"x": 1}), SourceAvailability.AVAILABLE),
        (SourceSnapshot.empty("tender_analysis"), SourceAvailability.EMPTY),
        (SourceSnapshot.degraded("tender_analysis", "source-not-wired"), SourceAvailability.DEGRADED),
        (SourceSnapshot.unavailable("tender_analysis", "no owner"), SourceAvailability.UNAVAILABLE),
    ],
)
def test_O_P_Q_R_situation_preserves_source_states(snap, expected):
    o = CommanderOrchestrator(providers={"tender_analysis": StubProvider("tender_analysis", snap)})
    sit = o.build_situation(_ctx(), "p1")
    assert sit.dimensions["tender_analysis"].availability == expected
    # unwired dimensions must be DEGRADED, never hidden
    assert sit.dimensions["project"].availability == SourceAvailability.DEGRADED


def test_no_wired_provider_is_degraded_not_ready():
    o = CommanderOrchestrator()
    sit = o.build_situation(_ctx(), "p1")
    for dim, snap in sit.dimensions.items():
        # never synthesize a green light
        assert "ready" not in dim and snap.availability != "ready"
        assert snap.availability in {
            SourceAvailability.AVAILABLE,
            SourceAvailability.EMPTY,
            SourceAvailability.DEGRADED,
            SourceAvailability.UNAVAILABLE,
        }


# ---------------------------------------------------------------------------
# S. Degraded/unavailable source is not converted to zero/complete/ready/no-risk
# ---------------------------------------------------------------------------
def test_S_degraded_not_converted_to_fake_ready():
    o = CommanderOrchestrator()
    sit = o.build_situation(_ctx(), "p1")  # all DEGRADED (no providers)
    for dim, snap in sit.dimensions.items():
        assert snap.availability != SourceAvailability.AVAILABLE
        assert snap.payload is None  # no fabricated payload
        # attention must retain the degraded availability, not a ready verdict
    att = o.derive_attention(sit)
    for item in att:
        assert item.source_availability in {
            SourceAvailability.DEGRADED,
            SourceAvailability.UNAVAILABLE,
        }


# ---------------------------------------------------------------------------
# T/U. Deadline / Milestone dimensions are represented
# ---------------------------------------------------------------------------
def test_T_deadline_dimension_represented():
    o = CommanderOrchestrator()
    sit = o.build_situation(_ctx(), "p1")
    assert "deadlines" in sit.dimensions
    # deadline sources are Project.deadline + Tender.bid_deadline (project/tender dims)
    assert "project" in sit.dimensions and "tender_analysis" in sit.dimensions


def test_U_milestone_dimension_represented():
    o = CommanderOrchestrator()
    sit = o.build_situation(_ctx(), "p1")
    assert "milestones" in sit.dimensions


# ---------------------------------------------------------------------------
# V. Attention retains provenance / evidence
# ---------------------------------------------------------------------------
def test_V_attention_retains_provenance():
    o = CommanderOrchestrator()
    sit = o.build_situation(_ctx(), "p1")
    att = o.derive_attention(sit)
    assert len(att) > 0
    for item in att:
        assert isinstance(item, AttentionItem)
        assert item.source and item.reason and item.evidence
        assert item.related_command_id is not None


# ---------------------------------------------------------------------------
# W/X/Y/Z. Next Action is typed and contains owner/gate/result-authority
# ---------------------------------------------------------------------------
def test_W_X_Y_Z_next_action_typed_fields():
    o = CommanderOrchestrator()
    ctx = _ctx()
    sit = o.build_situation(ctx, "p1")
    actions = o.plan_next_actions(ctx, "p1", sit, o.derive_attention(sit))
    assert len(actions) == 13
    for a in actions:
        assert isinstance(a, NextAction)
        assert a.command_id in COMMAND_IDS
    # executable advisory.external command must carry owner + human gate + result authority
    by_id = {a.command_id: a for a in actions}
    ext = by_id["external-execution.prepare.v1"]
    assert ext.execution_owner != "NONE"
    assert ext.human_gate == "external_dispatch"
    assert ext.result_authority == "ExternalDispatch"
    hrev = by_id["advisory.human-review.request.v1"]
    assert hrev.human_gate == "review.accept"
    assert hrev.result_authority == "review.accept (human)"


# ---------------------------------------------------------------------------
# AA. Human-final actions are not auto-executable
# ---------------------------------------------------------------------------
def test_AA_human_final_actions_not_in_registry_and_no_exec_method():
    for action in HUMAN_FINAL_ACTIONS:
        assert action not in COMMAND_IDS
    methods = [m for m in dir(CommanderOrchestrator) if not m.startswith("__")]
    forbidden_hints = {"accept", "finalize", "deposit", "lock", "freeze",
                       "confirm", "approve", "execute", "mutate", "write"}
    for hint in forbidden_hints:
        assert not any(hint in m for m in methods), f"forbidden method hint found: {hint}"


# ---------------------------------------------------------------------------
# AB/AC/AD. CMD-05/12/13 do not perform Human Accept / finalize content
# ---------------------------------------------------------------------------
def test_AB_cmd05_request_only_not_human_accept():
    o = CommanderOrchestrator()
    ctx = _ctx(permissions=("project.read",))
    res = o.resolve_command(ctx, "p1", "advisory.human-review.request.v1")
    assert res.executable is True
    assert res.side_effect == SideEffectClass.REQUEST_ONLY
    assert res.human_gate == "review.accept"
    ref = o.build_execution_reference(ctx, "p1", "advisory.human-review.request.v1")
    assert ref["executed"] is False
    assert ref["human_gate"] == "review.accept"


def test_AC_cmd12_request_only_not_finalize_proposal():
    o = CommanderOrchestrator()
    ctx = _ctx(permissions=("project.read", "solution.write"))
    res = o.resolve_command(ctx, "p1", "proposal.external-result-apply.request.v1")
    assert res.executable is True
    assert res.side_effect == SideEffectClass.REQUEST_ONLY
    assert res.result_authority == "review.accept (human)"
    ref = o.build_execution_reference(ctx, "p1", "proposal.external-result-apply.request.v1")
    assert ref["executed"] is False


def test_AD_cmd13_request_only_not_finalize_commercial():
    o = CommanderOrchestrator()
    ctx = _ctx(permissions=("project.read", "quote.write"))
    res = o.resolve_command(ctx, "p1", "commercial.external-result-apply.request.v1")
    assert res.executable is True
    assert res.side_effect == SideEffectClass.REQUEST_ONLY
    assert res.human_gate == "quote.lock"
    assert res.result_authority == "quote.lock/review (human)"


# ---------------------------------------------------------------------------
# AE/AF. No fake automated-bid / reminder behavior
# ---------------------------------------------------------------------------
def test_AE_no_fake_automated_bid_behavior():
    o = CommanderOrchestrator()
    ctx = _ctx()
    for cid in ("automated-bid.observe.v1", "automated-bid.retry.request.v1"):
        res = o.resolve_command(ctx, "p1", cid)
        assert res.executable is False
        assert res.execution_owner == "NONE"
    # they are not listed as available
    assert "automated-bid.observe.v1" not in AVAILABLE_COMMANDS
    assert "automated-bid.retry.request.v1" not in AVAILABLE_COMMANDS


def test_AF_no_fake_reminder_behavior():
    """D-18 解冻后仍守红线：Commander 绝不伪造提醒行为。

    - 未授权：不可执行 + PERMISSION_GAP（不是伪造成功）。
    - 已授权：可执行，但仅为指向**真实提醒权威**的计划/引用；Commander 侧
      不自建提醒基础设施、不直接创建提醒（守 006B-R 契约红线）。
    """
    o = CommanderOrchestrator()
    # 默认 ctx 仅 project.read，缺 reminder.write → 权限闸 fail closed
    res = o.resolve_command(_ctx(), "p1", "reminder.create.request.v1")
    assert res.executable is False
    assert res.fail_closed_reason == FailClosedReason.PERMISSION_GAP.value

    # 持 reminder.write → 可执行，但执行归属必须是真实提醒权威（非 Commander 自建）
    ok = o.resolve_command(_ctx(permissions=("project.read", "reminder.write")),
                           "p1", "reminder.create.request.v1")
    assert ok.executable is True
    assert "reminder_service" in (ok.execution_owner or "")
    assert "reminder.create.request.v1" in AVAILABLE_COMMANDS


# ---------------------------------------------------------------------------
# AG. Registry definitions cannot be supplied/replaced by client input
# ---------------------------------------------------------------------------
def test_AG_registry_not_client_mutable():
    # No public mutation API exists.
    assert not hasattr(__import__("commander"), "add_command")
    assert not hasattr(__import__("commander.registry"), "register_command")
    assert not hasattr(__import__("commander.registry"), "set_registry")
    # The registry is a module constant; get_command reads it (no loader).
    before = get_command("commander.situation.inspect.v1")
    # re-reading returns the same frozen object
    assert get_command("commander.situation.inspect.v1") is before


# ---------------------------------------------------------------------------
# AH. Application foundation requires server-resolved authorization context
# ---------------------------------------------------------------------------
def test_AH_requires_server_resolved_context():
    o = CommanderOrchestrator()
    # None context must fail closed
    with pytest.raises((AuthorizationError, AttributeError, TypeError)):
        o.build_situation(None, "p1")  # type: ignore[arg-type]
    # context without tenant/project must fail closed (L/M covered above too)
    empty = AccessContext(permissions=frozenset())
    with pytest.raises(AuthorizationError):
        o.build_situation(empty, "p1")


# ---------------------------------------------------------------------------
# AI/AJ. Static architecture checks — no FastAPI route / no DB persistence
# ---------------------------------------------------------------------------
def test_AI_no_public_fastapi_commander_route():
    src = _read_commander_source().lower()
    # code-level FastAPI usage tokens (docstrings/comments avoid these shapes)
    for token in ("from fastapi", "apirouter", "fastapi(", "include_router"):
        assert token not in src, f"forbidden FastAPI token present: {token}"


def test_AJ_no_database_persistence():
    src = _read_commander_source().lower()
    for token in ("import sqlalchemy", "from sqlalchemy", "create_engine",
                  "sessionmaker", "sessionlocal", "alembic", ".add(",
                  "commit(", "bulk_save", "bulk_", "migrate("):
        assert token not in src, f"forbidden DB/persistence token present: {token}"
