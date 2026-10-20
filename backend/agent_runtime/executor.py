"""Agent Executor (Phase C-2) — execute Agent tasks with full lifecycle management.



Responsible for:

- Task lifecycle management (CREATED → PLANNING → RUNNING → WAITING_HUMAN → COMPLETED/FAILED)

- Step execution and state tracking

- Idempotency (by request_id)

- Error handling and recovery

- Result persistence

- Human Gate enforcement



Security Constraints:

- Tenant Isolation: all operations enforce tenant_id

- Only read data for execution (no modification)

- All Agent outputs must be marked AI_GENERATED and WAITING_HUMAN

- No direct database writes outside of execution records

"""

from __future__ import annotations



import datetime

import json

from typing import Dict, Optional, Any

from uuid import uuid4

from sqlalchemy.orm import Session



from .models import AgentTask, AgentExecutionStep

from .definitions import AgentDefinitionManager

from .planner import TaskPlanner

from .selector import ToolSelector

from .collector import ResultCollector

from .gate import HumanGate

from mcp_runtime.executor import ToolExecutor, MCPAuthContext





class AgentExecutor:

    """Agent Executor — manage full Agent execution lifecycle.

    

    Enforces:

    - State transition validity (no skipping, no invalid transitions)

    - Idempotency (same request_id → no duplicate execution)

    - Tenant isolation (all operations bound to tenant)

    - Human Gate (all outputs require review)

    """

    

    # Valid state transitions (cannot skip)

    VALID_TRANSITIONS = {

        "CREATED": ["PLANNING"],

        "PLANNING": ["RUNNING", "FAILED"],

        "RUNNING": ["WAITING_HUMAN", "COMPLETED", "FAILED"],

        "WAITING_HUMAN": ["COMPLETED", "FAILED"],

        "COMPLETED": [],

        "FAILED": ["CREATED"],  # Allow recovery: failed tasks can be retried

    }

    

    def __init__(self, db: Session, tenant_id: int):

        self._db = db

        self._tenant_id = tenant_id

        # Initialize sub-components

        self._definition_mgr = AgentDefinitionManager(db, tenant_id)

        self._planner = TaskPlanner(db, tenant_id)

        self._selector = ToolSelector(db, tenant_id)

        self._collector = ResultCollector(db)

        self._human_gate = HumanGate(db)

    

    def execute_task(

        self,

        agent_name: str,

        project_id: int,

        request_id: Optional[str] = None,

        user_id: Optional[int] = None,

    ) -> Dict[str, Any]:

        """Execute an Agent task with full lifecycle management.

        

        Args:

            agent_name: Name of Agent to execute

            project_id: Project to execute on

            request_id: Optional idempotency key (generated if not provided)

            user_id: Optional user executing the task (for auth)

        

        Returns:

            Execution result with status and ID

        

        Raises:

            ValueError: If Agent not found, invalid state, or execution failed

        """

        # 1. Idempotency Check (by request_id)

        exec_id = request_id or str(uuid4())

        existing = self._db.query(AgentTask).filter(

            AgentTask.tenant_id == self._tenant_id,

            AgentTask.request_id == exec_id,

        ).first()

        if existing:

            if existing.status in ["CREATED", "PLANNING", "RUNNING"]:

                raise ValueError(f"Task already in progress: request_id={exec_id}")

            # Return existing completed task

            return self._format_task_result(existing)

        

        # 2. Get Agent Definition

        agent = self._definition_mgr.get_definition_by_name(agent_name)

        if not agent:

            raise ValueError(f"Agent not found: {agent_name}")

        if not agent.enabled:

            raise ValueError(f"Agent is disabled: {agent_name}")

        

        # 3. Create Task Record (CREATED)

        task = self._create_task_record(exec_id, agent.id, project_id)

        

        try:

            # 4. Transition to PLANNING

            task = self._transition_state(task, "PLANNING")

            

            # 5. Build Context and Generate Plan

            from .context import ContextBuilder

            context_builder = ContextBuilder(self._db, self._tenant_id)

            context = context_builder.build_project_context(project_id)

            

            plan = self._planner.generate_plan(agent, task, context)

            

            # 6. Transition to RUNNING

            task = self._transition_state(task, "RUNNING")

            

            # 7. Execute Steps

            execution_steps = plan.get("steps", [])

            step_results = []

            

            for step in execution_steps:

                # Create step record

                db_step = self._create_step_record(task.id, step)

                

                try:

                    # Select Tool for step

                    tool = self._selector.select_tool(step["tool_name"], {"project_id": project_id})

                    

                    # Execute Tool (Phase C-1 MCP Executor)

                    mcp_auth = MCPAuthContext(

                        tenant_id=self._tenant_id,

                        user_id=user_id,

                        task_id=str(task.id),

                    )

                    tool_executor = ToolExecutor(self._db, mcp_auth)

                    tool_result = tool_executor.execute_tool(

                        tool_name=tool.tool_name,

                        params=step.get("params", {}),

                        execution_id=f"{exec_id}-step-{db_step.id}",

                    )

                    

                    # Update step status

                    db_step = self._complete_step(db_step, tool_result)

                    step_results.append(tool_result)

                    

                except Exception as e:

                    # Fail step and propagate

                    db_step = self._fail_step(db_step, e)

                    task = self._fail_task(task, e)

                    raise

            

            # 8. Collect Results and apply Human Gate

            final_result = self._collector.aggregate_results(step_results)

            

            # 9. Apply Human Gate: mark as AI_GENERATED → WAITING_HUMAN

            gated_result = self._human_gate.apply(final_result)

            

            # 10. Complete Task (WAITING_HUMAN)

            task = self._transition_state(task, "WAITING_HUMAN")

            task.output_summary = gated_result.get("summary", "AI_GENERATED: Task completed, waiting for human review")

            

            self._db.commit()

            

            return self._format_task_result(task, step_results, gated_result)

        

        except Exception as e:

            # Handle failure and update task

            task = self._fail_task(task, e)

            self._db.commit()

            raise

    

    def _create_task_record(self, request_id: str, agent_id: int, project_id: int) -> AgentTask:

        """Create new AgentTask record in CREATED state."""

        task = AgentTask(

            tenant_id=self._tenant_id,

            agent_id=agent_id,

            project_id=project_id,

            request_id=request_id,

            status="CREATED",

            created_at=datetime.datetime.utcnow(),

        )

        self._db.add(task)

        self._db.commit()

        self._db.refresh(task)

        return task

    

    def _transition_state(self, task: AgentTask, new_status: str) -> AgentTask:

        """Transition task state, validating against allowed transitions."""

        current = task.status

        if new_status not in self.VALID_TRANSITIONS.get(current, []):

            raise ValueError(

                f"Invalid state transition: {current} → {new_status}. "

                f"Allowed transitions from {current}: {self.VALID_TRANSITIONS.get(current, [])}"

            )

        task.status = new_status

        if new_status == "RUNNING":

            task.started_at = datetime.datetime.utcnow()

        self._db.commit()

        self._db.refresh(task)

        return task

    

    def _fail_task(self, task: AgentTask, error: Exception) -> AgentTask:

        """Mark task as failed with error details."""

        task.status = "FAILED"

        task.completed_at = datetime.datetime.utcnow()

        task.error_code = type(error).__name__

        task.error_message = str(error)[:1000]

        if task.started_at:

            task.duration_ms = int((datetime.datetime.utcnow() - task.started_at).total_seconds() * 1000)

        self._db.commit()

        self._db.refresh(task)

        return task

    

    def _create_step_record(self, task_id: int, step: Dict[str, Any]) -> AgentExecutionStep:

        """Create new execution step record."""

        db_step = AgentExecutionStep(

            task_id=task_id,

            step_type=step["step_type"],

            tool_name=step.get("tool_name"),

            status="created",

            created_at=datetime.datetime.utcnow(),

        )

        self._db.add(db_step)

        self._db.commit()

        self._db.refresh(db_step)

        return db_step

    

    def _complete_step(self, step: AgentExecutionStep, result: Dict[str, Any]) -> AgentExecutionStep:

        """Mark step as completed with result."""

        step.status = "completed"

        step.completed_at = datetime.datetime.utcnow()

        # W2-B03 P0 修复：原 ``result.get("result", str(result))[:500]`` 在
        # ``result["result"]`` 为 dict/list 时对容器做切片（Python 3.12+ slice
        # 可哈希后表现为 KeyError: slice(...)）。改为：仅字符串直接截断，
        # 其余结构安全 JSON 序列化后截断（不得因汇总丢整个执行）。
        payload = result.get("result", result)
        if not isinstance(payload, str):
            try:
                payload = json.dumps(payload, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                payload = str(payload)
        step.result_summary = payload[:500]

        step.duration_ms = self._calculate_duration(step.started_at, step.completed_at)

        self._db.commit()

        self._db.refresh(step)

        return step

    

    def _fail_step(self, step: AgentExecutionStep, error: Exception) -> AgentExecutionStep:

        """Mark step as failed with error."""

        step.status = "failed"

        step.completed_at = datetime.datetime.utcnow()

        step.error_code = type(error).__name__

        step.error_message = str(error)[:500]

        step.duration_ms = self._calculate_duration(step.started_at, step.completed_at)

        self._db.commit()

        self._db.refresh(step)

        return step

    

    def _format_task_result(self, task: AgentTask, steps: List = None, gated_result: Dict = None) -> Dict[str, Any]:

        """Format task result for API response."""

        return {

            "task_id": task.id,

            "request_id": task.request_id,

            "agent_id": task.agent_id,

            "project_id": task.project_id,

            "status": task.status,

            "created_at": task.created_at.isoformat() if task.created_at else None,

            "started_at": task.started_at.isoformat() if task.started_at else None,

            "completed_at": task.completed_at.isoformat() if task.completed_at else None,

            "duration_ms": task.duration_ms,

            "output_summary": task.output_summary,

            "is_waiting_human": task.status == "WAITING_HUMAN",

            "ai_generated": True if task.status == "WAITING_HUMAN" else False,

            # W2-B03 P0 修复：执行成功语义（到达人工门禁/完成 = 成功；FAILED 除外）。
            "success": task.status in ("WAITING_HUMAN", "COMPLETED"),

            "steps_completed": len(steps) if steps else 0,

        }

    

    def _calculate_duration(self, start: datetime.datetime, end: datetime.datetime) -> Optional[int]:

        """Calculate duration in milliseconds."""

        if not start or not end:

            return None

        delta = end - start

        return int(delta.total_seconds() * 1000)
