"""Tests for Execution Graph Runtime (Phase C-5).



Covers:

1. Node creation and state management

2. Edge dependency creation

3. Cycle detection

4. Topological sort execution order

5. Ready node calculation

6. Security (tenant isolation)



Security Constraints:

- All nodes/edges reference tenant_id

- No cross-tenant access

- Execution only proceeds with valid DAG

"""

import pytest

from datetime import datetime

from unittest.mock import Mock





from execution_graph.models import (

    Graph, Node, Edge, NodeStatus, DependencyResolver

)





class TestNode:

    """Tests for Execution Node model."""

    

    def test_node_creation(self):

        """Test creating a node with proper attributes."""

        node = Node(

            node_id="node-1",

            step_id="step-1",

            node_type="tool_call",

            name="Test Node",

            tenant_id=1,

            tool_name="get_project_context",

        )

        

        assert node.node_id == "node-1"

        assert node.step_id == "step-1"

        assert node.type == "tool_call"

        assert node.name == "Test Node"

        assert node.tenant_id == 1

        assert node.tool_name == "get_project_context"

        assert node.status == NodeStatus.CREATED

    

    def test_node_to_dict(self):

        """Test node serialization to dict."""

        node = Node(

            node_id="node-1",

            step_id="step-1",

            node_type="tool_call",

            name="Test Node",

            tenant_id=1,

        )

        node.created_at = "2026-10-13T16:00:00"

        

        node_dict = node.to_dict()

        assert node_dict["node_id"] == "node-1"

        assert node_dict["status"] == "CREATED"

        assert node_dict["created_at"] == "2026-10-13T16:00:00"





class TestEdge:

    """Tests for Edge (dependency) model."""

    

    def test_edge_creation(self):

        """Test creating a dependency edge."""

        edge = Edge(

            edge_id="edge-1",

            source_id="node-a",

            target_id="node-b",

        )

        

        assert edge.edge_id == "edge-1"

        assert edge.source_id == "node-a"

        assert edge.target_id == "node-b"





class TestGraph:

    """Tests for Execution Graph model and algorithms."""

    

    def test_graph_creation(self):

        """Test creating an empty graph."""

        graph = Graph(

            graph_id="graph-1",

            plan_id="plan-1",

            tenant_id=1,

        )

        

        assert graph.graph_id == "graph-1"

        assert graph.plan_id == "plan-1"

        assert graph.tenant_id == 1

        assert len(graph.nodes) == 0

        assert len(graph.edges) == 0

    

    def test_add_node(self):

        """Test adding nodes to graph."""

        graph = Graph("graph-1", "plan-1", 1)

        node = Node("node-1", "step-1", "tool_call", "Node 1", 1)

        

        graph.add_node(node)

        assert len(graph.nodes) == 1

        assert graph.nodes["node-1"] == node

    

    def test_add_edge(self):

        """Test adding edges (dependencies) to graph."""

        graph = Graph("graph-1", "plan-1", 1)

        

        # Add nodes

        node_a = Node("node-a", "step-a", "tool_call", "Node A", 1)

        node_b = Node("node-b", "step-b", "tool_call", "Node B", 1)

        graph.add_node(node_a)

        graph.add_node(node_b)

        

        # Add edge A → B

        edge = Edge("edge-1", "node-a", "node-b")

        graph.add_edge(edge)

        

        assert len(graph.edges) == 1

        assert graph.get_dependencies("node-b") == ["node-a"]

        assert graph.get_dependents("node-a") == ["node-b"]

    

    def test_circular_dependency_detection(self):

        """Test graph validation catches circular dependencies."""

        graph = Graph("graph-1", "plan-1", 1)

        

        # Create nodes in cycle: A → B → C → A

        node_a = Node("node-a", "step-a", "tool_call", "A", 1)

        node_b = Node("node-b", "step-b", "tool_call", "B", 1)

        node_c = Node("node-c", "step-c", "tool_call", "C", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        

        # Add cycle edges: A→B, B→C, C→A

        graph.add_edge(Edge("edge-1", "node-a", "node-b"))

        graph.add_edge(Edge("edge-2", "node-b", "node-c"))

        graph.add_edge(Edge("edge-3", "node-c", "node-a"))

        

        # Validate should detect cycle

        assert graph.validate_no_cycles() is False

    

    def test_topological_sort(self):

        """Test topological sort returns valid execution order."""

        graph = Graph("graph-1", "plan-1", 1)

        

        # Create steps with dependencies

        # order: a → b → c → d

        node_a = Node("node-a", "step-a", "tool_call", "A", 1)

        node_b = Node("node-b", "step-b", "tool_call", "B", 1)

        node_c = Node("node-c", "step-c", "tool_call", "C", 1)

        node_d = Node("node-d", "step-d", "tool_call", "D", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        graph.add_node(node_d)

        

        graph.add_edge(Edge("edge-1", "node-a", "node-b"))

        graph.add_edge(Edge("edge-2", "node-b", "node-c"))

        graph.add_edge(Edge("edge-3", "node-c", "node-d"))

        

        # Get execution order

        order = graph.topological_sort()

        

        # Order should have all nodes, dependencies before dependents

        assert len(order) == 4

        assert order.index("node-a") < order.index("node-b")

        assert order.index("node-b") < order.index("node-c")

        assert order.index("node-c") < order.index("node-d")

    

    def test_get_ready_nodes(self):

        """Test getting nodes ready for execution."""

        graph = Graph("graph-1", "plan-1", 1)

        

        node_a = Node("node-a", "step-a", "tool_call", "A", 1)

        node_b = Node("node-b", "step-b", "tool_call", "B", 1)

        node_c = Node("node-c", "step-c", "tool_call", "C", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        

        graph.add_edge(Edge("edge-1", "node-a", "node-b"))

        graph.add_edge(Edge("edge-2", "node-a", "node-c"))

        

        # Initially, only node-a is ready (no dependencies)

        ready = graph.get_ready_nodes(set())

        assert len(ready) == 1

        assert ready[0].node_id == "node-a"

        

        # After node-a completed, node_b and node_c should be ready

        ready = graph.get_ready_nodes({"node-a"})

        assert len(ready) == 2

        assert {n.node_id for n in ready} == {"node-b", "node-c"}

    

    def test_tenant_isolation_validation(self):

        """Test graph enforces tenant isolation for nodes."""

        graph = Graph("graph-1", "plan-1", tenant_id=1)

        

        node_tenant1 = Node("node-1", "step-1", "tool_call", "Node 1", tenant_id=1)

        node_tenant2 = Node("node-2", "step-2", "tool_call", "Node 2", tenant_id=2)

        

        graph.add_node(node_tenant1)

        

        # Adding node with wrong tenant should fail
        # （真实契约：add_node 插入前即 fail closed；消息为
        #  "Node tenant mismatch with graph"，正则对齐大小写）
        with pytest.raises(ValueError, match="tenant mismatch"):

            graph.add_node(node_tenant2)

        

        # Edge cross-tenant should fail

        graph2 = Graph("graph-2", "plan-1", tenant_id=1)

        node_a = Node("a", "step-a", "tool_call", "A", 1)

        node_b = Node("b", "step-b", "tool_call", "B", 1)

        node_b_tenant2 = Node("b2", "step-b", "tool_call", "B", 2)

        graph2.add_node(node_a)

        graph2.add_node(node_b)

        # 跨租户节点在 add_node 即被拒绝（fail closed，根本进入不了图）
        with pytest.raises(ValueError, match="tenant mismatch"):

            graph2.add_node(node_b_tenant2)

        # Create edge between node-a and node-b (same tenant OK)

        edge_ok = Edge("edge-ok", "a", "b")

        graph2.add_edge(edge_ok)

        # Edge referencing an unknown node must fail (fail closed)

        edge_bad = Edge("edge-bad", "a", "ghost")

        with pytest.raises(ValueError, match="not found"):

            graph2.add_edge(edge_bad)





class TestDependencyResolver:

    """Tests for DependencyResolver utility class."""

    

    def test_has_cycle_detection(self):

        """Test cycle detection utility."""

        graph = Graph("test", "plan", 1)

        

        node_a = Node("a", "step-a", "tool_call", "A", 1)

        node_b = Node("b", "step-b", "tool_call", "B", 1)

        node_c = Node("c", "step-c", "tool_call", "C", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        

        # No cycle initially

        assert DependencyResolver.has_cycle(graph) is False

        

        # Add cycle A → B → C → A

        graph.add_edge(Edge("e1", "a", "b"))

        graph.add_edge(Edge("e2", "b", "c"))

        graph.add_edge(Edge("e3", "c", "a"))

        

        # Now cycle exists

        assert DependencyResolver.has_cycle(graph) is True

    

    def test_validate_order(self):

        """Test execution order validation."""

        graph = Graph("test", "plan", 1)

        

        node_a = Node("a", "step-a", "tool_call", "A", 1)

        node_b = Node("b", "step-b", "tool_call", "B", 1)

        node_c = Node("c", "step-c", "tool_call", "C", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        

        graph.add_edge(Edge("e1", "a", "b"))

        graph.add_edge(Edge("e2", "b", "c"))

        

        # Valid order: a, b, c

        valid_order = ["a", "b", "c"]

        assert DependencyResolver.validate_order(graph, valid_order) is True

        

        # Invalid order: b, a, c (a comes after b, violates dependency)

        invalid_order = ["b", "a", "c"]

        assert DependencyResolver.validate_order(graph, invalid_order) is False

    

    def test_get_affected_nodes(self):

        """Test getting nodes affected by a change."""

        graph = Graph("test", "plan", 1)

        

        node_a = Node("a", "step-a", "tool_call", "A", 1)

        node_b = Node("b", "step-b", "tool_call", "B", 1)

        node_c = Node("c", "step-c", "tool_call", "C", 1)

        node_d = Node("d", "step-d", "tool_call", "D", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        graph.add_node(node_d)

        

        # A → B → C, A → D

        graph.add_edge(Edge("e1", "a", "b"))

        graph.add_edge(Edge("e2", "b", "c"))

        graph.add_edge(Edge("e3", "a", "d"))

        

        # Nodes affected by A: B, C, D (transitive)

        affected = DependencyResolver.get_affected_nodes(graph, "a")

        assert affected == {"b", "c", "d"}
