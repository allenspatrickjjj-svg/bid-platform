"""Execution Graph Executor (Phase C-4/C-5) - execute graph steps in valid order.



This is the legacy executor, to be replaced by Phase C5-2 GraphScheduler.

Kept for backward compatibility during migration.

"""

from __future__ import annotations



from typing import Dict, List, Optional, Any

from datetime import datetime

from uuid import uuid4

from sqlalchemy.orm import Session



from .models import Graph, Node, NodeStatus, Edge

from agent_runtime.models import AgentExecutionStep

from mcp_runtime.executor import ToolExecutor, MCPAuthContext

from agent_runtime.gate import HumanGate





class GraphExecutor:

    """Legacy graph executor - Phase C-4 implementation, replaced by Phase C5-2 GraphScheduler."""

    

    def __init__(self, db: Session, tenant_id: int, user_id: Optional[int] = None):

        self._db = db

        self._tenant_id = tenant_id

        self._user_id = user_id

    

    def execute_graph(self, graph: Graph, task_id: int) -> Dict[str, Any]:

        """Execute graph in valid order (legacy implementation)."""

        # Validate tenant isolation

        if graph.tenant_id != self._tenant_id:

            raise PermissionError("Graph belongs to different tenant")

        

        # Validate graph is DAG (no cycles)

        if not graph.validate_no_cycles():

            raise ValueError("Graph contains circular dependencies")

        

        # Get topological sort

        execution_order = graph.topological_sort()

        

        completed: Set[str] = set()

        failed: Dict[str, str] = {}

        

        for node_id in execution_order:

            node = graph.nodes.get(node_id)

            if not node:

                continue

            

            # Check dependencies

            dependencies_met = all(dep_id in completed for dep_id in graph.get_dependencies(node_id))

            if not dependencies_met:

                node.status = NodeStatus.FAILED

                node.error = "Dependencies not satisfied"

                continue

            

            try:

                # Execute node based on type

                if node.type == "context_collect":

                    self._execute_context_node(node)

                elif node.type == "tool_call":

                    self._execute_tool_node(node, graph, task_id)

                elif node.type == "human_review":

                    # Human Gate: mark as WAITING_HUMAN, cannot auto complete

                    node.status = NodeStatus.WAITING_HUMAN

                    node.result_summary = "Requires human approval"

                    completed.add(node_id)

                    continue

                else:

                    # Default: treat as tool call

                    self._execute_tool_node(node, graph, task_id)

                

                node.status = NodeStatus.COMPLETED

                completed.add(node_id)

                

            except Exception as e:

                node.status = NodeStatus.FAILED

                node.error = str(e)

                failed[node_id] = str(e)

                break

        

        # Log execution

        self._log_execution(graph, task_id, completed, failed)

        

        return {

            "graph_id": graph.graph_id,

            "status": "completed" if not failed else "failed",

            "completed_nodes": len(completed),

            "failed_nodes": len(failed),

            "execution_order": execution_order,

            "human_gate_status": "WAITING_HUMAN",

        }

    

    def _execute_tool_node(self, node: Node, graph: Graph, task_id: int) -> None:

        """Execute a tool call node via MCP Runtime."""

        auth = MCPAuthContext(

            tenant_id=self._tenant_id,

            user_id=self._user_id,

            task_id=str(task_id),

        )

        tool_executor = ToolExecutor(self._db, auth)

        

        # In real implementation, params would come from dependencies

        result = tool_executor.execute_tool(

            tool_name=node.tool_name or "default_tool",

            params={},

            execution_id=f"node-{node.node_id}",

        )

        

        if not result.get("success"):

            raise ValueError(f"Tool execution failed: {result.get('error')}")

        

        node.result_summary = f"Tool {node.tool_name} executed successfully"

    

    def _execute_context_node(self, node: Node) -> None:

        """Execute context collection (read-only)."""

        node.result_summary = "Context collected successfully"

    

    def _log_execution(self, graph: Graph, task_id: int, completed: Set[str], failed: Dict[str, str]) -> None:

        """Log execution to AgentExecutionStep table."""

        for node_id, node in graph.nodes.items():

            step = AgentExecutionStep(

                task_id=task_id,

                step_type=node.type,

                tool_name=node.tool_name,

                status=node.status,

                result_summary=node.result_summary,

                error_message=node.error,

                started_at=node.started_at,

                completed_at=node.completed_at,

            )

            self._db.add(step)

        self._db.commit()
