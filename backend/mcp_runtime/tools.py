"""Tool Definition (Phase C-1) — standard interface for MCP tools.

Defines the protocol that all MCP tools must implement:
- Input validation via JSON schema
- Execution method
- Output formatting
- Error handling

All tools must adhere to the tenant isolation and security constraints.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional, Type
from jsonschema import validate, ValidationError

from .models import MCPTool

# Delayed imports to resolve circular dependencies
# # MCPAuthContext is referenced via string annotation only, no runtime import needed
# from .executor import MCPAuthContext  # moved to where it's used


class ToolExecutionError(Exception):
    """Base error for tool execution failures."""


class ToolParameterError(ToolExecutionError):
    """Invalid tool parameters."""


class ToolDependencyError(ToolExecutionError):
    """Dependency availability gate failure (Phase C-5.2, D-10).

    Raised when a tool's transitive dependency closure contains a tool
    that is missing or disabled — the tool is not executable (fail
    closed). Recorded in mcp_executions with this class name as
    error_code, distinguishable from parameter-validation failures.
    """


class UnknownPermissionError(ValueError):
    """Version-level permission references an unknown RBAC code (Phase C-5.8, D-17).

    Registration-time guard: a typo'd or non-existent permission code would
    make the version permanently un-executable (403) while the registration
    itself looked successful — a silent failure. Subclasses ``ValueError`` so
    existing callers keep working, but routers must catch it *before* the
    ``ValueError → 409`` duplicate-version branch and map it to 400.
    """


class ToolDefinition:
    """Standard MCP Tool interface.
    
    Protocol:
    - name: unique tool identifier
    - description: what the tool does
    - parameters: JSON schema for input validation
    - permission_required: RBAC permission
    """
    
    name: str = ""
    description: str = ""
    parameters: Dict[str, Any] = {}
    permission_required: str = ""
    
    def validate_parameters(self, params: Dict[str, Any],
                            schema: Optional[Dict[str, Any]] = None) -> None:
        """Validate input parameters against JSON schema.

        Args:
            params: Input parameters to validate
            schema: Optional schema override (C-5.3 composition
                pre-validation relaxes ``required`` because a required
                key may be supplied by a ``$ref`` resolved later;
                the executor re-validates authoritatively afterwards).
                Defaults to the tool's own ``parameters`` schema.

        Raises:
            ToolParameterError: If parameters are invalid
        """
        try:
            validate(instance=params, schema=schema or self.parameters)
        except ValidationError as e:
            raise ToolParameterError(f"Invalid parameters for tool '{self.name}': {str(e)}") from e
    
    def format_result(self, result: Any) -> Dict[str, Any]:
        """Format the tool result for API response.
        
        Args:
            result: Raw execution result
        
        Returns:
            Formatted result (safe for JSON response)
        """
        # Default implementation wraps result in standard format
        return {
            "tool_name": self.name,
            "success": True,
            "result": result,
        }
    
    def format_error(self, error: Exception) -> Dict[str, Any]:
        """Format an error for API response.
        
        Args:
            error: Exception that occurred
        
        Returns:
            Formatted error response
        """
        return {
            "tool_name": self.name,
            "success": False,
            "error_code": type(error).__name__,
            "error_message": str(error),
        }
    
    def execute(self, params: Dict[str, Any], context: "MCPAuthContext") -> Any:
        """Execute the tool with given parameters and context.
        
        Must be implemented by concrete tool classes.
        
        Args:
            params: Validated input parameters
            context: MCP authentication/authorization context
        
        Returns:
            Tool result
        
        Raises:
            ToolExecutionError: If execution fails
        """
        raise NotImplementedError("Subclasses must implement execute()")


# ------------------------------
# Existing Tools (adapted from mcp_tools.py)
# ------------------------------

class GetTaskPackageTool(ToolDefinition):
    """Get task package details tool."""
    
    name = "get_task_package"
    description = "获取授权任务包详情，包含项目、招标、评分等上下文"
    parameters = {
        "type": "object",
        "properties": {
            "task_id": {"type": "string", "description": "任务包ID"},
        },
        "required": ["task_id"],
        "additionalProperties": False,
    }
    permission_required = "tender.read"
    
    def execute(self, params: Dict[str, Any], context: "MCPAuthContext") -> Dict[str, Any]:
        """Execute get_task_package tool."""
        # This is a placeholder - actual implementation calls business service layer
        from task_package import get_task_package
        # For Phase C-1, we return the mock result (real implementation in Phase C-4)
        return {
            "task_id": params["task_id"],
            "tenant_id": context.tenant_id,
            "status": "success",
            "data": {},  # Will be filled by real service
        }


class GetProjectContextTool(ToolDefinition):
    """Get project context tool."""
    
    name = "get_project_context"
    description = "获取授权项目的完整上下文，包含产品、成本、评分规则等"
    parameters = {
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "项目ID"},
        },
        "required": ["project_id"],
        "additionalProperties": False,
    }
    permission_required = "project.read"
    
    def execute(self, params: Dict[str, Any], context: "MCPAuthContext") -> Dict[str, Any]:
        """Execute get_project_context tool."""
        # C-5.3：移除从未使用的残留 import
        # （`from business_ai_context import get_project_context` —— 该符号
        # 不存在，ImportError 使本工具自 C-1 起不可执行；Phase C-1 起即返回
        # 占位结果，真实实现留待后续分片）。
        return {
            "project_id": params["project_id"],
            "tenant_id": context.tenant_id,
            "status": "success",
            "data": {},
        }


# Tool registry of predefined tools (Phase C-1 will load from database)
PREDEFINED_TOOLS: Dict[str, Type[ToolDefinition]] = {
    "get_task_package": GetTaskPackageTool,
    "get_project_context": GetProjectContextTool,
}


# Circular import fix
# MCPAuthContext is referenced via string annotation only, no runtime import needed
# from .executor import MCPAuthContext
