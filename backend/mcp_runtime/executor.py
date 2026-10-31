"""Tool Executor (Phase C-1) — execute MCP tools with lifecycle management.



Responsible for:

- Tool execution flow (validate → auth → execute → log)

- Tenant isolation enforcement

- Idempotency (by execution_id)

- Execution state tracking

- Error handling and logging

"""

from __future__ import annotations
from time_utils import utcnow



import datetime

from typing import Any, Dict, List, Optional

from uuid import uuid4

from sqlalchemy.orm import Session



from .models import MCPExecution

from mcp_tools import MCPAuthContext as ExternalMCPAuthContext, MCPAuthError



# Delayed imports to resolve circular dependencies

from .registry import ToolRegistry

from .tools import ToolDefinition, ToolExecutionError, ToolDependencyError, PREDEFINED_TOOLS





# Alias for consistency with external import

MCPAuthContext = ExternalMCPAuthContext


# C-5.1 (D-09): implicit baseline version for tools without explicit
# version rows — same baseline assigned by migration 143001 backfill.
_BASELINE_TOOL_VERSION = "1.0.0"


class ToolExecutor:

    """Tool Executor — manages tool execution lifecycle.

    

    Enforces:

    1. Tenant isolation

    2. Authentication/authorization

    3. Idempotency (no duplicate execution)

    4. Execution logging

    5. Error handling

    """

    

    def __init__(self, db: Session, auth: MCPAuthContext):

        self._db = db

        self._auth = auth

        self._registry = ToolRegistry(db, auth.tenant_id)

    

    def execute_tool(

        self,

        tool_name: str,

        params: Dict[str, Any],

        execution_id: Optional[str] = None,

    ) -> Dict[str, Any]:

        """Execute an MCP tool with full lifecycle management.

        

        Args:

            tool_name: Name of tool to execute

            params: Input parameters for the tool

            execution_id: Optional idempotency key (generated if not provided)

        

        Returns:

            Formatted result with status and data

        

        Raises:

            ToolExecutionError: If execution fails at any stage

            MCPAuthError: If authentication/authorization fails

        """

        # 1. Auth & Permission Check (from backend/mcp_tools.py MCPAuthContext)

        # C-5.1 (D-09 repair-and-mount): MCPAuthContext is a dataclass;
        # the historical `self._auth._authorize()` call referenced a method
        # that only ever existed on MCPTools -> AttributeError at runtime
        # (the execute path was unreachable while the router stayed
        # unmounted). Equivalent explicit tenant_id check, fail closed.
        if not self._auth or not self._auth.tenant_id:
            raise MCPAuthError("缺少认证上下文（tenant_id）")

        self._check_permission(tool_name)

        

        # 2. Idempotency Check

        exec_id = execution_id or str(uuid4())

        existing = self._db.query(MCPExecution).filter(

            MCPExecution.tenant_id == self._auth.tenant_id,

            MCPExecution.execution_id == exec_id,

        ).first()

        if existing:

            # Return existing result without re-executing (idempotent)

            return self._format_existing_execution(existing)

        

        # 3. Get Tool Definition

        tool_def = self._get_tool_definition(tool_name)

        # 3.5 Dependency availability gate (C-5.2, D-10): the transitive
        # dependency closure must be fully registered + enabled; any
        # missing/disabled dependency makes the tool non-executable
        # (fail closed). Placed after idempotency (a previously
        # successful execution replays untouched) and after tool
        # definition resolution, before parameter validation (structural
        # precondition first). The closure walk itself is cycle-safe.
        unavailable = self._registry.check_dependencies_available(tool_name)
        if unavailable:
            return self._log_failed_execution(
                exec_id, tool_name,
                f"Tool dependencies unavailable: {', '.join(unavailable)}",
                error_cls=ToolDependencyError,
            )

        

        # 4. Parameter Validation

        try:

            tool_def.validate_parameters(params)

        except Exception as e:

            return self._log_failed_execution(exec_id, tool_name, str(e))

        

        # 5. Resolve tool version (C-5.1 audit: record the version used)

        tool_version = self._resolve_tool_version(tool_name)

        # 6. Create Execution Record (STARTED)

        execution = self._create_execution_record(exec_id, tool_name, tool_version)

        

        try:

            # 6. Execute Tool

            result = tool_def.execute(params, self._auth)

            

            # 7. Complete Execution (SUCCESS)

            execution = self._complete_execution(execution, result)

            return self._format_result(result, success=True, execution_id=exec_id)

        

        except Exception as e:

            # 8. Handle Failure (FAILED)

            execution = self._fail_execution(execution, e)

            return self._format_result(None, success=False, execution_id=exec_id, error=str(e))

    

    def _check_permission(self, tool_name: str) -> None:

        """Check if caller has permission to execute the tool.

        

        Args:

            tool_name: Tool being executed

        

        Raises:

            MCPAuthError: If permission denied

        """

        # Get tool definition to get required permission

        tool = self._registry.get_tool(tool_name)

        if not tool:

            raise ToolExecutionError(f"Tool '{tool_name}' not found or disabled")

        

        # C-5.8 (D-17): version-level permission wins over the tool-level
        # code. Resolve against the same latest non-deprecated version row
        # that _resolve_tool_version records on this execution, so the
        # checked permission and the audited version share one coordinate.
        required = self._registry.effective_permission(
            tool, self._registry.get_latest_version(tool_name))

        # Use existing permission check from mcp_tools

        if self._auth.user_id is not None:

            from rbac import has_permission

            if not has_permission(self._db, self._auth.tenant_id, self._auth.user_id, required):

                raise MCPAuthError(f"Permission denied: need '{required}' to execute {tool_name}")

    

    def _get_tool_definition(self, tool_name: str) -> ToolDefinition:

        """Get tool definition from registry or predefined tools.

        

        Args:

            tool_name: Tool name

        

        Returns:

            ToolDefinition instance

        

        Raises:

            ToolExecutionError: If tool not found

        """

        # First check database registry

        db_tool = self._registry.get_tool(tool_name)

        if db_tool:

            # Instantiate tool from database definition (Phase C-1: uses predefined)

            if tool_name in PREDEFINED_TOOLS:

                return PREDEFINED_TOOLS[tool_name]()

        

        # Fallback to predefined tools (for Phase C-1)

        if tool_name in PREDEFINED_TOOLS:

            return PREDEFINED_TOOLS[tool_name]()

        

        raise ToolExecutionError(f"Tool '{tool_name}' not found")

    

    def resolve_tool_definition(self, tool_name: str) -> ToolDefinition:
        """Public tool-definition resolution (C-5.3 composition pre-validation).

        Thin wrapper over :meth:`_get_tool_definition` so cross-module
        callers (the composition executor) never reach into the private
        lookup. Same contract: raises ``ToolExecutionError`` when the tool
        cannot be resolved for this tenant.
        """
        return self._get_tool_definition(tool_name)

    def _resolve_tool_version(self, tool_name: str) -> str:

        """Resolve the tool version to record for an execution (C-5.1).



        Latest non-deprecated version row if present; otherwise the implicit

        baseline 1.0.0 (same baseline migration 143001 backfilled for

        pre-C-5.1 tools).

        """

        version_row = self._registry.get_latest_version(tool_name)

        return version_row.version if version_row else _BASELINE_TOOL_VERSION



    def _create_execution_record(self, execution_id: str, tool_name: str,

                                  tool_version: Optional[str] = None) -> MCPExecution:

        """Create a new execution record in database."""

        execution = MCPExecution(

            tenant_id=self._auth.tenant_id,

            execution_id=execution_id,

            tool_name=tool_name,

            status="running",

            started_at=utcnow(),

            tool_version=tool_version,

        )

        self._db.add(execution)

        self._db.commit()

        self._db.refresh(execution)

        return execution

    

    def _complete_execution(self, execution: MCPExecution, result: Any) -> MCPExecution:

        """Mark execution as completed with result."""

        execution.status = "success"

        execution.completed_at = utcnow()

        execution.duration_ms = self._calculate_duration(execution.started_at, execution.completed_at)

        execution.result_summary = str(result)[:500]  # Truncate for storage

        execution.success = True

        execution.token_count = self._extract_token_count(result)

        self._db.commit()

        self._db.refresh(execution)

        return execution

    

    def _fail_execution(self, execution: MCPExecution, error: Exception) -> MCPExecution:

        """Mark execution as failed with error details."""

        execution.status = "failed"

        execution.completed_at = utcnow()

        execution.duration_ms = self._calculate_duration(execution.started_at, execution.completed_at)

        execution.error_code = type(error).__name__

        execution.error_message = str(error)[:1000]  # Truncate error

        execution.success = False

        self._db.commit()

        self._db.refresh(execution)

        return execution

    

    def _log_failed_execution(self, execution_id: str, tool_name: str, error_message: str,
                              error_cls=ToolExecutionError) -> Dict[str, Any]:

        """Log a pre-execution failure (parameter validation / dependency gate).

        ``error_cls`` selects the recorded ``error_code`` (exception class
        name) so audit rows stay distinguishable — e.g. C-5.2 dependency
        gate failures record ``ToolDependencyError`` instead of the
        generic ``ToolExecutionError``.
        """

        # Create and fail execution record

        execution = self._create_execution_record(

            execution_id, tool_name, self._resolve_tool_version(tool_name))

        execution = self._fail_execution(execution, error_cls(error_message))

        # Return formatted error

        return self._format_result(None, success=False, execution_id=execution_id, error=error_message)

    

    def _extract_token_count(self, result: Any) -> Optional[int]:

        """Pass through tool-reported token usage (C-5.1 audit).



        Only records an integer token_count when the tool result explicitly

        reports one; otherwise NULL (no fabrication of usage numbers).

        """

        if isinstance(result, dict):

            value = result.get("token_count")

            if isinstance(value, int) and not isinstance(value, bool):

                return value

        return None



    def list_executions(self, tool_name: str, limit: int = 50) -> List[MCPExecution]:
        """Execution audit trail for a tool (C-5.1), newest first.

        Tenant-scoped: only the calling tenant's executions for this tool.
        Returns rows only — response formatting (coordinates/
        statistics, no result/error bodies) is the router's job.
        """
        return (
            self._db.query(MCPExecution)
            .filter(
                MCPExecution.tenant_id == self._auth.tenant_id,
                MCPExecution.tool_name == tool_name,
            )
            .order_by(MCPExecution.id.desc())
            .limit(limit)
            .all()
        )

    def _format_existing_execution(self, execution: MCPExecution) -> Dict[str, Any]:

        """Format existing execution result (idempotent return)."""

        return {

            "execution_id": execution.execution_id,

            "tool_name": execution.tool_name,

            "status": execution.status,

            "started_at": execution.started_at.isoformat() if execution.started_at else None,

            "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,

            "duration_ms": execution.duration_ms,

            "result_summary": execution.result_summary,

            "tool_version": execution.tool_version,

            "success": execution.success,

            "from_cache": True,  # Mark as cached/existing

        }

    

    def _format_result(self, result: Any, success: bool, execution_id: str, error: str = None) -> Dict[str, Any]:

        """Format execution result for API response."""

        return {

            "execution_id": execution_id,

            "success": success,

            "tool_name": getattr(result, "name", None) if success else None,

            "result": result if success else None,

            "error": error if not success else None,

        }

    

    def _calculate_duration(self, start: datetime.datetime, end: datetime.datetime) -> int:

        """Calculate execution duration in milliseconds."""

        if not start or not end:

            return None

        delta = end - start

        return int(delta.total_seconds() * 1000)
