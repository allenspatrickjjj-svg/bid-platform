"""Tests for Phase C5-2 Agent Execution Intelligence Runtime.



Tests cover:

1. Graph Scheduler - dependency-aware execution, pause/resume, error handling

2. Node Executor - different node types, tool execution, Human Gate enforcement

3. Retry Policy - exponential backoff, max retry enforcement

4. Execution Checkpoint - crash recovery, resume capability

5. Agent Decision Loop - Observe → Evaluate → Execute → Review → Continue workflow

6. Security constraints - Tenant Isolation, Human Gate, MCP Boundary enforcement

"""

import pytest

from unittest.mock import Mock, MagicMock

from datetime import timedelta
from time_utils import utcnow



from execution_graph.models import Graph, Node, NodeStatus, Edge

from execution_runtime.scheduler import GraphScheduler

from execution_runtime.executor import NodeExecutor

from execution_runtime.retry import RetryPolicy

from execution_runtime.checkpoint import ExecutionCheckpoint

from execution_runtime.decision_loop import AgentDecisionLoop

from agent_runtime.gate import HumanGate





@pytest.fixture

def mock_db():

    """Mock database session."""

    db = Mock()

    db.commit = Mock()

    db.add = Mock()

    return db





@pytest.fixture

def mock_tenant_id():

    """Test tenant ID."""

    return 1





@pytest.fixture

def test_graph(mock_tenant_id):

    """Create a test execution graph with simple dependencies."""

    graph = Graph(

        graph_id="graph-test-001",

        plan_id="plan-test-001",

        tenant_id=mock_tenant_id

    )



    # Create nodes

    node1 = Node(

        node_id="node-001",

        step_id="step-001",

        node_type="context_collect",

        name="Collect project context",

        tenant_id=mock_tenant_id

    )



    node2 = Node(

        node_id="node-002",

        step_id="step-002",

        node_type="tool_call",

        name="Fetch bid data",

        tenant_id=mock_tenant_id,

        tool_name="bid_data_fetcher"

    )



    node3 = Node(

        node_id="node-003",

        step_id="step-003",

        node_type="analysis",

        name="Analyze bid risks",

        tenant_id=mock_tenant_id

    )



    node4 = Node(

        node_id="node-004",

        step_id="step-004",

        node_type="human_review",

        name="Review analysis results",

        tenant_id=mock_tenant_id

    )



    # Add nodes to graph

    graph.add_node(node1)

    graph.add_node(node2)

    graph.add_node(node3)

    graph.add_node(node4)



    # Add dependencies (DAG: node1 → node2 → node3 → node4)

    graph.add_edge(Edge(edge_id="edge-001", source_id="node-001", target_id="node-002"))

    graph.add_edge(Edge(edge_id="edge-002", source_id="node-002", target_id="node-003"))

    graph.add_edge(Edge(edge_id="edge-003", source_id="node-003", target_id="node-004"))



    return graph





@pytest.fixture

def mock_tool_executor():

    """Mock MCP Tool Executor."""

    executor = Mock()

    executor.execute_tool = Mock(return_value={

        "success": True,

        "data": {"items": []},

        "error": None

    })

    return executor





class TestGraphScheduler:

    """Tests for Graph Scheduler core functionality."""



    def test_tenant_isolation_enforced(self, mock_db, mock_tenant_id, test_graph):

        """Test that scheduler enforces tenant isolation."""

        scheduler = GraphScheduler(mock_db, tenant_id=mock_tenant_id)



        # Create graph with different tenant

        graph_other_tenant = Graph("graph-other", "plan-other", tenant_id=999)



        with pytest.raises(PermissionError, match="Graph belongs to different tenant"):

            scheduler.execute_graph(graph_other_tenant, task_id=1)



    def test_dependency_aware_execution(self, mock_db, mock_tenant_id, test_graph):

        """Test that scheduler executes nodes in correct dependency order."""

        scheduler = GraphScheduler(mock_db, tenant_id=mock_tenant_id)



        # Mock _execute_node to track execution order

        execution_order = []

        original_execute = scheduler._execute_node



        def track_execution(node, task_id, exec_id, state):

            execution_order.append(node.node_id)

            node.status = NodeStatus.COMPLETED



        scheduler._execute_node = track_execution



        result = scheduler.execute_graph(test_graph, task_id=1)



        # Should execute in topological order: node-001 → node-002 → node-003 → node-004

        assert result["status"] == "COMPLETED"

        assert execution_order == ["node-001", "node-002", "node-003", "node-004"]



    def test_cycle_detection(self, mock_db, mock_tenant_id, test_graph):

        """Test that scheduler detects cycles in execution graph."""

        scheduler = GraphScheduler(mock_db, tenant_id=mock_tenant_id)



        # Create graph with cycle: node-004 → node-001

        test_graph.add_edge(Edge(edge_id="edge-cycle", source_id="node-004", target_id="node-001"))



        with pytest.raises(ValueError, match="Graph contains circular dependencies"):

            scheduler.execute_graph(test_graph, task_id=1)



    def test_pause_resume_execution(self, mock_db, mock_tenant_id, test_graph):

        """Test pause and resume functionality."""

        scheduler = GraphScheduler(mock_db, tenant_id=mock_tenant_id)



        # Track execution

        execution_steps = []



        def track_execution(node, task_id, exec_id, state):

            execution_steps.append(node.node_id)

            if node.node_id == "node-002":

                # Pause after node-002

                state["paused"] = True

            node.status = NodeStatus.COMPLETED



        scheduler._execute_node = track_execution



        # Start execution - should pause at node-002

        result = scheduler.execute_graph(test_graph, task_id=1)



        assert result["status"] == "PAUSED"

        assert execution_steps == ["node-001", "node-002"]



        # Resume execution

        resumed = scheduler.resume_execution(result["execution_id"])

        assert resumed["paused"] == False

        assert resumed["status"] == "RUNNING"



    def test_human_gate_enforcement(self, mock_db, mock_tenant_id, test_graph):

        """Test that scheduler pauses at HUMAN_GATE steps."""

        scheduler = GraphScheduler(mock_db, tenant_id=mock_tenant_id)



        # Mock execute node to mark human_review as WAITING_HUMAN

        def mock_execute(node, task_id, exec_id, state):

            if node.node_type == "human_review":

                node.status = NodeStatus.WAITING_HUMAN

            else:

                node.status = NodeStatus.COMPLETED

            node.completed_at = utcnow().isoformat()



        scheduler._execute_node = mock_execute



        result = scheduler.execute_graph(test_graph, task_id=1)



        # Should pause at human_review step

        assert result["status"] == "WAITING_HUMAN"





class TestNodeExecutor:

    """Tests for Node Executor functionality."""



    def test_execute_all_node_types(self, mock_db, mock_tenant_id):

        """Test executing all node types successfully."""

        executor = NodeExecutor(mock_db, tenant_id=mock_tenant_id)



        # Test context node

        context_node = Node(

            node_id="test-context",

            step_id="step-context",

            node_type="context_collect",

            name="Test context",

            tenant_id=mock_tenant_id

        )



        result = executor.execute_node(context_node, execution_id="exec-test")

        assert result.status == NodeStatus.COMPLETED



        # Test business validation node

        validate_node = Node(

            node_id="test-validate",

            step_id="step-validate",

            node_type="business_validate",

            name="Test validation",

            tenant_id=mock_tenant_id

        )



        result = executor.execute_node(validate_node, execution_id="exec-test")

        assert result.status == NodeStatus.COMPLETED



    def test_human_review_node_enforces_waiting_human(self, mock_db, mock_tenant_id):

        """Test that human_review node enters WAITING_HUMAN state."""

        executor = NodeExecutor(mock_db, tenant_id=mock_tenant_id)



        review_node = Node(

            node_id="test-review",

            step_id="step-review",

            node_type="human_review",

            name="Test review",

            tenant_id=mock_tenant_id,

            tool_name="human_gate"

        )



        result = executor.execute_node(review_node, execution_id="exec-test")

        assert result.status == NodeStatus.WAITING_HUMAN

        assert result.is_ai_generated == True

        assert result.requires_human_review == True



    def test_tenant_isolation_enforced(self, mock_db, mock_tenant_id):

        """Test node executor enforces tenant isolation."""

        executor = NodeExecutor(mock_db, tenant_id=mock_tenant_id)



        # Node belongs to different tenant

        node = Node(

            node_id="test-node",

            step_id="step-test",

            node_type="tool_call",

            name="Test node",

            tenant_id=999,  # Different tenant

            tool_name="test_tool"

        )



        with pytest.raises(PermissionError, match="Node belongs to different tenant"):

            executor.execute_node(node, execution_id="exec-test")





class TestRetryPolicy:

    """Tests for Retry Policy functionality."""



    def test_exponential_backoff(self):

        """Test retry policy uses exponential backoff."""

        policy = RetryPolicy(max_retry=3, base_delay_seconds=1.0, max_delay_seconds=10.0)



        # First retry should be ~1s, second ~2s, third ~4s

        assert policy.calculate_delay(0) == 1.0

        assert policy.calculate_delay(1) == 2.0

        assert policy.calculate_delay(2) == 4.0



        # Should not exceed max delay

        assert policy.calculate_delay(10) == 10.0



    def test_max_retries_exhausted(self):

        """Test that retry policy stops after max retries."""

        policy = RetryPolicy(max_retry=2, base_delay_seconds=1.0)



        assert policy.can_retry(0) == True

        assert policy.can_retry(1) == True

        assert policy.can_retry(2) == False  # Exceeded max retries



    def test_retry_tracking(self):

        """Test that retry policy tracks attempts correctly."""

        policy = RetryPolicy(max_retry=5)



        assert policy.get_attempt_count("node-001") == 0



        entry = policy.record_attempt("node-001", "Test failure")

        assert policy.get_attempt_count("node-001") == 1

        assert entry["attempt"] == 1



        entry = policy.record_attempt("node-001", "Test failure")

        assert policy.get_attempt_count("node-001") == 2

        assert entry["attempt"] == 2





@pytest.fixture
def checkpoint_db():
    """真实内存 SQLite 会话。

    REPAIR-47A-35 起检查点本体已落库（execution_checkpoints 表），
    原来的 Mock() 会话无法完成 save -> load 往返，会让这两条用例
    退化成「断言 Mock 自己」。改为真实会话后同时覆盖了持久化路径。
    """
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import models  # noqa: F401  确保 Base.metadata 完整注册
    from database import Base
    from models import Tenant

    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # 与 application 连接一致地强制外键，否则租户 FK 形同虚设。
    @event.listens_for(tmp_engine, "connect")
    def _fk_on(dbapi_connection, connection_record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=tmp_engine)
    db = sessionmaker(bind=tmp_engine, expire_on_commit=False)()
    tenant = Tenant(code="ckpt-test", name="ckpt-test")
    db.add(tenant)
    db.commit()
    db.info["tenant_id"] = tenant.id

    yield db

    db.close()
    tmp_engine.dispose()

class TestExecutionCheckpoint:

    """Tests for Execution Checkpoint functionality."""



    def test_create_and_resume_checkpoint(self, checkpoint_db, test_graph):

        """Test creating and resuming from checkpoint."""

        checkpoint = ExecutionCheckpoint(checkpoint_db, tenant_id=checkpoint_db.info["tenant_id"])



        state = {

            "execution_id": "exec-test-001",

            "graph_id": test_graph.graph_id,

            "status": "RUNNING",

            "completed_nodes": {"node-001", "node-002"},

            "failed_nodes": {},

            "paused": False,

            "started_at": utcnow().isoformat(),

        }



        # Save checkpoint

        saved = checkpoint.save_checkpoint(

            execution_id=state["execution_id"],

            graph_id=state["graph_id"],

            completed_nodes=list(state["completed_nodes"]),

            pending_nodes=[],

            failed_nodes=state["failed_nodes"]

        )



        # Load checkpoint

        loaded = checkpoint.load_checkpoint("exec-test-001")



        assert loaded is not None

        assert loaded["execution_id"] == "exec-test-001"



    def test_crash_recovery(self, checkpoint_db, test_graph):

        """Test checkpoint-based crash recovery."""

        checkpoint = ExecutionCheckpoint(checkpoint_db, tenant_id=checkpoint_db.info["tenant_id"])



        # Save checkpoint at mid-execution

        checkpoint.save_checkpoint(

            execution_id="exec-crash-test",

            graph_id=test_graph.graph_id,

            completed_nodes=["node-001", "node-002"],

            pending_nodes=["node-003", "node-004"],

            failed_nodes={}

        )



        # Simulate crash - recovery should start from completed nodes

        recovered = checkpoint.load_checkpoint("exec-crash-test")



        # Check recovery state

        assert recovered is not None





class TestAgentDecisionLoop:

    """Tests for Agent Decision Loop workflow."""



    def test_loop_phases(self, mock_db, mock_tenant_id):

        """Test that decision loop runs all phases: Observe → Evaluate → Execute → Review."""

        loop = AgentDecisionLoop(mock_db, tenant_id=mock_tenant_id, max_iterations=1)



        # Mock internal methods to avoid real execution

        loop._observe = Mock(return_value={"project": "test"})

        loop._evaluate = Mock(return_value=Mock(plan_id="plan-test", steps=[]))

        loop._plan_to_graph = Mock(return_value=Mock())

        loop._execute = Mock(return_value={"status": "COMPLETED"})

        loop._review = Mock(return_value={
            "status": "WAITING_HUMAN",
            "human_gate": {"status": "PENDING", "is_ai_generated": True, "requires_human_review": True},
        })



        result = loop.run(goal="Test goal", project_id=1)



        assert result["status"] == "WAITING_HUMAN"

        assert result["iteration"] == 1

        loop._observe.assert_called_once()

        loop._evaluate.assert_called_once()

        loop._execute.assert_called_once()

        loop._review.assert_called_once()



    def test_iteration_limit_enforced(self, mock_db, mock_tenant_id):

        """Test that iteration limit prevents infinite loops."""

        loop = AgentDecisionLoop(mock_db, tenant_id=mock_tenant_id, max_iterations=2)



        # Make all phases succeed

        loop._observe = Mock(return_value={})

        loop._evaluate = Mock(return_value=Mock(steps=[], plan_id="plan-test"))

        loop._plan_to_graph = Mock(return_value=Mock())

        loop._execute = Mock(return_value={"status": "COMPLETED"})

        loop._review = Mock(return_value={
            "status": "WAITING_HUMAN",
            "human_gate": {"status": "PENDING", "is_ai_generated": True, "requires_human_review": True},
        })



        # Should fail on third iteration

        with pytest.raises(ValueError, match="Max iterations \\(2\\) exceeded"):

            for i in range(3):

                loop.run(goal="Loop test", project_id=1, request_id=f"req-{i}")



    def test_loop_detection(self, mock_db, mock_tenant_id):

        """Test that loop detection prevents repeated goals."""

        loop = AgentDecisionLoop(mock_db, tenant_id=mock_tenant_id, max_iterations=10)



        # First iteration

        loop._observe = Mock(return_value={})

        loop._evaluate = Mock(return_value=Mock(steps=[], plan_id="plan-test"))

        loop._plan_to_graph = Mock(return_value=Mock())

        loop._execute = Mock(return_value={"status": "COMPLETED"})

        loop._review = Mock(return_value={"status": "WAITING_HUMAN"})



        # Simulate same goal being repeated

        loop._loop_history = ["observe", "evaluate", "plan_to_graph", "execute", "review"]

        loop._loop_history.append("goal:Test goal")



        with pytest.raises(ValueError, match="Loop detected"):

            loop._check_loop_detection("Test goal")



    def test_token_budget_enforcement(self, mock_db, mock_tenant_id):

        """Test that token budget is enforced."""

        loop = AgentDecisionLoop(

            mock_db,

            tenant_id=mock_tenant_id,

            max_token_budget=100,

            max_iterations=10

        )



        # Add tokens used

        loop._total_tokens = 90



        # Should fail when exceeding budget

        with pytest.raises(ValueError, match="Token budget \\(100\\) exceeded"):

            loop._check_budget(20)  # 90 + 20 = 110 > 100
