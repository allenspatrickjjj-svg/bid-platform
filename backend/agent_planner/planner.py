"""Task Planner (Phase C-5) - decompose user goals into execution graph steps.



Core functionality:

1. Goal validation and sanitization

2. Context-aware step decomposition

3. Dependency analysis and cycle detection

4. Plan validation against Agent capabilities



Security Constraints:

- Strict Tenant Isolation (all operations require tenant_id)

- Read-only: Uses Context Intelligence only, no business model access

- No data modification: Planning is read-only operation

- Human Gate compliance: All plans marked for manual approval (future)

"""

from __future__ import annotations



from typing import Dict, List, Optional, Any

from sqlalchemy.orm import Session

from uuid import uuid4



from context_intelligence.resolver import ContextResolver

from agent_runtime.models import AgentDefinition





class PlanningContext:

    """Planning Context - input for Planner execution.

    

    Contains all necessary metadata for plan generation:

    - tenant_id: Required for isolation

    - project_id: Target project

    - goal: User's goal to achieve

    - context_snapshot_id: Context snapshot for this execution

    - capabilities: Agent capabilities to use

    """

    

    def __init__(

        self,

        tenant_id: int,

        project_id: int,

        goal: str,

        context_snapshot_id: Optional[str] = None,

        capabilities: Optional[List[str]] = None,

    ):

        self.tenant_id = tenant_id

        self.project_id = project_id

        self.goal = goal.strip()

        self.context_snapshot_id = context_snapshot_id

        self.capabilities = capabilities or []

    

    def validate(self) -> bool:

        """Validate planning context."""

        if not self.tenant_id or self.tenant_id <= 0:

            raise ValueError("Invalid tenant_id")

        if not self.project_id or self.project_id <= 0:

            raise ValueError("Invalid project_id")

        if not self.goal or len(self.goal) < 3:

            raise ValueError("Goal must be at least 3 characters")

        return True





class PlanStep:

    """Individual step in the execution graph.

    

    Each step has:

    - id: Unique identifier

    - type: Step type (context_collect, tool_call, analysis, human_review)

    - name: Human-readable name

    - description: Step description

    - tool_name: MCP Tool to execute (if tool type)

    - depends_on: List of step IDs this step depends on

    - required: Whether this step is required for goal completion

    """

    

    def __init__(

        self,

        step_id: str,

        step_type: str,

        name: str,

        description: str,

        tool_name: Optional[str] = None,

        depends_on: Optional[List[str]] = None,

        required: bool = True,

    ):

        self.step_id = step_id

        self.step_type = step_type

        self.name = name

        self.description = description

        self.tool_name = tool_name

        self.depends_on = depends_on or []

        self.required = required

    @property
    def type(self) -> str:
        """步骤类型别名（与 to_dict 的 ``type`` 键及 Node.type 命名族一致）。

        W2-B03 P0 修复：调用方（含测试）按 ``step.type`` 读取类型，而实例属性
        名为 ``step_type`` → 运行期 AttributeError。以只读属性对齐。
        """
        return self.step_type

    

    def to_dict(self) -> Dict[str, Any]:

        """Serialize step to dict."""

        return {

            "step_id": self.step_id,

            "type": self.step_type,

            "name": self.name,

            "description": self.description,

            "tool_name": self.tool_name,

            "depends_on": self.depends_on,

            "required": self.required,

        }





class PlanDefinition:

    """Complete execution plan (Directed Acyclic Graph).

    

    A plan consists of steps with dependencies, forming an execution graph.

    The plan is validated for cycles and completeness.

    """

    

    def __init__(

        self,

        plan_id: str,

        goal: str,

        tenant_id: int,

        project_id: int,

        context_snapshot_id: Optional[str] = None,

    ):

        self.plan_id = plan_id

        self.goal = goal

        self.tenant_id = tenant_id

        self.project_id = project_id

        self.context_snapshot_id = context_snapshot_id

        self.steps: List[PlanStep] = []

    

    def add_step(self, step: PlanStep) -> None:

        """Add step to plan."""

        self.steps.append(step)

    

    def validate(self) -> bool:

        """Validate plan is a valid DAG with no cycles."""

        # Check for circular dependencies

        step_map = {s.step_id: s for s in self.steps}

        

        for step in self.steps:

            visited = set()

            path = set()

            

            def has_cycle(current_step_id: str) -> bool:

                if current_step_id in path:

                    return True

                if current_step_id in visited:

                    return False

                

                visited.add(current_step_id)

                path.add(current_step_id)

                

                current = step_map.get(current_step_id)

                if current:

                    for dep_id in current.depends_on:

                        if has_cycle(dep_id):

                            return True

                

                path.remove(current_step_id)

                return False

            

            if has_cycle(step.step_id):

                raise ValueError(f"Circular dependency detected involving step {step.step_id}")

        

        # Verify all steps reference valid step IDs

        all_step_ids = {s.step_id for s in self.steps}

        for step in self.steps:

            for dep_id in step.depends_on:

                if dep_id not in all_step_ids:

                    raise ValueError(f"Step {step.step_id} depends on non-existent step {dep_id}")

        

        return True

    

    def to_dict(self) -> Dict[str, Any]:

        """Serialize plan to dict."""

        return {

            "plan_id": self.plan_id,

            "goal": self.goal,

            "tenant_id": self.tenant_id,

            "project_id": self.project_id,

            "context_snapshot_id": self.context_snapshot_id,

            "steps": [s.to_dict() for s in self.steps],

            "step_count": len(self.steps),

            "is_valid": True,

        }





class Planner:

    """Agent Planner - decompose goals into executable execution graph.

    

    Enforces:

    - Tenant Isolation (all operations require tenant_id)

    - Read-only Context usage only

    - No business data modification

    - Human Gate compliance (plan requires approval)

    - No circular dependencies in generated plans

    """

    

    def __init__(self, db: Session, tenant_id: int):

        self._db = db

        self._tenant_id = tenant_id

        self._context_resolver = ContextResolver(db, tenant_id)

    

    def generate_plan(

        self,

        goal: str,

        project_id: int,

        context_snapshot_id: Optional[str] = None,

        capabilities: Optional[List[str]] = None,

    ) -> PlanDefinition:

        """Generate execution plan for a user goal.

        

        Args:

            goal: User goal to achieve (must be at least 3 characters)

            project_id: Target project ID

            context_snapshot_id: Optional context snapshot

            capabilities: Agent capabilities to use for planning

        

        Returns:

            Valid PlanDefinition with execution graph steps

        

        Raises:

            ValueError: If input is invalid or plan cannot be generated

            PermissionError: If user does not have access to project

        """

        # Create planning context and validate

        planning_context = PlanningContext(

            tenant_id=self._tenant_id,

            project_id=project_id,

            goal=goal,

            context_snapshot_id=context_snapshot_id,

            capabilities=capabilities,

        )

        planning_context.validate()

        

        # Verify project access (read-only via ContextResolver)

        try:

            # This validates tenant/project access

            self._context_resolver.resolve_project_context(project_id, capabilities)

        except PermissionError as e:

            raise PermissionError(f"Cannot access project: {str(e)}")

        

        # Create new plan

        plan_id = f"plan-{uuid4().hex[:12]}"

        plan = PlanDefinition(

            plan_id=plan_id,

            goal=goal,

            tenant_id=self._tenant_id,

            project_id=project_id,

            context_snapshot_id=context_snapshot_id,

        )

        

        # Decompose goal into steps based on capabilities

        # This is a simplified version - real implementation uses LLM for planning

        decomposed_steps = self._decompose_goal(goal, capabilities or [])

        # W2-B03 P0 修复: _decompose_goal 的 depends_on 原为「步骤类型/名称」引用，
        # 而此处生成的 step_id 为 {plan_id}-{type}-{index}，两者永不相等 ->
        # plan.validate() 必然找 "depends on non-existent step"。改为：每个步骤
        # 规范携带稳定 ref，先按 ref 分配 step_id，再把 ref 依赖翻译为真实
        # step_id（未知 ref 一律 fail closed，不允许静默丢依赖成环）。
        ref_to_step_id: Dict[str, str] = {}
        for idx, step_data in enumerate(decomposed_steps):
            ref = step_data.get("ref")
            if not ref:
                raise ValueError(f"Decomposed step at index {idx} missing stable ref")
            if ref in ref_to_step_id:
                raise ValueError(f"Duplicate step ref in decomposition: {ref}")
            ref_to_step_id[ref] = f"{plan_id}-{step_data['type']}-{idx}"

        for step_data in decomposed_steps:

            resolved_deps: List[str] = []
            for dep_ref in step_data.get("depends_on", []):
                dep_step_id = ref_to_step_id.get(dep_ref)
                if dep_step_id is None:
                    raise ValueError(
                        f"Step {ref_to_step_id[step_data['ref']]} depends on "
                        f"non-existent step reference {dep_ref!r}"
                    )
                resolved_deps.append(dep_step_id)

            step = PlanStep(

                step_id=ref_to_step_id[step_data["ref"]],

                step_type=step_data["type"],

                name=step_data["name"],

                description=step_data["description"],

                tool_name=step_data.get("tool_name"),

                depends_on=resolved_deps,

                required=step_data.get("required", True),

            )

            plan.add_step(step)

        

        # Validate plan has no cycles

        plan.validate()

        

        return plan

    

    def _decompose_goal(self, goal: str, capabilities: List[str]) -> List[Dict[str, Any]]:

        """Decompose goal into steps based on available capabilities.

        

        This is a simplified rule-based decomposition. A real implementation would:

        - Use LLM to analyze goal

        - Match against Agent capabilities

        - Generate optimal execution steps

        - Add dependencies between steps

        

        Args:

            goal: User goal text

            capabilities: Agent capabilities

        

        Returns:

            List of step definitions

        """

        steps = []

        

        # Always start with context collection (required for all goals)

        steps.append({

            "ref": "context",

            "type": "context_collect",

            "name": "Collect Project Context",

            "description": "Gather project, tender, and scoring context for execution",

            "tool_name": "get_project_context",

            "depends_on": [],

            "required": True,

        })

        

        # Add steps based on capabilities

        if "analysis" in capabilities or "analysis" in goal.lower():

            steps.append({

                "ref": "analysis",

                "type": "analysis",

                "name": "Goal Analysis",

                "description": "Analyze goal requirements and match to Agent capabilities",

                "tool_name": "analyze_goal",

                "depends_on": ["context"],

                "required": True,

            })

        

        if "scoring" in capabilities or "score" in goal.lower():

            steps.append({

                "ref": "scoring",

                "type": "tool_call",

                "name": "Score Calculation",

                "description": "Calculate scores based on project criteria",

                "tool_name": "calculate_scores",

                "depends_on": ["analysis"] if "analysis" in capabilities else ["context"],

                "required": True,

            })

        

        if "solution" in capabilities or any(kw in goal.lower() for kw in ["solution", "recommend", "product"]):

            steps.append({

                "ref": "product_recommendation",

                "type": "tool_call",

                "name": "Product Recommendation",

                "description": "Recommend products matching project requirements",

                "tool_name": "get_products",

                "depends_on": ["context"],

                "required": True,

            })

            

            steps.append({

                "ref": "cost_analysis",

                "type": "tool_call",

                "name": "Cost Analysis",

                "description": "Analyze product and project costs",

                "tool_name": "get_cost",

                "depends_on": ["product_recommendation"],

                "required": True,

            })

        

        # Always end with Human Gate step (required for all outputs)

        steps.append({

            "ref": "human_review",

            "type": "human_review",

            "name": "Human Review",

            "description": "Mark for human approval before execution",

            "tool_name": None,

            "depends_on": [s["ref"] for s in steps if s.get("required", True) and s["ref"] != "human_review"],

            "required": True,

        })

        

        return steps
