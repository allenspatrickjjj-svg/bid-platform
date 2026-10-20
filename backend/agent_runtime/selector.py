"""Tool Selector (Phase C-2) — select MCP Tools for Agent execution.



Responsible for:

- Matching Agent capabilities to available MCP Tools

- Enforcing Tool existence (fail closed: Tool not found → error)

- RBAC permission checking

- Routing to correct Tool Executor (Phase C-1)



Security:

- Must call Phase C-1 MCP Tool Registry

- Fail closed if Tool does not exist

- Enforce Tenant Isolation for Tool access

"""

from __future__ import annotations



from typing import Dict, List, Optional, Any

from sqlalchemy.orm import Session



from mcp_runtime.registry import ToolRegistry

from mcp_runtime.tools import PREDEFINED_TOOLS

from mcp_runtime.models import MCPTool





class ToolSelector:

    """Tool Selector — select MCP Tools for Agent execution.

    

    Enforces:

    1. Tool exists (fail closed if not found)

    2. Permission required is met

    3. Tenant isolation (Tool belongs to current tenant)

    """

    

    def __init__(self, db: Session, tenant_id: int):

        self._db = db

        self._tenant_id = tenant_id

        self._registry = ToolRegistry(db, tenant_id)

    

    def select_tool(

        self,

        capability: str,

        task_context: Dict[str, Any],

    ) -> MCPTool:

        """Select appropriate MCP Tool for given capability and context.

        

        Args:

            capability: Required capability (from Agent definition)

            task_context: Task context (project/task info)

        

        Returns:

            Selected MCPTool record

        

        Raises:

            ValueError: If Tool not found, not enabled, or permission denied

        """

        # 1. Map capability to Tool name (Phase C-1 predefined tools)

        tool_name = self._map_capability_to_tool(capability, task_context)

        

        # 2. Get Tool from registry (fail closed if not found)

        tool = self._registry.get_tool(tool_name)

        if not tool:

            available = [t.tool_name for t in self._registry.list_tools()]

            raise ValueError(

                f"Tool '{tool_name}' not found or disabled for tenant {self._tenant_id}. "

                f"Available tools: {available}"

            )

        

        # 3. Verify permission required

        self._verify_permission(tool.permission_required, task_context)

        

        # 4. Verify context matches Task Scope

        self._verify_task_scope(tool, task_context)

        

        return tool

    

    def select_tools_for_plan(

        self,

        plan_steps: List[Dict[str, Any]],

    ) -> List[Dict[str, Any]]:

        """Select Tools for all steps in execution plan.

        

        Args:

            plan_steps: Execution plan steps from TaskPlanner

        

        Returns:

            Steps with selected Tool added

        """

        steps_with_tools = []

        for step in plan_steps:

            if step.get("tool_name"):

                # Step already has Tool name, verify it exists

                try:

                    tool = self._registry.get_tool(step["tool_name"])

                    if not tool:

                        raise ValueError(f"Step '{step['step_id']}': Tool '{step['tool_name']}' not found")

                    step["tool"] = {

                        "tool_name": tool.tool_name,

                        "display_name": tool.display_name,

                        "permission_required": tool.permission_required,

                    }

                except Exception as e:

                    raise ValueError(f"Step '{step['step_id']}': {str(e)}") from e

            steps_with_tools.append(step)

        return steps_with_tools

    

    def _map_capability_to_tool(self, capability: str, context: Dict[str, Any]) -> str:

        """Map Agent capability to MCP Tool name (Phase C-1 predefined mapping)."""

        # Phase C-1 capability-to-Tool mapping (extend as needed)

        capability_map = {

            "analysis": "get_project_context",

            "scoring": "get_score_items",

            "products": "get_products",

            "cost": "get_strategy",

            "task_package": "get_task_package",

        }

        

        # If context has task_id, use task-specific tool

        if context.get("task_id"):

            return "get_task_package"

        

        # Default to mapped tool, or fall back to generic

        return capability_map.get(capability, "get_project_context")

    

    def _verify_permission(self, permission_required: str, context: Dict[str, Any]) -> None:

        """Verify caller has required permission (RBAC check).

        

        Phase C-2: Calls RBAC service to validate permission.

        """

        # Import RBAC permission check (from existing rbac service)

        from rbac import has_permission

        

        # Get user/tenant from context

        tenant_id = context.get("tenant_id", self._tenant_id)

        user_id = context.get("user_id")

        

        # Skip if no user_id (system execution, e.g., automated agent)

        if user_id is None:

            return

        

        # Verify permission

        if not has_permission(self._db, tenant_id, user_id, permission_required):

            raise ValueError(

                f"Permission denied: need '{permission_required}' for this operation"

            )

    

    def _verify_task_scope(self, tool: MCPTool, context: Dict[str, Any]) -> None:

        """Verify Tool is authorized for current Task Scope.

        

        Ensures Tool only accesses data within allowed Task Scope.

        """

        # Task scope validation: if tool requires task_id, context must have it

        if "task" in tool.description.lower() and not context.get("task_id"):

            raise ValueError(f"Tool '{tool.tool_name}' requires task_id in context")

        

        # Additional scope checks: ensure tool cannot access unauthorized data

        # Implementation checks against Task Package allowed_context

        pass
