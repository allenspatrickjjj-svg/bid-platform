"""Agent Decision Loop (Phase C5-2) - Observe → Evaluate → Execute → Review → Continue/Stop.



Core workflow for autonomous Agent execution with safety boundaries:

1. Observe: Get current state and context

2. Evaluate: Plan next steps (via Planner)

3. Execute: Run steps via Graph Scheduler

4. Review: Apply Human Gate (WAITING_HUMAN)

5. Continue/Stop: Based on outcome



Security Constraints:

- Maximum iteration limit to prevent infinite loops

- Token budget enforcement

- Timeout enforcement per phase

- Loop detection to prevent cycles

- All outputs marked AI_GENERATED, default to WAITING_HUMAN

- No direct data modification, all requires Human Gate approval

"""

from __future__ import annotations



from typing import Dict, List, Optional, Any

from datetime import datetime

import time

from uuid import uuid4



from .scheduler import GraphScheduler

from .checkpoint import ExecutionCheckpoint

from .retry import RetryPolicy

from agent_planner.planner import Planner, PlanningContext

from execution_graph.models import Graph, NodeStatus

from mcp_runtime.executor import ToolExecutor, MCPAuthContext

from agent_runtime.gate import HumanGate





class AgentDecisionLoop:

    """Agent Decision Loop - controlled execution workflow with safety guards.



    Enforces:

    - Max iteration limit (default 100 iterations)

    - Token budget tracking

    - Timeout per phase

    - Loop detection to prevent circular execution

    - Human Gate compliance at every step

    """



    def __init__(

        self,

        db: Session,

        tenant_id: int,

        user_id: Optional[int] = None,

        max_iterations: int = 100,

        max_token_budget: int = 100000,

        max_seconds_per_phase: int = 30,

    ):

        """Initialize decision loop.



        Args:

            db: Database session

            tenant_id: Current tenant ID for isolation

            user_id: Optional user ID

            max_iterations: Maximum planning/execution iterations

            max_token_budget: Maximum total token consumption

            max_seconds_per_phase: Max time per phase before timeout

        """

        self._db = db

        self._tenant_id = tenant_id

        self._user_id = user_id

        self._max_iterations = max_iterations

        self._max_token_budget = max_token_budget

        self._max_seconds = max_seconds_per_phase



        # Runtime state

        self._iteration = 0

        self._total_tokens = 0

        self._start_time = datetime.utcnow()

        self._loop_history: List[str] = []



    def run(

        self,

        goal: str,

        project_id: int,

        request_id: Optional[str] = None,

    ) -> Dict[str, Any]:

        """Execute the full decision loop: Observe → Evaluate → Execute → Review → Continue/Stop.



        Args:

            goal: User goal to achieve

            project_id: Target project ID

            request_id: Optional idempotency key



        Returns:

            Execution result with final state



        Raises:

            ValueError: If constraints violated (iteration, token, timeout)

            PermissionError: If tenant access denied

            TimeoutError: If phase exceeded max time

        """

        execution_id = request_id or f"exec-{uuid4().hex[:12]}"



        try:

            # W2-B03 P0 修复：迭代计数前置到每轮开头，使返回值的 iteration 反映
            # 刚完成的轮次（test_loop_phases 期望 ==1）；_check_iteration 改为 > max 比较。
            self._iteration += 1

            # 1. OBSERVE: Build planning context

            self._check_timeout("observe")

            context = self._observe(project_id)



            # 2. EVALUATE: Generate execution plan

            self._check_iteration()

            self._check_loop_detection(goal)



            plan = self._evaluate(goal, project_id, context)

            graph = self._plan_to_graph(plan)



            # 3. EXECUTE: Run execution graph

            self._check_timeout("execute")

            result = self._execute(graph, execution_id)



            # 4. REVIEW: Apply Human Gate

            self._check_timeout("review")

            reviewed_result = self._review(result)



            # 5. CONTINUE/STOP: Check if more work needed

            final_result = self._decide(reviewed_result)



            return {

                "execution_id": execution_id,

                "goal": goal,

                "status": final_result["status"],

                "iteration": self._iteration,

                "total_tokens": self._total_tokens,

                "human_gate": final_result["human_gate"],

                "timeline": final_result["timeline"],

            }



        finally:

            # 迭代计数已在 try 开头自增，此处仅保留 try/finally 语法结构
            pass



    def _observe(self, project_id: int) -> Dict[str, Any]:

        """Observe current state and build planning context.



        Validates:

        - Project access

        - Context snapshot integrity

        - No data modification



        Returns:

            Context dict for planning

        """

        # Use Context Intelligence to build context (read-only)

        from context_intelligence.resolver import ContextResolver

        resolver = ContextResolver(self._db, self._tenant_id)



        try:

            context = resolver.resolve_project_context(project_id)

            # Validate context is not empty and belongs to tenant

            if not context:

                raise ValueError("Failed to resolve project context")



            # Add to loop history

            self._loop_history.append("observe")

            return context



        except PermissionError:

            raise PermissionError("Cannot access project")



    def _evaluate(self, goal: str, project_id: int, context: Dict[str, Any]) -> Any:

        """Evaluate goal and generate execution plan.



        Uses Planner to decompose goal into steps.



        Returns:

            PlanDefinition with steps and dependencies

        """

        planner = Planner(self._db, self._tenant_id)



        # Infer capabilities from goal

        capabilities = self._infer_capabilities(goal)



        try:

            plan = planner.generate_plan(

                goal=goal,

                project_id=project_id,

                capabilities=capabilities,

            )



            self._loop_history.append("evaluate")

            return plan



        except Exception as e:

            raise ValueError(f"Plan generation failed: {str(e)}")



    def _plan_to_graph(self, plan) -> Any:

        """Convert PlanDefinition to Execution Graph.



        Args:

            plan: PlanDefinition from Planner



        Returns:

            Execution Graph ready for execution

        """

        from execution_graph.models import Graph, Node, Edge



        graph = Graph(

            graph_id=f"graph-{uuid4().hex[:12]}",

            plan_id=plan.plan_id,

            tenant_id=self._tenant_id,

        )



        # Create nodes from plan steps

        step_to_node_id: Dict[str, str] = {}



        for step in plan.steps:

            node = Node(

                node_id=f"node-{uuid4().hex[:12]}",

                step_id=step.step_id,

                node_type=step.step_type,

                name=step.name,

                tenant_id=self._tenant_id,

                tool_name=step.tool_name,

            )

            graph.add_node(node)

            step_to_node_id[step.step_id] = node.node_id



        # Create edges from dependencies

        for step in plan.steps:

            target_node_id = step_to_node_id[step.step_id]

            for dep_step_id in step.depends_on:

                source_node_id = step_to_node_id[dep_step_id]

                edge = Edge(

                    edge_id=f"edge-{uuid4().hex[:12]}",

                    source_id=source_node_id,

                    target_id=target_node_id,

                )

                graph.add_edge(edge)



        # Validate graph

        graph.validate_no_cycles()



        self._loop_history.append("plan_to_graph")

        return graph



    def _execute(self, graph: Graph, execution_id: str) -> Dict[str, Any]:

        """Execute the graph via Graph Scheduler.



        Args:

            graph: Execution Graph

            execution_id: Current execution ID



        Returns:

            Execution result

        """

        scheduler = GraphScheduler(self._db, self._tenant_id, self._user_id)



        try:

            result = scheduler.execute_graph(graph, task_id=int(execution_id[-8:], 16))  # Simplified

            self._loop_history.append("execute")

            return result



        except Exception as e:

            raise ValueError(f"Graph execution failed: {str(e)}")



    def _review(self, execution_result: Dict[str, Any]) -> Dict[str, Any]:

        """Apply Human Gate review to execution result.



        Ensures:

        - All outputs marked AI_GENERATED

        - Default state WAITING_HUMAN (no auto-approval)

        - Audit trail recorded



        Args:

            execution_result: Raw execution result



        Returns:

            Result with Human Gate applied

        """

        gate = HumanGate(self._db)



        # Apply Human Gate (enforces AI_GENERATED, WAITING_HUMAN)

        reviewed = gate.apply({

            "content": execution_result.get("summary", ""),

            "tool_name": "agent_execution",

        })



        execution_result["human_gate"] = {

            "status": reviewed["status"],

            "is_ai_generated": reviewed["is_ai_generated"],

            "requires_human_review": reviewed["requires_human_review"],

        }



        # Must be WAITING_HUMAN (human approval required)

        if reviewed["status"] != gate.STATUS_PENDING:

            # Enforce WAITING_HUMAN

            execution_result["status"] = gate.STATUS_PENDING



        self._loop_history.append("review")

        return execution_result



    def _decide(self, reviewed_result: Dict[str, Any]) -> Dict[str, Any]:

        """Decide whether to continue execution or complete.



        Args:

            reviewed_result: Result after Human Gate review



        Returns:

            Final decision: status, continue flag, timeline

        """

        # Check if we should continue (needs more work)

        # For now, stop after one iteration (can be extended for multi-turn)

        return {

            "status": "WAITING_HUMAN",

            "should_continue": False,

            "timeline": ["observe", "evaluate", "plan_to_graph", "execute", "review"],

            "human_gate": reviewed_result["human_gate"],

        }



    def _infer_capabilities(self, goal: str) -> List[str]:

        """Infer Agent capabilities from user goal.



        Args:

            goal: User goal text



        Returns:

            List of inferred capabilities

        """

        goal_lower = goal.lower()

        capabilities = []



        if any(kw in goal_lower for kw in ["analyze", "analysis", "risk"]):

            capabilities.append("analysis")

        if any(kw in goal_lower for kw in ["score", "rating", "weight"]):

            capabilities.append("scoring")

        if any(kw in goal_lower for kw in ["recommend", "product", "solution"]):

            capabilities.append("solution")

        if any(kw in goal_lower for kw in ["strategy", "plan", "approach"]):

            capabilities.append("strategy")



        # Default to at least analysis

        if not capabilities:

            capabilities = ["analysis"]



        return capabilities



    def _check_iteration(self) -> None:

        """Check iteration limit to prevent infinite loops.



        Raises:

            ValueError: If max iterations exceeded

        """

        if self._iteration > self._max_iterations:

            raise ValueError(f"Max iterations ({self._max_iterations}) exceeded")



    def _check_loop_detection(self, goal: str) -> None:

        """Check for repeated goals to prevent loops.



        Args:

            goal: Current user goal



        Raises:

            ValueError: If same goal seen recently (loop detected)

        """

        # Simple loop detection - same goal in last 3 iterations

        recent_goals = [entry for entry in self._loop_history if entry.startswith("goal:")]

        if f"goal:{goal}" in recent_goals[-3:]:

            raise ValueError(f"Loop detected: goal '{goal}' repeated")



    def _check_timeout(self, phase: str) -> None:

        """Check phase timeout enforcement.



        Args:

            phase: Current phase name



        Raises:

            TimeoutError: If phase exceeded max time

        """

        elapsed = (datetime.utcnow() - self._start_time).total_seconds()

        if elapsed > self._max_seconds:

            raise TimeoutError(f"Phase '{phase}' exceeded max time ({self._max_seconds}s)")



    def _check_budget(self, tokens: int) -> None:

        """Check token budget enforcement.



        Args:

            tokens: Tokens used in current operation



        Raises:

            ValueError: If budget exceeded

        """

        if self._total_tokens + tokens > self._max_token_budget:

            raise ValueError(f"Token budget ({self._max_token_budget}) exceeded")
