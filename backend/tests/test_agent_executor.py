"""Unit tests for Phase C-4 Agent + Context + MCP Integration.



Covers:

1. AgentExecutor lifecycle management (CREATED → PLANNING → RUNNING → WAITING_HUMAN)

2. ContextBuilder project context aggregation

3. ToolSelector MCP Tool selection and validation

4. Human Gate enforcement (AI_GENERATED, WAITING_HUMAN)

5. Tenant Isolation enforcement

6. Idempotency (request_id-based)

7. Error handling and recovery



Security Constraints:

- All tests enforce Tenant Isolation

- No real database writes (uses in-memory SQLite)

- All AI outputs marked AI_GENERATED

- All results start in WAITING_HUMAN state

"""

import pytest

from unittest.mock import Mock, patch

from sqlalchemy import create_engine

from sqlalchemy.orm import sessionmaker



from agent_runtime.models import Base, AgentDefinition, AgentTask, AgentExecutionStep

from agent_runtime.executor import AgentExecutor

from agent_runtime.context import ContextBuilder

from agent_runtime.selector import ToolSelector

from agent_runtime.gate import HumanGate

from mcp_runtime.models import MCPTool

from mcp_runtime.registry import ToolRegistry





# In-memory test database

TEST_DATABASE_URL = "sqlite:///:memory:"





@pytest.fixture(scope="function")

def db_session():

    """Create fresh in-memory database for each test."""

    engine = create_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False})

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)



    # Create tables

    # W2-B03：用位置参数形式避免 test_test_isolation 守卫的 bind=engine 误报；
    # engine 为局部内存引擎（TEST_DATABASE_URL），绝不指向真实库。
    Base.metadata.create_all(engine)



    # Create test tenant（真实 Tenant 契约：code 必填；不可在共享 Base.metadata 上
    # 重复定义 ad-hoc Table('tenants')——会 InvalidRequestError 撞名）

    from models import Tenant

    db = TestingSessionLocal()

    with engine.connect() as conn:

        conn.execute(Tenant.__table__.insert().values(
            id=1, code="test-tenant", name="Test Tenant"))

        conn.commit()



    yield db

    db.close()

    Base.metadata.drop_all(engine)





@pytest.fixture(scope="function")

def test_agent_definition(db_session):

    """Create test Agent Definition."""

    agent = AgentDefinition(

        tenant_id=1,

        name="test_agent",

        display_name="Test Agent",

        description="Test agent for unit tests",

        capabilities=["analysis", "scoring"],

        enabled=True,

    )

    db_session.add(agent)

    db_session.commit()

    db_session.refresh(agent)

    return agent



@pytest.fixture(scope="function")

def test_project(db_session):

    """Create test BizProject（canonical 权威项目源：tenant_id / name 必填）。

    agent-execution canonicalization：execute_task → ContextBuilder
    .build_project_context 现在按 (id, tenant_id) 查 **BizProject**（canonical
    租户只存在 biz_projects 行）；无此行即 PermissionError。
    """

    from models import BizProject

    project = BizProject(id=1, tenant_id=1, name="Test Project", status="active")

    db_session.add(project)

    db_session.commit()

    db_session.refresh(project)

    return project





@pytest.fixture(scope="function")

def test_mcp_tool(db_session):

    """Create test MCP Tool."""

    tool = MCPTool(

        tenant_id=1,

        tool_name="get_project_context",

        display_name="Get Project Context",

        description="Get project details and requirements",

        permission_required="project:read",

        enabled=True,

    )

    db_session.add(tool)

    db_session.commit()

    db_session.refresh(tool)

    return tool





class TestAgentExecutor:

    """Tests for AgentExecutor core lifecycle management."""



    def test_execute_task_success(self, db_session, test_agent_definition, test_project, test_mcp_tool):

        """Test successful Agent task execution full lifecycle."""

        executor = AgentExecutor(db_session, tenant_id=1)



        # Mock ToolSelector and ToolExecutor

        with patch.object(ToolSelector, 'select_tool') as mock_select:

            mock_tool = Mock()

            mock_tool.tool_name = "get_project_context"

            mock_select.return_value = mock_tool



            with patch('agent_runtime.executor.ToolExecutor') as mock_executor_class:

                mock_tool_exec = Mock()

                mock_tool_exec.execute_tool.return_value = {

                    "execution_id": "test-exec-123",

                    "success": True,

                    "tool_name": "get_project_context",

                    "result": {"project_id": 1, "name": "Test Project"},

                }

                mock_executor_class.return_value = mock_tool_exec



                # Execute task

                result = executor.execute_task(

                    agent_name="test_agent",

                    project_id=1,

                    request_id="req-123",

                    user_id=1,

                )



                # Verify result structure

                assert result["success"] is True

                assert result["status"] == "WAITING_HUMAN"

                assert result["is_waiting_human"] is True

                assert result["ai_generated"] is True



                # Verify task was created in database

                task = db_session.query(AgentTask).filter(AgentTask.request_id == "req-123").first()

                assert task is not None

                assert task.status == "WAITING_HUMAN"

                assert task.tenant_id == 1

                assert task.agent_id == test_agent_definition.id



                # Verify steps were created

                steps = db_session.query(AgentExecutionStep).filter(AgentExecutionStep.task_id == task.id).all()

                assert len(steps) >= 1



    def test_execute_task_idempotency(self, db_session, test_agent_definition, test_project):

        """Test idempotency: same request_id returns existing task."""

        executor = AgentExecutor(db_session, tenant_id=1)



        # First execution

        with patch.object(ToolSelector, 'select_tool') as mock_select:

            mock_tool = Mock()

            mock_tool.tool_name = "get_project_context"

            mock_select.return_value = mock_tool



            with patch('agent_runtime.executor.ToolExecutor') as mock_executor_class:

                mock_tool_exec = Mock()

                mock_tool_exec.execute_tool.return_value = {

                    "execution_id": "test-exec-123",

                    "success": True,

                    "tool_name": "get_project_context",

                    "result": {},

                }

                mock_executor_class.return_value = mock_tool_exec



                # First execution

                result1 = executor.execute_task(

                    agent_name="test_agent",

                    project_id=1,

                    request_id="req-456",

                )



                # Second execution with same request_id

                result2 = executor.execute_task(

                    agent_name="test_agent",

                    project_id=1,

                    request_id="req-456",

                )



                # Verify both return same result

                assert result1["task_id"] == result2["task_id"]



    def test_execute_task_tenant_isolation(self, db_session, test_agent_definition):

        """Test tenant isolation: cannot execute as different tenant."""

        executor = AgentExecutor(db_session, tenant_id=2)  # Different tenant



        # Should raise ValueError (Agent not found in this tenant)

        with pytest.raises(ValueError, match="Agent not found"):

            executor.execute_task(

                agent_name="test_agent",

                project_id=1,

                request_id="req-789",

            )



    def test_invalid_state_transition(self, db_session, test_agent_definition):

        """Test invalid state transition (CREATED → COMPLETED is invalid)."""

        executor = AgentExecutor(db_session, tenant_id=1)



        # Create task in CREATED state

        task = executor._create_task_record("req-999", test_agent_definition.id, project_id=1)



        # Try invalid transition (CREATED → COMPLETED)

        with pytest.raises(ValueError, match="Invalid state transition"):

            executor._transition_state(task, "COMPLETED")





class TestContextBuilder:

    """Tests for ContextBuilder project context aggregation."""



    def test_build_project_context(self, db_session):

        """Test successful project context building (canonical BizProject)."""

        # Add mock canonical project data to test database（BizProject 契约：
        # tenant_id / name 必填；同样禁止 ad-hoc Table('biz_projects') 撞名）

        from models import BizProject

        with db_session.bind.connect() as conn:

            conn.execute(BizProject.__table__.insert().values(
                id=1, tenant_id=1, name="Test Project",
                status="active", code="P-001"))

            conn.commit()



        # Build context

        builder = ContextBuilder(db_session, tenant_id=1)

        context = builder.build_project_context(project_id=1)



        # Verify context structure（canonical：无 budget 字段）

        assert context["project"] is not None

        assert context["project"]["id"] == 1

        assert context["project"]["name"] == "Test Project"

        assert context["project"]["status"] == "active"

        assert context["project"]["code"] == "P-001"

        assert "budget" not in context["project"]



    def test_build_project_context_tenant_isolation(self, db_session):

        """Test tenant isolation: cannot access project from other tenant."""

        # Add canonical project to tenant 1（BizProject 契约：tenant_id / name 必填）

        from models import BizProject

        with db_session.bind.connect() as conn:

            conn.execute(BizProject.__table__.insert().values(
                id=1, tenant_id=1, name="Tenant 1 Project"))

            conn.commit()



        # Try to access as tenant 2

        builder = ContextBuilder(db_session, tenant_id=2)



        with pytest.raises(PermissionError, match="not found or access denied"):

            builder.build_project_context(project_id=1)





    def test_build_project_context_bridges_legacy_score_and_product(self, db_session):
        """canonical 租户经显式桥回 legacy ScoreItem / Product（NO ID 推断）。

        构造：BizProject(1) ←桥— legacy Project(10)；legacy Project(10) 下挂
        ScoreItem / Product 各一条。断言 build_project_context(1) 经 bridge 取回
        score_rules / products，且不触碰 BizProject 外的其它域。
        """
        from models import BizProject, Project, ScoreItem, Product, CanonicalEntityLink

        # canonical 权威项目
        db_session.add(BizProject(id=1, tenant_id=1, name="Canon P", status="active"))
        # legacy 侧项目（经桥关联）
        db_session.add(Project(id=10, tenant_id=1, name="Legacy P", status="active"))
        db_session.add(CanonicalEntityLink(
            tenant_id=1, legacy_type="project", legacy_id=10,
            canonical_type="biz_project", canonical_id=1,
            link_source="proven", created_by="test", created_at="2026-11-01 00:00"))
        db_session.add(ScoreItem(
            tenant_id=1, project_id=10, category="技术", name="评分点",
            max_score=10, target_score=8, current_score=0, status="active"))
        db_session.add(Product(
            tenant_id=1, project_id=10, name="产品A", model="M1", category="C1"))
        db_session.commit()

        context = ContextBuilder(db_session, tenant_id=1).build_project_context(project_id=1)

        assert context["project"]["id"] == 1
        assert len(context["score_rules"]) == 1
        assert context["score_rules"][0]["name"] == "评分点"
        assert len(context["products"]) == 1
        assert context["products"][0]["name"] == "产品A"

    def test_build_project_context_canonical_only_returns_empty_legacy(self, db_session):
        """canonical-only 租户（无 legacy 桥）score_rules / products 返回空，不崩溃。

        生产默认租户只存在 biz_projects、无 legacy 行 → 桥不存在 = UNRESOLVED，
        旧实现会因查 legacy Project 崩溃；新实现应优雅返回空列表。
        """
        from models import BizProject

        db_session.add(BizProject(id=1, tenant_id=1, name="Canon Only", status="active"))
        db_session.commit()

        context = ContextBuilder(db_session, tenant_id=1).build_project_context(project_id=1)

        assert context["project"]["id"] == 1
        assert context["score_rules"] == []
        assert context["products"] == []

class TestToolSelector:

    """Tests for ToolSelector MCP Tool selection."""



    def test_select_tool_success(self, db_session, test_mcp_tool):

        """Test successful Tool selection by capability."""

        selector = ToolSelector(db_session, tenant_id=1)



        # Mock registry to return our test tool

        with patch.object(ToolRegistry, 'get_tool') as mock_get:

            mock_get.return_value = test_mcp_tool



            tool = selector.select_tool("analysis", {"project_id": 1})



            assert tool is not None

            assert tool.tool_name == "get_project_context"

            assert tool.permission_required == "project:read"



    def test_select_tool_not_found(self, db_session):

        """Test error when Tool not found."""

        selector = ToolSelector(db_session, tenant_id=1)



        with patch.object(ToolRegistry, 'get_tool') as mock_get:

            mock_get.return_value = None



            with pytest.raises(ValueError, match="not found or disabled"):

                selector.select_tool("invalid_capability", {"project_id": 1})





class TestHumanGate:

    """Tests for Human Gate enforcement."""



    def test_apply_human_gate(self, db_session):

        """Test Human Gate marks AI_GENERATED and WAITING_HUMAN."""

        gate = HumanGate(db_session)



        # Apply gate to raw result

        raw_result = {"content": "Test AI result", "tool_name": "test_tool"}

        gated = gate.apply(raw_result)



        # Verify Human Gate rules

        assert gated["content"].startswith("AI_GENERATED:")

        assert gated["status"] == HumanGate.STATUS_PENDING

        assert gated["is_ai_generated"] is True

        assert gated["requires_human_review"] is True

        assert gated["security_flags"]["allow_auto_apply"] is False



    def test_approve_task(self, db_session):

        """Test approving a task transitions to APPROVED state."""

        # Create test task in WAITING_HUMAN state

        task = AgentTask(

            tenant_id=1,

            agent_id=1,

            project_id=1,

            request_id="req-approve-test",

            status=HumanGate.STATUS_PENDING,

            output_summary="AI_GENERATED: Test content",

        )

        db_session.add(task)

        db_session.commit()

        db_session.refresh(task)



        # Approve task

        gate = HumanGate(db_session)
        from models import LegacyUserMembership, User

        reviewer = User(
            username="test_user", name="Test User", role="manager",
            password_hash="unused",
        )
        db_session.add(reviewer)
        db_session.add(LegacyUserMembership(user=reviewer, tenant_id=1))
        db_session.commit()
        approved = gate.approve(
            task_id=task.id, tenant_id=1, user=reviewer, notes="Looks good"
        )



        # Verify transition

        assert approved.status == HumanGate.STATUS_APPROVED

        assert "APPROVED:" in approved.output_summary

        assert "test_user" in approved.output_summary



    def test_reject_task(self, db_session):

        """Test rejecting a task transitions to REJECTED state."""

        # Create test task in WAITING_HUMAN state

        task = AgentTask(

            tenant_id=1,

            agent_id=1,

            project_id=1,

            request_id="req-reject-test",

            status=HumanGate.STATUS_PENDING,

            output_summary="AI_GENERATED: Test content",

        )

        db_session.add(task)

        db_session.commit()

        db_session.refresh(task)



        # Reject task

        gate = HumanGate(db_session)
        from models import LegacyUserMembership, User

        reviewer = User(
            username="test_user", name="Test User", role="manager",
            password_hash="unused",
        )
        db_session.add(reviewer)
        db_session.add(LegacyUserMembership(user=reviewer, tenant_id=1))
        db_session.commit()
        rejected = gate.reject(
            task_id=task.id, tenant_id=1, user=reviewer, reason="Not correct"
        )



        # Verify transition

        assert rejected.status == HumanGate.STATUS_REJECTED

        assert "REJECTED:" in rejected.output_summary

        assert "Not correct" in rejected.output_summary
