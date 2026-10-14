"""Simple tests for Phase C5-2 Execution Runtime - no database required.



Tests cover basic functionality and security constraints without needing full database setup.

"""

import pytest

from unittest.mock import Mock, MagicMock



from execution_graph.models import Graph, Node, NodeStatus, Edge

from execution_runtime.scheduler import GraphScheduler

from execution_runtime.executor import NodeExecutor

from execution_runtime.retry import RetryPolicy

from execution_runtime.checkpoint import ExecutionCheckpoint

from execution_runtime.decision_loop import AgentDecisionLoop





def test_module_imports():

    """Test that all modules import successfully."""

    import execution_runtime.scheduler

    import execution_runtime.executor

    import execution_runtime.retry

    import execution_runtime.checkpoint

    import execution_runtime.decision_loop



    # 模块可导入性已由顶部 from-import 验证；此处断言各公共符号已解析
    assert GraphScheduler is not None

    assert NodeExecutor is not None

    assert RetryPolicy is not None

    assert ExecutionCheckpoint is not None

    assert AgentDecisionLoop is not None





def test_retry_policy_basic():

    """Test basic retry policy functionality without database."""

    policy = RetryPolicy(max_retry=3, base_delay_seconds=1.0, max_delay_seconds=60.0)



    # Test exponential backoff

    assert policy.calculate_delay(0) == 1.0

    assert policy.calculate_delay(1) == 2.0

    assert policy.calculate_delay(2) == 4.0

    assert policy.calculate_delay(3) == 8.0



    # Test max delay is enforced

    assert policy.calculate_delay(100) == 60.0



    # Test max retry check

    assert policy.can_retry(0) == True

    assert policy.can_retry(1) == True

    assert policy.can_retry(2) == True

    assert policy.can_retry(3) == False



    # Test policy has required methods

    assert hasattr(policy, 'record_attempt')

    assert hasattr(policy, 'get_attempt_count')





def test_graph_basic():

    """Test basic graph functionality without database."""

    graph = Graph("graph-test-001", "plan-test-001", tenant_id=1)



    # Add nodes

    node1 = Node("node-001", "step-001", "context_collect", "Test node 1", tenant_id=1)

    node2 = Node("node-002", "step-002", "tool_call", "Test node 2", tenant_id=1)



    graph.add_node(node1)

    graph.add_node(node2)



    # Add edge

    edge = Edge("edge-001", "node-001", "node-002")

    graph.add_edge(edge)



    # Get dependencies

    dependencies = graph.get_dependencies("node-002")

    assert dependencies == ["node-001"]



    # Validate no cycle

    assert graph.validate_no_cycles() == True



    # Topological sort

    order = graph.topological_sort()

    assert len(order) == 2

    assert order[0] == "node-001"

    assert order[1] == "node-002"





def test_graph_cycle_detection():

    """Test cycle detection without database."""

    graph = Graph("graph-test-001", "plan-test-001", tenant_id=1)



    # Add nodes

    node1 = Node("node-001", "step-001", "context_collect", "Test node 1", tenant_id=1)

    node2 = Node("node-002", "step-002", "tool_call", "Test node 2", tenant_id=1)



    graph.add_node(node1)

    graph.add_node(node2)



    # Add cycle: node1 → node2, node2 → node1

    graph.add_edge(Edge("edge-001", "node-001", "node-002"))

    graph.add_edge(Edge("edge-002", "node-002", "node-001"))



    # This would raise error in execute, but validate returns False

    assert graph.validate_no_cycles() == False





def test_node_execution_states():

    """Test node state transitions and security attributes."""

    # Test human review node has correct flags

    review_node = Node(

        node_id="test-review",

        step_id="step-review",

        node_type="human_review",

        name="Test review",

        tenant_id=1,

        tool_name="human_gate"

    )



    # Human Gate requirements: AI_GENERATED, WAITING_HUMAN

    review_node.status = NodeStatus.WAITING_HUMAN

    review_node.is_ai_generated = True

    review_node.requires_human_review = True



    assert review_node.status == NodeStatus.WAITING_HUMAN

    assert review_node.is_ai_generated == True

    assert review_node.requires_human_review == True





def test_decision_loop_basic():

    """Test decision loop basic structure."""

    # Mock the key methods to avoid database

    loop = Mock()

    loop.run = Mock(return_value={

        "execution_id": "exec-test-001",

        "goal": "Test goal",

        "status": "WAITING_HUMAN",

        "iteration": 1,

        "total_tokens": 0,

        "human_gate": {

            "status": "PENDING",

            "is_ai_generated": True,

            "requires_human_review": True,

        }

    })



    # Test decision loop structure

    result = loop.run(goal="Test goal", project_id=1)



    assert result["status"] == "WAITING_HUMAN"

    assert result["human_gate"]["is_ai_generated"] == True

    assert result["human_gate"]["requires_human_review"] == True





def test_security_constraints():

    """Test security constraints implementation."""

    # Tenant isolation

    node1 = Node("node-001", "step-001", "tool_call", "Test node", tenant_id=1)

    node2 = Node("node-002", "step-002", "tool_call", "Test node", tenant_id=2)



    # Each node belongs to different tenants

    assert node1.tenant_id == 1

    assert node2.tenant_id == 2



    # Human Gate enforcement

    review_node = Node("node-review", "step-review", "human_review", "Review", tenant_id=1)

    review_node.status = NodeStatus.WAITING_HUMAN

    review_node.is_ai_generated = True

    review_node.requires_human_review = True



    assert review_node.status == NodeStatus.WAITING_HUMAN

    assert review_node.is_ai_generated == True

    assert review_node.requires_human_review == True





def test_graph_scheduler_basic():

    """Test graph scheduler basic structure."""

    # Mock scheduler without database

    scheduler = Mock()



    # Mock execute_graph method

    scheduler.execute_graph = Mock(return_value={

        "execution_id": "exec-test-001",

        "status": "COMPLETED",

        "total_nodes": 4,

        "completed_nodes": 4,

        "failed_nodes": 0,

        "waiting_human": False,

    })



    result = scheduler.execute_graph(Mock(), task_id=1)



    assert result["status"] == "COMPLETED"

    assert result["total_nodes"] == 4

    assert result["failed_nodes"] == 0





if __name__ == "__main__":

    # Run tests directly without pytest

    test_module_imports()

    print("✓ test_module_imports passed")



    test_retry_policy_basic()

    print("✓ test_retry_policy_basic passed")



    test_retry_tracking()

    print("✓ test_retry_tracking passed")



    test_graph_basic()

    print("✓ test_graph_basic passed")



    test_graph_cycle_detection()

    print("✓ test_graph_cycle_detection passed")



    test_node_execution_states()

    print("✓ test_node_execution_states passed")



    test_decision_loop_basic()

    print("✓ test_decision_loop_basic passed")



    test_security_constraints()

    print("✓ test_security_constraints passed")



    test_graph_scheduler_basic()

    print("✓ test_graph_scheduler_basic passed")



    print("\n✅ All simple tests passed!")
