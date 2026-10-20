"""Tool Executor (Phase C-1) — execute MCP tools with lifecycle management.



Responsible for:

- Tool execution flow (validate → auth → execute → log)

- Tenant isolation enforcement

- Idempotency (by execution_id)

- Execution state tracking

- Error handling and logging

"""

from __future__ import annotations



import datetime

from typing import Any, Dict, Optional

from uuid import uuid4

from sqlalchemy.orm import Session



from .models import MCPExecution

from mcp_tools import MCPAuthContext as ExternalMCPAuthContext



# Delayed imports to resolve circular dependencies

from .registry import ToolRegistry

from .tools import ToolDefinition, ToolExecutionError, PREDEFINED_TOOLS





# Alias for consistency with external import

MCPAuthContext = ExternalMCPAuthContext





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

        self._auth._authorize()  # Ensure tenant_id exists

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

        

        # 4. Parameter Validation

        try:

            tool_def.validate_parameters(params)

        except Exception as e:

            return self._log_failed_execution(exec_id, tool_name, str(e))

        

        # 5. Create Execution Record (STARTED)

        execution = self._create_execution_record(exec_id, tool_name)

        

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

        from mcp_tools import MCPAuthError

        # Get tool definition to get required permission

        tool = self._registry.get_tool(tool_name)

        if not tool:

            raise ToolExecutionError(f"Tool '{tool_name}' not found or disabled")

        

        # Use existing permission check from mcp_tools

        if self._auth.user_id is not None:

            from rbac import has_permission

            if not has_permission(self._db, self._auth.tenant_id, self._auth.user_id, tool.permission_required):

                raise MCPAuthError(f"Permission denied: need '{tool.permission_required}' to execute {tool_name}")

    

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

    

    def _create_execution_record(self, execution_id: str, tool_name: str) -> MCPExecution:

        """Create a new execution record in database."""

        execution = MCPExecution(

            tenant_id=self._auth.tenant_id,

            execution_id=execution_id,

            tool_name=tool_name,

            status="running",

            started_at=datetime.datetime.utcnow(),

        )

        self._db.add(execution)

        self._db.commit()

        self._db.refresh(execution)

        return execution

    

    def _complete_execution(self, execution: MCPExecution, result: Any) -> MCPExecution:

        """Mark execution as completed with result."""

        execution.status = "success"

        execution.completed_at = datetime.datetime.utcnow()

        execution.duration_ms = self._calculate_duration(execution.started_at, execution.completed_at)

        execution.result_summary = str(result)[:500]  # Truncate for storage

        self._db.commit()

        self._db.refresh(execution)

        return execution

    

    def _fail_execution(self, execution: MCPExecution, error: Exception) -> MCPExecution:

        """Mark execution as failed with error details."""

        execution.status = "failed"

        execution.completed_at = datetime.datetime.utcnow()

        execution.duration_ms = self._calculate_duration(execution.started_at, execution.completed_at)

        execution.error_code = type(error).__name__

        execution.error_message = str(error)[:1000]  # Truncate error

        self._db.commit()

        self._db.refresh(execution)

        return execution

    

    def _log_failed_execution(self, execution_id: str, tool_name: str, error_message: str) -> Dict[str, Any]:

        """Log failed execution due to parameter validation."""

        # Create and fail execution record

        execution = self._create_execution_record(execution_id, tool_name)

        execution = self._fail_execution(execution, ToolExecutionError(error_message))

        # Return formatted error

        return self._format_result(None, success=False, execution_id=execution_id, error=error_message)

    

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
