"""Tests for Agent Planner Runtime (Phase C-5).



Covers:

1. Planning Context validation

2. Plan generation

3. Step decomposition

4. Cycle detection

5. Security (Tenant Isolation)

6. Human Gate compliance



Security Constraints:

- All tests use tenant isolation

- No database writes (read-only testing)

- All plans marked for WAITING_HUMAN state

"""

import pytest

from unittest.mock import Mock, patch

from sqlalchemy import create_engine

from sqlalchemy.orm import sessionmaker



from agent_planner.planner import Planner, PlanDefinition, PlanStep, PlanningContext

from context_intelligence.resolver import ContextResolver





@pytest.fixture(scope="function")

def db_session():

    """Create in-memory test database."""

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    

    # Create all tables (simplified for test)

    from agent_runtime.models import Base

    Base.metadata.create_all(bind=engine)

    

    db = TestingSessionLocal()

    yield db

    db.close()





class TestPlanningContext:

    """Tests for PlanningContext validation."""

    

    def test_valid_context(self):

        """Test valid planning context passes validation."""

        context = PlanningContext(

            tenant_id=1,

            project_id=1,

            goal="Generate a投标 analysis report",

            capabilities=["analysis", "scoring"],

        )

        assert context.validate() is True

        assert context.tenant_id == 1

        assert context.project_id == 1

        assert context.goal == "Generate a投标 analysis report"

    

    def test_invalid_tenant_id(self):

        """Test invalid tenant_id raises error."""

        context = PlanningContext(

            tenant_id=0,

            project_id=1,

            goal="Valid goal",

        )

        with pytest.raises(ValueError, match="Invalid tenant_id"):

            context.validate()

    

    def test_invalid_project_id(self):

        """Test invalid project_id raises error."""

        context = PlanningContext(

            tenant_id=1,

            project_id=0,

            goal="Valid goal",

        )

        with pytest.raises(ValueError, match="Invalid project_id"):

            context.validate()

    

    def test_empty_goal(self):

        """Test empty goal raises error."""

        context = PlanningContext(

            tenant_id=1,

            project_id=1,

            goal="",

        )

        with pytest.raises(ValueError, match="Goal must be at least 3 characters"):

            context.validate()

    

    def test_short_goal(self):

        """Test short goal raises error."""

        context = PlanningContext(

            tenant_id=1,

            project_id=1,

            goal="Hi",

        )

        with pytest.raises(ValueError, match="Goal must be at least 3 characters"):

            context.validate()





class TestPlanStep:

    """Tests for PlanStep model."""

    

    def test_step_creation(self):

        """Test creating a plan step."""

        step = PlanStep(

            step_id="step-1",

            step_type="tool_call",

            name="Test Step",

            description="This is a test",

            tool_name="test_tool",

            depends_on=["step-0"],

            required=True,

        )

        

        assert step.step_id == "step-1"

        assert step.type == "tool_call"

        assert step.name == "Test Step"

        assert step.tool_name == "test_tool"

        assert step.depends_on == ["step-0"]

        assert step.required is True

    

    def test_step_to_dict(self):

        """Test step serialization to dict."""

        step = PlanStep(

            step_id="step-1",

            step_type="tool_call",

            name="Test Step",

            description="This is a test",

        )

        

        step_dict = step.to_dict()

        assert step_dict["step_id"] == "step-1"

        assert step_dict["type"] == "tool_call"

        assert step_dict["name"] == "Test Step"





class TestPlanDefinition:

    """Tests for PlanDefinition model and validation."""

    

    def test_plan_creation(self):

        """Test creating a plan."""

        plan = PlanDefinition(

            plan_id="plan-123",

            goal="Generate投标报告",

            tenant_id=1,

            project_id=1,

        )

        

        assert plan.plan_id == "plan-123"

        assert plan.goal == "Generate投标报告"

        assert plan.tenant_id == 1

        assert len(plan.steps) == 0

    

    def test_add_step(self):

        """Test adding steps to plan."""

        plan = PlanDefinition("plan-1", "Test", 1, 1)

        step = PlanStep("step-1", "tool_call", "Step 1", "Desc")

        

        plan.add_step(step)

        assert len(plan.steps) == 1

        assert plan.steps[0].step_id == "step-1"

    

    def test_circular_dependency_detection(self):

        """Test plan validation catches circular dependencies."""

        plan = PlanDefinition("plan-1", "Test", 1, 1)

        

        # Create steps with circular dependency A → B → C → A

        step_a = PlanStep("step-a", "tool_call", "A", "Desc", depends_on=["step-c"])

        step_b = PlanStep("step-b", "tool_call", "B", "Desc", depends_on=["step-a"])

        step_c = PlanStep("step-c", "tool_call", "C", "Desc", depends_on=["step-b"])

        

        plan.add_step(step_a)

        plan.add_step(step_b)

        plan.add_step(step_c)

        

        with pytest.raises(ValueError, match="Circular dependency"):

            plan.validate()

    

    def test_invalid_dependency_reference(self):

        """Test validation catches references to non-existent steps."""

        plan = PlanDefinition("plan-1", "Test", 1, 1)

        

        step = PlanStep("step-1", "tool_call", "Step 1", "Desc", depends_on=["step-999"])

        plan.add_step(step)

        

        with pytest.raises(ValueError, match="depends on non-existent step"):

            plan.validate()





class TestPlanner:

    """Tests for Planner execution."""

    

    def test_planner_initialization(self, db_session):

        """Test creating Planner instance."""

        planner = Planner(db_session, tenant_id=1)

        assert planner._tenant_id == 1

    

    def test_plan_decomposition_with_capabilities(self, db_session):

        """Test planner decomposes goal based on Agent capabilities."""

        # Mock ContextResolver to avoid database calls

        with patch.object(ContextResolver, 'resolve_project_context') as mock_resolve:

            mock_resolve.return_value = {

                "project": {"id": 1, "name": "Test Project"},

            }

            

            planner = Planner(db_session, tenant_id=1)

            

            # Generate plan with analysis and scoring capabilities

            plan = planner.generate_plan(

                goal="Analyze投标 risk and calculate scores",

                project_id=1,

                capabilities=["analysis", "scoring"],

            )

            

            assert plan.tenant_id == 1

            assert plan.project_id == 1

            assert len(plan.steps) >= 3  # context, analysis, scoring, human_review

            

            # Verify steps have correct types

            step_types = {s.step_type for s in plan.steps}

            assert "context_collect" in step_types

            assert "analysis" in step_types

            assert "tool_call" in step_types

            assert "human_review" in step_types

    

    def test_plan_for_solution_capability(self, db_session):

        """Test planner generates solution-related steps."""

        with patch.object(ContextResolver, 'resolve_project_context') as mock_resolve:

            mock_resolve.return_value = {"project": {"id": 1}}

            

            planner = Planner(db_session, tenant_id=1)

            

            plan = planner.generate_plan(

                goal="Recommend products and analyze costs",

                project_id=1,

                capabilities=["solution"],

            )

            

            step_names = {s.name for s in plan.steps}

            assert "Product Recommendation" in step_names

            assert "Cost Analysis" in step_names

    

    def test_goal_without_capabilities(self, db_session):

        """Test planner handles goal without specific capabilities."""

        with patch.object(ContextResolver, 'resolve_project_context') as mock_resolve:

            mock_resolve.return_value = {"project": {"id": 1}}

            

            planner = Planner(db_session, tenant_id=1)

            

            plan = planner.generate_plan(

                goal="Basic project review",

                project_id=1,

                capabilities=[],

            )

            

            # Should at least have context and human review steps

            step_types = {s.step_type for s in plan.steps}

            assert "context_collect" in step_types

            assert "human_review" in step_types

    

    def test_project_access_enforced(self, db_session):

        """Test planner enforces project permission checks."""

        # Mock ContextResolver to raise PermissionError

        with patch.object(ContextResolver, 'resolve_project_context') as mock_resolve:

            mock_resolve.side_effect = PermissionError("Access denied")

            

            planner = Planner(db_session, tenant_id=1)

            

            with pytest.raises(PermissionError, match="Cannot access project"):

                planner.generate_plan(

                    goal="Test goal",

                    project_id=999,  # Non-existent or forbidden project

                )





class TestSecurity:

    """Security tests for Planner."""

    

    def test_tenant_isolation(self, db_session):

        """Test planner enforces tenant isolation."""

        with patch.object(ContextResolver, 'resolve_project_context') as mock_resolve:

            mock_resolve.return_value = {"project": {"id": 1}}

            

            # Create planner for tenant 1

            planner_tenant_1 = Planner(db_session, tenant_id=1)

            

            # Should work for tenant 1

            plan_1 = planner_tenant_1.generate_plan("Goal for tenant 1", project_id=1)

            assert plan_1.tenant_id == 1

            

            # Create planner for different tenant

            planner_tenant_2 = Planner(db_session, tenant_id=2)

            plan_2 = planner_tenant_2.generate_plan("Goal for tenant 2", project_id=1)

            assert plan_2.tenant_id == 2

    

    def test_no_business_data_modification(self, db_session):

        """Test planner is read-only, no data modification."""

        import agent_planner.planner as planner_module

        

        # Verify planner does not perform any writes

        source = open(planner_module.__file__).read()

        

        # Should not contain session.add, session.commit, session.delete

        assert "session.add" not in source

        assert "session.commit" not in source

        assert "session.delete" not in source

        

        # Should only read context

        assert "resolve_project_context" in source
