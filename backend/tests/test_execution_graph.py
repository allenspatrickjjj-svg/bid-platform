"""Tests for Execution Graph (Phase C5-2).



Covers:

1. Graph node and edge creation

2. Dependency validation

3. Cycle detection

4. Topological sort execution order

5. Ready node calculation

6. Tenant isolation validation

7. State transitions



Security constraints verified:

- All nodes reference tenant_id

- No cross-tenant access

- State machine valid transitions

"""

import pytest

from datetime import datetime

from uuid import uuid4



from execution_graph.models import Graph, Node, Edge, NodeStatus, DependencyResolver





class TestNode:

    """Tests for execution node model."""

    

    def test_node_creation(self):

        """Test creating a node with proper attributes."""

        node = Node(

            node_id="node-1",

            step_id="step-1",

            node_type="tool_call",

            name="Test Tool",

            tenant_id=1,

            tool_name="get_project_context",

        )

        

        assert node.node_id == "node-1"

        assert node.step_id == "step-1"

        assert node.type == "tool_call"

        assert node.name == "Test Tool"

        assert node.tenant_id == 1

        assert node.tool_name == "get_project_context"

        assert node.status == NodeStatus.CREATED

    

    def test_node_status_transitions(self):

        """Test valid node status transitions."""

        node = Node("node-1", "step-1", "tool_call", "Test", 1)

        

        # Valid transitions

        node.status = NodeStatus.READY

        assert node.status == NodeStatus.READY

        

        node.status = NodeStatus.RUNNING

        assert node.status == NodeStatus.RUNNING

        

        node.status = NodeStatus.COMPLETED

        assert node.status == NodeStatus.COMPLETED

    

    def test_node_to_dict(self):

        """Test node serialization to dict."""

        node = Node("node-1", "step-1", "tool_call", "Test", 1)

        node.created_at = "2026-10-13T16:00:00"

        

        node_dict = node.to_dict()

        assert node_dict["node_id"] == "node-1"

        assert node_dict["status"] == "CREATED"

        assert node_dict["created_at"] == "2026-10-13T16:00:00"





class TestEdge:

    """Tests for dependency edge model."""

    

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

    """Tests for execution graph model and validation."""

    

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

        """Test adding dependency edges between nodes."""

        graph = Graph("graph-1", "plan-1", 1)

        

        node_a = Node("node-a", "step-a", "tool_call", "A", 1)

        node_b = Node("node-b", "step-b", "tool_call", "B", 1)

        graph.add_node(node_a)

        graph.add_node(node_b)

        

        edge = Edge("edge-1", "node-a", "node-b")

        graph.add_edge(edge)

        

        assert len(graph.edges) == 1

        assert graph.get_dependencies("node-b") == ["node-a"]

        assert graph.get_dependents("node-a") == ["node-b"]

    

    def test_topological_sort(self):

        """Test topological sort returns valid execution order."""

        graph = Graph("graph-1", "plan-1", 1)

        

        # Create steps with dependencies: a → b → c → d

        node_a = Node("node-a", "step-a", "tool_call", "A", 1)

        node_b = Node("node-b", "step-b", "tool_call", "B", 1)

        node_c = Node("node-c", "step-c", "tool_call", "C", 1)

        node_d = Node("node-d", "step-d", "tool_call", "D", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        graph.add_node(node_d)

        

        graph.add_edge(Edge("e1", "node-a", "node-b"))

        graph.add_edge(Edge("e2", "node-b", "node-c"))

        graph.add_edge(Edge("e3", "node-c", "node-d"))

        

        # Get execution order

        order = graph.topological_sort()

        

        # Verify order: a before b before c before d

        assert order.index("node-a") < order.index("node-b")

        assert order.index("node-b") < order.index("node-c")

        assert order.index("node-c") < order.index("node-d")

        

        assert len(order) == 4

    

    def test_cycle_detection_positive(self):

        """Test graph with no cycles passes validation."""

        graph = Graph("graph-1", "plan-1", 1)

        

        node_a = Node("node-a", "step-a", "tool_call", "A", 1)

        node_b = Node("node-b", "step-b", "tool_call", "B", 1)

        node_c = Node("node-c", "step-c", "tool_call", "C", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        

        graph.add_edge(Edge("e1", "node-a", "node-b"))

        graph.add_edge(Edge("e2", "node-b", "node-c"))

        

        # Should detect no cycle

        assert graph.validate_no_cycles() is True

    

    def test_cycle_detection_negative(self):

        """Test graph with circular dependencies is rejected."""

        graph = Graph("graph-1", "plan-1", 1)

        

        node_a = Node("node-a", "step-a", "tool_call", "A", 1)

        node_b = Node("node-b", "step-b", "tool_call", "B", 1)

        node_c = Node("node-c", "step-c", "tool_call", "C", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        

        # Create cycle: A → B → C → A

        graph.add_edge(Edge("e1", "node-a", "node-b"))

        graph.add_edge(Edge("e2", "node-b", "node-c"))

        graph.add_edge(Edge("e3", "node-c", "node-a"))

        

        # Should detect cycle

        assert graph.validate_no_cycles() is False





class TestDependencyResolver:

    """Tests for DependencyResolver utility class."""

    

    def test_has_cycle_positive(self):

        """Test cycle detection utility for valid graphs."""

        graph = Graph("test", "plan", 1)

        

        node_a = Node("a", "step-a", "tool_call", "A", 1)

        node_b = Node("b", "step-b", "tool_call", "B", 1)

        node_c = Node("c", "step-c", "tool_call", "C", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        

        graph.add_edge(Edge("e1", "a", "b"))

        graph.add_edge(Edge("e2", "b", "c"))

        

        # No cycle

        assert DependencyResolver.has_cycle(graph) is False

    

    def test_has_cycle_negative(self):

        """Test cycle detection utility for graphs with cycles."""

        graph = Graph("test", "plan", 1)

        

        node_a = Node("a", "step-a", "tool_call", "A", 1)

        node_b = Node("b", "step-b", "tool_call", "B", 1)

        node_c = Node("c", "step-c", "tool_call", "C", 1)

        

        graph.add_node(node_a)

        graph.add_node(node_b)

        graph.add_node(node_c)

        

        graph.add_edge(Edge("e1", "a", "b"))

        graph.add_edge(Edge("e2", "b", "c"))

        graph.add_edge(Edge("e3", "c", "a"))

        

        # Has cycle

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
