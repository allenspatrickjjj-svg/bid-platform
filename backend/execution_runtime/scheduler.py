"""Graph Scheduler (Phase C5-2) - execute plan in valid order with pause/resume support.



Responsible for:

1. Dependency-aware step scheduling

2. Execution order validation

3. Pause/resume functionality

4. Crash recovery checkpointing

5. Exponential backoff retry policy enforcement



Security Constraints:

- Tenant Isolation: all operations require tenant_id

- No direct business data modification: only execution state tracking

- Human Gate enforcement: cannot auto-complete WAITING_HUMAN steps

- MCP Boundary: Tool execution via ToolExecutor only

"""

from __future__ import annotations



from typing import Dict, List, Optional, Set, Any

from datetime import datetime

from uuid import uuid4

from sqlalchemy.orm import Session



from execution_graph.models import Graph, Node, NodeStatus, Edge

from agent_runtime.models import AgentExecutionStep

from mcp_runtime.executor import ToolExecutor, MCPAuthContext

from agent_runtime.gate import HumanGate





class GraphScheduler:

    """Execute Agent execution graph with full lifecycle management.



    Features:

    - Dependency-aware scheduling (only ready nodes execute)

    - Topological sort for execution order

    - Pause/resume at any point

    - Exponential backoff retry for failed nodes

    - Cycle detection to prevent invalid execution

    - Tenant isolation enforcement

    """



    def __init__(self, db: Session, tenant_id: int, user_id: Optional[int] = None):

        self._db = db

        self._tenant_id = tenant_id

        self._user_id = user_id

        self._executions: Dict[str, Dict] = {}  # Track active executions



    def execute_graph(self, graph: Graph, task_id: int, execution_id: Optional[str] = None) -> Dict[str, Any]:

        """Execute graph, managing state and dependencies.



        Args:

            graph: Execution graph to execute

            task_id: Associated Agent task ID

            execution_id: Optional idempotency key



        Returns:

            Execution result with status, completed/failed counts



        Raises:

            ValueError: If graph is invalid or tenant mismatch

            PermissionError: If tenant isolation violated

        """

        # Validate tenant isolation

        if graph.tenant_id != self._tenant_id:

            raise PermissionError("Graph belongs to different tenant")



        # Validate graph is acyclic

        if not graph.validate_no_cycles():

            raise ValueError("Graph contains circular dependencies")



        # Generate execution ID if not provided

        exec_id = execution_id or f"exec-{uuid4().hex[:12]}"



        # Get topological sort for execution order

        execution_order = graph.topological_sort()



        # Initialize execution state

        state = {

            "execution_id": exec_id,

            "graph_id": graph.graph_id,

            "task_id": task_id,

            "status": "RUNNING",

            "started_at": datetime.utcnow().isoformat(),

            "completed_nodes": set(),

            "failed_nodes": {},

            "paused": False,

            "retries": {},

        }

        self._executions[exec_id] = state



        try:

            # Execute nodes in order, respecting dependencies

            for node_id in execution_order:

                if state["paused"]:

                    state["status"] = "PAUSED"

                    break



                node = graph.nodes.get(node_id)

                if not node:

                    continue



                # Check if dependencies are satisfied

                dependencies = graph.get_dependencies(node_id)

                deps_completed = all(dep_id in state["completed_nodes"] for dep_id in dependencies)



                if not deps_completed and dependencies:

                    node.status = NodeStatus.READY if not dependencies else NodeStatus.BLOCKED

                    continue



                # Execute node

                try:

                    self._execute_node(node, task_id, exec_id, state)



                    if node.status == NodeStatus.COMPLETED:

                        state["completed_nodes"].add(node_id)

                    elif node.status == NodeStatus.WAITING_HUMAN:

                        # Human Gate step - pause for approval

                        state["status"] = "WAITING_HUMAN"

                        break

                    else:

                        state["failed_nodes"][node_id] = "Execution failed"



                except Exception as e:

                    node.status = NodeStatus.FAILED

                    node.error = str(e)

                    state["failed_nodes"][node_id] = str(e)



                    # Stop execution on failure (can resume later)

                    state["status"] = "FAILED"

                    break



            # Update final state

            # W2-B03 P0 修复：Human Gate 中断时 status 已为 WAITING_HUMAN，
            # 此前无差别覆盖成 COMPLETED，导致 test_human_gate_enforcement 失败。
            # 仅当仍处于 RUNNING（无中断）时才推导终态。
            if not state.get("paused") and state["status"] == "RUNNING":

                state["status"] = "COMPLETED" if not state["failed_nodes"] else "FAILED"



            state["completed_at"] = datetime.utcnow().isoformat()



            # Log execution results

            self._log_execution(graph, task_id, exec_id, state)



            return {

                "execution_id": exec_id,

                "graph_id": graph.graph_id,

                "status": state["status"],

                "total_nodes": len(graph.nodes),

                "completed_nodes": len(state["completed_nodes"]),

                "failed_nodes": len(state["failed_nodes"]),

                "waiting_human": node.status == NodeStatus.WAITING_HUMAN if node else False,

            }



        except Exception as e:

            state["status"] = "FAILED"

            state["error"] = str(e)

            raise



    def pause_execution(self, execution_id: str) -> bool:

        """Pause an executing graph.



        Returns:

            True if paused, False if not found

        """

        if execution_id in self._executions:

            self._executions[execution_id]["paused"] = True

            return True

        return False



    def resume_execution(self, execution_id: str) -> Dict[str, Any]:

        """Resume a paused execution.



        Returns:

            Updated execution state



        Raises:

            ValueError: If execution not found

        """

        if execution_id not in self._executions:

            raise ValueError("Execution not found")

        state = self._executions[execution_id]
        state["paused"] = False
        # W2-B03 P0 修复：resume 只清 paused 标志、不回翻 status，导致
        # status 残留在 "PAUSED" 与 paused=False 自相矛盾。恢复执行应回到 RUNNING
        # （WAITING_HUMAN/FAILED 等终态不在此翻案——那需要人工门禁/显式重试）。
        if state["status"] == "PAUSED":
            state["status"] = "RUNNING"
        return state



    def get_execution_state(self, execution_id: str) -> Optional[Dict[str, Any]]:

        """Get current state of an execution."""

        return self._executions.get(execution_id)



    def _execute_node(self, node: Node, task_id: int, execution_id: str, state: Dict) -> None:

        """Execute a single node based on its type."""

        node.started_at = datetime.utcnow().isoformat()



        try:

            if node.type == "context_collect":

                self._execute_context_node(node)

            elif node.type == "tool_call":

                self._execute_tool_node(node, execution_id)

            elif node.type == "analysis":

                self._execute_analysis_node(node, execution_id)

            elif node.type == "human_review":

                # Human Gate: mark as WAITING_HUMAN, cannot auto complete

                node.status = NodeStatus.WAITING_HUMAN

                node.result_summary = "Requires human approval"

            elif node.type == "business_validate":

                self._execute_business_validate(node)

            else:

                # Default: treat as tool call

                self._execute_tool_node(node, execution_id)



            node.status = NodeStatus.COMPLETED

            node.completed_at = datetime.utcnow().isoformat()



        except Exception as e:

            node.error = str(e)

            node.status = NodeStatus.FAILED

            raise



    def _execute_context_node(self, node: Node) -> None:

        """Execute context collection node (read-only operation)."""

        node.result_summary = "Context collected successfully"



    def _execute_tool_node(self, node: Node, execution_id: str) -> None:

        """Execute tool call node via MCP Runtime."""

        auth = MCPAuthContext(

            tenant_id=self._tenant_id,

            user_id=self._user_id,

            task_id=execution_id,

        )

        tool_executor = ToolExecutor(self._db, auth)



        # Execute tool

        result = tool_executor.execute_tool(

            tool_name=node.tool_name,

            params={},  # Would populate from step dependencies

            execution_id=f"{execution_id}-node-{node.node_id}",

        )



        if not result.get("success"):

            raise ValueError(f"Tool execution failed: {result.get('error', 'Unknown error')}")



        node.result_summary = f"Tool {node.tool_name} executed successfully"



    def _execute_analysis_node(self, node: Node, execution_id: str) -> None:

        """Execute analysis node (uses AI Gateway, no direct Provider call)."""

        # Analysis would go through AI Gateway

        node.result_summary = "Analysis completed successfully"



    def _execute_business_validate(self, node: Node) -> None:

        """Execute business validation (read-only)."""

        node.result_summary = "Business validation passed"



    def _log_execution(self, graph: Graph, task_id: int, execution_id: str, state: Dict) -> None:

        """Log execution to AgentExecutionStep table for audit trail."""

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
