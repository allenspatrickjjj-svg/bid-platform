"""MCP Runtime Foundation (Phase C-1) — AI Tool Execution Layer.

Core Components:
- Tool Registry: Manage registered MCP tools
- Tool Definition: Standard tool interface and validation
- Tool Executor: Execute tool calls with tenant isolation
- Tool Permission: RBAC boundary enforcement
- Tool Result: Execution logging and result formatting
- Tool Dependency Graph: declared edges + availability gate (C-5.2, D-10)
- Tool Composition: ordered multi-tool execution via the single-tool
  executor, with declared-order validation, $ref result passing,
  first-failure abort and idempotent replay (C-5.3, D-11)

Security Constraints:
- All operations tenant-isolated via MCPAuthContext
- No direct SQL: all operations call business service layer
- No WAVE1 code modified
- No real API keys or external network calls
"""
from .registry import ToolRegistry
from .tools import ToolDefinition
from .executor import ToolExecutor
from .composition import (
    CompositionExecutor,
    CompositionError,
    CompositionOrderViolation,
    CompositionReuseConflict,
    CompositionToolNotFound,
    CompositionValidationError,
)
from .models import MCPTool, MCPToolDependency, MCPToolVersion, MCPExecution

__all__ = [
    "ToolRegistry",
    "ToolDefinition",
    "ToolExecutor",
    "CompositionExecutor",
    "CompositionError",
    "CompositionOrderViolation",
    "CompositionReuseConflict",
    "CompositionToolNotFound",
    "CompositionValidationError",
    "MCPTool",
    "MCPToolDependency",
    "MCPToolVersion",
    "MCPExecution",
]
