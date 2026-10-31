"""Tool Composition Executor (Phase C-5.3, D-11) — multi-tool orchestrated
execution on top of the single-tool executor.

A composition is an ordered list of tool invocations executed sequentially
through :class:`~mcp_runtime.executor.ToolExecutor` — every step keeps the
full gate chain established by C-5.1/C-5.2 (per-tool permission check →
idempotency → tool definition resolution → dependency availability gate →
parameter validation → version resolution → execution logging). No second
execution path is introduced.

Fail-closed invariants:

- Step order must be a linear extension of the declared dependency graph
  restricted to the composition's tools (a tool's in-composition
  dependency must run in an earlier step). Violations abort before any
  execution (``CompositionOrderViolation`` → 409).
- Static (non-``$ref``) parameters are pre-validated before any execution;
  ``$ref`` parameters are resolved against earlier steps' results at step
  time and an unresolvable reference fails that step (composition aborts).
- First failure aborts the composition; remaining steps are not executed.
- Per-step execution ids are derived deterministically from the
  composition execution id, so replaying a composition returns cached step
  outcomes (``from_cache``) without re-executing. A composition whose
  cached outcome contains a failed step is terminal — replay returns the
  cached failure and never resurrects a failed composition.
- Reusing an execution id with a different step shape is refused
  (``CompositionReuseConflict`` → 409).

Audit trail: per-step ``mcp_executions`` rows are the canonical audit
record (no parallel composition table — D-09 canonical ruling); the
composition run is correlated by the ``comp-<uuid>:`` execution id prefix.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from .models import MCPExecution
from .tools import ToolExecutionError


# ----------------------------------------------------------------------
# Errors (each carries the HTTP status the router maps it to)
# ----------------------------------------------------------------------

class CompositionError(Exception):
    """Base composition error."""

    status_code = 400


class CompositionValidationError(CompositionError):
    """Structural / static-parameter validation failure (400)."""

    status_code = 400


class CompositionToolNotFound(CompositionError):
    """A step tool is not registered/enabled for the tenant (404)."""

    status_code = 404


class CompositionOrderViolation(CompositionError):
    """Step order violates the declared dependency graph (409)."""

    status_code = 409


class CompositionReuseConflict(CompositionError):
    """Execution id reused with a different step shape (409)."""

    status_code = 409


class _UnresolvableRefError(CompositionValidationError):
    """Internal: a ``$ref`` could not be resolved against prior results.

    Never reaches the router — the executor loop records it as a failed
    step and aborts the composition.
    """


# Correlation prefix for auto-generated composition execution ids. The
# read-back surface queries ``mcp_executions`` by ``<id>:%`` prefix.
_COMPOSITION_ID_PREFIX = "comp-"

_REF_KEY = "$ref"


def _new_composition_id() -> str:
    return f"{_COMPOSITION_ID_PREFIX}{uuid4()}"


def _is_ref(value: Any) -> bool:
    """Whether a parameter value is a pure reference object."""
    return isinstance(value, dict) and set(value.keys()) == {_REF_KEY}


class CompositionExecutor:
    """Execute ordered multi-tool compositions (C-5.3, D-11)."""

    def __init__(self, db: Session, auth):
        self._db = db
        self._auth = auth
        # Delayed import: executor imports registry/tools at module load;
        # importing it here keeps the package import graph unchanged.
        from .executor import ToolExecutor
        from .registry import ToolRegistry

        self._executor = ToolExecutor(db, auth)
        self._registry = ToolRegistry(db, auth.tenant_id)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def execute_composition(
        self,
        steps: List[Dict[str, Any]],
        execution_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute a composition; returns a per-step report.

        ``steps`` items: ``{"tool": <name>, "params": {<...>}}`` where a
        param value may be ``{"$ref": "<tool>.<dotted.path>"}`` addressing
        an earlier step's result.

        Raises the typed :class:`CompositionError` subclasses for
        pre-execution failures (mapped to HTTP by the router). Runtime
        step failures are reported inside the returned summary
        (``success=False``, ``aborted_at=<index>``).
        """
        validated = self._validate(steps)
        comp_id = execution_id or _new_composition_id()

        prior = self._load_prior_steps(comp_id)
        self._check_reuse_conflict(comp_id, validated, prior)
        if prior:
            return self._replay(comp_id, validated, prior)

        outcomes, aborted_at, error = self._run_steps(comp_id, validated)
        return self._build_summary(
            comp_id, outcomes, aborted_at=aborted_at, error=error, replayed=False
        )

    def load_composition(self, execution_id: str) -> Optional[Dict[str, Any]]:
        """Reconstruct a composition's step coordinates from audit rows.

        Returns ``None`` when no steps exist for this id in the calling
        tenant (read-back 404 without leaking cross-tenant existence).
        Step bodies are coordinates only (no result payloads) — same
        discipline as the per-tool audit endpoint.
        """
        prior = self._load_prior_steps(execution_id)
        if not prior:
            return None
        return self._build_summary(
            execution_id, prior,
            aborted_at=next(
                (i for i, p in enumerate(prior) if not p["success"]), None
            ),
            error=None,
            replayed=True,
        )

    # ------------------------------------------------------------------
    # Validation (pre-execution, fail closed)
    # ------------------------------------------------------------------

    def _validate(self, steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not steps:
            raise CompositionValidationError(
                "composition requires at least one step"
            )

        seen: set = set()
        for i, step in enumerate(steps):
            tool = step.get("tool") if isinstance(step, dict) else None
            if not isinstance(tool, str) or not tool.strip():
                raise CompositionValidationError(
                    f"step {i}: 'tool' must be a non-empty string"
                )
            if tool in seen:
                raise CompositionValidationError(
                    f"duplicate tool '{tool}' at step {i}: composition steps "
                    "address results by tool name, names must be unique"
                )
            seen.add(tool)
            params = step.get("params", {})
            if not isinstance(params, dict):
                raise CompositionValidationError(
                    f"step {i} ('{tool}'): 'params' must be an object"
                )

        positions: Dict[str, int] = {}
        for i, step in enumerate(steps):
            tool = step["tool"]
            if self._registry.get_tool(tool) is None:
                raise CompositionToolNotFound(
                    f"Tool '{tool}' not registered or disabled for this tenant"
                )
            positions[tool] = i

        # Order must be a linear extension of the declared dependency
        # graph restricted to the composition's tools. Checking every
        # direct edge is complete: a violation exists iff some edge
        # u -> v has pos(u) < pos(v).
        for i, step in enumerate(steps):
            tool = step["tool"]
            for edge in self._registry.list_dependencies(tool):
                dep_name = edge.depends_on_tool.tool_name
                dep_pos = positions.get(dep_name)
                if dep_pos is not None and dep_pos >= i:
                    raise CompositionOrderViolation(
                        f"Composition order violates declared dependency: "
                        f"'{tool}' (step {i}) depends on '{dep_name}' "
                        f"(step {dep_pos}) — the dependency must run earlier"
                    )

        # Static parameter pre-validation (before ANY execution). Refs
        # are excluded and `required` relaxed: a required key may be
        # supplied by a $ref, so required-ness is validated authoritatively
        # by the executor after resolution. Type mismatches and unknown
        # properties on static values are still caught here.
        for i, step in enumerate(steps):
            try:
                tool_def = self._executor.resolve_tool_definition(step["tool"])
            except ToolExecutionError as e:
                # DB-registered but no executable definition for this
                # tenant (e.g. Phase C-1 placeholder gap) — fail closed
                # before any execution instead of leaking a 500.
                raise CompositionValidationError(
                    f"step {i} ('{step['tool']}'): tool has no executable "
                    f"definition for this tenant ({e})"
                ) from e
            static_params = {
                k: v for k, v in step["params"].items() if not _is_ref(v)
            }
            schema = dict(tool_def.parameters)
            schema["required"] = []
            try:
                tool_def.validate_parameters(static_params, schema=schema)
            except Exception as e:
                raise CompositionValidationError(
                    f"step for '{step['tool']}': {e}"
                ) from e

        return steps

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------

    def _run_steps(self, comp_id: str, validated: List[Dict[str, Any]]):
        outcomes: List[Dict[str, Any]] = []
        step_results: Dict[str, Any] = {}

        for i, step in enumerate(validated):
            tool = step["tool"]
            step_exec_id = f"{comp_id}:{i}:{tool}"

            try:
                params = self._resolve_params(step["params"], step_results)
            except _UnresolvableRefError as e:
                outcomes.append(self._fresh_outcome(
                    tool, step_exec_id, success=False, error=str(e)))
                return outcomes, i, (
                    f"step {i} ('{tool}') aborted: {e}"
                )

            try:
                result = self._executor.execute_tool(
                    tool_name=tool,
                    params=params,
                    execution_id=step_exec_id,
                )
            except Exception as e:
                # e.g. MCPAuthError from the per-tool permission check —
                # fail closed: the composition aborts, error reported.
                outcomes.append(self._fresh_outcome(
                    tool, step_exec_id, success=False, error=str(e)))
                return outcomes, i, f"step {i} ('{tool}') failed: {e}"

            if not result.get("success"):
                outcomes.append(self._fresh_outcome(
                    tool, step_exec_id, success=False,
                    error=result.get("error"), result=None))
                return outcomes, i, (
                    f"step {i} ('{tool}') failed: {result.get('error')}"
                )

            outcomes.append(self._fresh_outcome(
                tool, step_exec_id, success=True, result=result.get("result")))
            # $ref root is the tool's RESULT payload (D-11: "<tool>.<点分
            # 路径>" navigates the earlier step's result), not the
            # execution envelope — so refs read naturally
            # ("<tool>.<result key>[.<nested>]").
            step_results[tool] = result.get("result")

        return outcomes, None, None

    def _resolve_params(self, params: Dict[str, Any],
                        step_results: Dict[str, Any]) -> Dict[str, Any]:
        return {k: self._resolve_value(v, step_results)
                for k, v in params.items()}

    def _resolve_value(self, value: Any, step_results: Dict[str, Any]) -> Any:
        if _is_ref(value):
            return self._resolve_ref(value[_REF_KEY], step_results)
        if isinstance(value, dict):
            return {k: self._resolve_value(v, step_results)
                    for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve_value(v, step_results) for v in value]
        return value

    def _resolve_ref(self, ref: Any, step_results: Dict[str, Any]) -> Any:
        if not isinstance(ref, str) or not ref.strip():
            raise _UnresolvableRefError(
                f"$ref must be a non-empty string, got {ref!r}"
            )
        segments = ref.split(".")
        tool = segments[0]
        if tool not in step_results:
            raise _UnresolvableRefError(
                f"$ref '{ref}': no successful earlier step for tool '{tool}'"
            )
        current: Any = step_results[tool]
        for seg in segments[1:]:
            if isinstance(current, dict):
                if seg not in current:
                    raise _UnresolvableRefGuard(ref, seg, current)
                current = current[seg]
            elif isinstance(current, list):
                if not seg.lstrip("-").isdigit() or int(seg) >= len(current):
                    raise _UnresolvableRefGuard(ref, seg, current)
                current = current[int(seg)]
            else:
                raise _UnresolvableRefGuard(ref, seg, current)
        return current

    # ------------------------------------------------------------------
    # Replay / persistence helpers
    # ------------------------------------------------------------------

    def _load_prior_steps(self, comp_id: str) -> List[Dict[str, Any]]:
        rows = (
            self._db.query(MCPExecution)
            .filter(
                MCPExecution.tenant_id == self._auth.tenant_id,
                MCPExecution.execution_id.like(f"{comp_id}:%"),
            )
            .order_by(MCPExecution.id.asc())
            .all()
        )
        return [self._row_to_outcome(r) for r in rows]

    def _row_to_outcome(self, row: MCPExecution) -> Dict[str, Any]:
        return {
            "tool": row.tool_name,
            "execution_id": row.execution_id,
            "status": row.status,
            "success": bool(row.success),
            "result": None,
            "result_summary": row.result_summary,
            "tool_version": row.tool_version,
            "error": row.error_message,
            "from_cache": True,
        }

    def _fresh_outcome(self, tool: str, step_exec_id: str, *,
                       success: bool, result: Any = None,
                       error: Optional[str] = None) -> Dict[str, Any]:
        return {
            "tool": tool,
            "execution_id": step_exec_id,
            "status": "success" if success else "failed",
            "success": success,
            "result": result,
            "result_summary": str(result)[:500] if success else None,
            "tool_version": None,
            "error": error,
            "from_cache": False,
        }

    def _check_reuse_conflict(self, comp_id: str,
                              validated: List[Dict[str, Any]],
                              prior: List[Dict[str, Any]]) -> None:
        """Refuse execution-id reuse with a different step shape.

        Prior rows must be exactly the derived prefix of the requested
        steps (same indexes and tool names); anything else is a conflict
        (fail closed — never silently mix two compositions).
        """
        for i, outcome in enumerate(prior):
            expected = f"{comp_id}:{i}:{validated[i]['tool']}" \
                if i < len(validated) else None
            if outcome["execution_id"] != expected:
                raise CompositionReuseConflict(
                    f"execution_id '{comp_id}' was already used for a "
                    "different composition shape"
                )

    def _replay(self, comp_id: str, validated: List[Dict[str, Any]],
                prior: List[Dict[str, Any]]) -> Dict[str, Any]:
        failed_idx = next(
            (i for i, p in enumerate(prior) if not p["success"]), None
        )
        if failed_idx is not None:
            return self._build_summary(
                comp_id, prior, aborted_at=failed_idx,
                error=(
                    f"replayed: cached failure at step {failed_idx} "
                    f"('{prior[failed_idx]['tool']}') — a failed composition "
                    "is terminal and is never resurrected"
                ),
                replayed=True,
            )
        if len(prior) < len(validated):
            return self._build_summary(
                comp_id, prior, aborted_at=len(prior),
                error=(
                    "replayed: interrupted composition — cached partial "
                    "outcome returned; retry with a fresh execution_id"
                ),
                replayed=True,
            )
        return self._build_summary(
            comp_id, prior, aborted_at=None, error=None, replayed=True
        )

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------

    def _build_summary(self, comp_id: str, outcomes: List[Dict[str, Any]], *,
                       aborted_at: Optional[int],
                       error: Optional[str],
                       replayed: bool) -> Dict[str, Any]:
        success = aborted_at is None and bool(outcomes) and all(
            o["success"] for o in outcomes
        )
        return {
            "execution_id": comp_id,
            "success": success,
            "steps": outcomes,
            "total": len(outcomes),
            "aborted_at": aborted_at,
            "error": error,
            "replayed": replayed,
        }


class _UnresolvableRefGuard(_UnresolvableRefError):
    """Unresolvable ``$ref`` segment (missing key / bad index / scalar)."""

    def __init__(self, ref: str, segment: str, current: Any):
        super().__init__(
            f"$ref '{ref}': cannot resolve segment '{segment}' in "
            f"{type(current).__name__} value"
        )
