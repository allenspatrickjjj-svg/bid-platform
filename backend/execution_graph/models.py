"""Execution Graph Models (Phase C-5) - Core graph data structures.

Defines the Directed Acyclic Graph (DAG) structure for Agent execution steps:
- Node: Single execution step with state tracking
- Edge: Dependency between nodes
- Graph: Collection of nodes and edges
- DependencyResolver: Validation utilities (cycle detection, order)

Security Constraints:
- All nodes reference tenant_id
- No cross-tenant access
- State transitions validated by AgentExecutor
"""
from __future__ import annotations

from typing import Dict, List, Optional, Set
from enum import Enum
import uuid


class NodeStatus(str, Enum):
    """Execution node state machine (aligned with AgentExecutor)."""
    CREATED = "CREATED"
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING_HUMAN = "WAITING_HUMAN"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Node:
    """Execution node - single step in the graph.
    
    Attributes:
        node_id: Unique identifier
        step_id: Reference to PlanStep ID
        type: Node type (matches PlanStep type)
        name: Human-readable name
        tool_name: MCP Tool name (for tool nodes)
        status: Current execution state
        tenant_id: Tenant for isolation
        created_at: Timestamp
        started_at: Timestamp (when execution began)
        completed_at: Timestamp (when execution finished)
        result_summary: Short result summary
        error: Error if failed
    """
    
    def __init__(
        self,
        node_id: str,
        step_id: str,
        node_type: str,
        name: str,
        tenant_id: int,
        tool_name: Optional[str] = None,
    ):
        self.node_id = node_id
        self.step_id = step_id
        self.type = node_type
        self.name = name
        self.tool_name = tool_name
        self.status = NodeStatus.CREATED
        self.tenant_id = tenant_id
        self.created_at: Optional[str] = None
        self.started_at: Optional[str] = None
        self.completed_at: Optional[str] = None
        self.result_summary: Optional[str] = None
        self.error: Optional[str] = None

    @property
    def node_type(self) -> str:
        """节点类型别名（与 PlanStep.step_type 命名族保持一致）。

        W2-B03 P0 修复：executor.py 等多处按 ``node.node_type`` 分发，而模型
        属性名为 ``type`` → 运行期 AttributeError。以只读属性对齐两套命名。
        """
        return self.type
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize node to dict for API response."""
        return {
            "node_id": self.node_id,
            "step_id": self.step_id,
            "type": self.type,
            "name": self.name,
            "tool_name": self.tool_name,
            "status": self.status,
            "tenant_id": self.tenant_id,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "result_summary": self.result_summary,
            "error": self.error,
        }


class Edge:
    """Dependency edge from source node to target node.
    
    Represents: target depends on source
    Execution must complete source before target can run.
    """
    
    def __init__(self, edge_id: str, source_id: str, target_id: str):
        self.edge_id = edge_id
        self.source_id = source_id
        self.target_id = target_id


class Graph:
    """Execution Graph - Directed Acyclic Graph of nodes and edges.
    
    Provides methods to:
    - Add nodes/edges
    - Validate no cycles
    - Get ready nodes (dependencies satisfied)
    - Topological sort for execution order
    """
    
    def __init__(self, graph_id: str, plan_id: str, tenant_id: int):
        self.graph_id = graph_id
        self.plan_id = plan_id
        self.tenant_id = tenant_id
        self.nodes: Dict[str, Node] = {}
        self.edges: List[Edge] = []
    
    def add_node(self, node: Node) -> None:
        """Add node to graph."""
        if node.tenant_id != self.tenant_id:
            raise ValueError("Node tenant mismatch with graph")
        self.nodes[node.node_id] = node
    
    def add_edge(self, edge: Edge) -> None:
        """Add dependency edge to graph."""
        # Verify both nodes exist and belong to same tenant
        if edge.source_id not in self.nodes:
            raise ValueError(f"Source node {edge.source_id} not found")
        if edge.target_id not in self.nodes:
            raise ValueError(f"Target node {edge.target_id} not found")
        if self.nodes[edge.source_id].tenant_id != self.tenant_id:
            raise ValueError("Source node tenant mismatch")
        if self.nodes[edge.target_id].tenant_id != self.tenant_id:
            raise ValueError("Target node tenant mismatch")
        
        self.edges.append(edge)
    
    def get_dependencies(self, node_id: str) -> List[str]:
        """Get all nodes that target node depends on."""
        return [e.source_id for e in self.edges if e.target_id == node_id]
    
    def get_dependents(self, node_id: str) -> List[str]:
        """Get all nodes that depend on this node."""
        return [e.target_id for e in self.edges if e.source_id == node_id]
    
    def topological_sort(self) -> List[str]:
        """Perform topological sort to get execution order.
        
        Returns:
            List of node IDs in valid execution order
        
        Raises:
            ValueError: If cycle detected
        """
        # Kahn's algorithm for topological sort
        in_degree: Dict[str, int] = {node_id: 0 for node_id in self.nodes}
        adj: Dict[str, List[str]] = {node_id: [] for node_id in self.nodes}
        
        for edge in self.edges:
            in_degree[edge.target_id] += 1
            adj[edge.source_id].append(edge.target_id)
        
        # Nodes with no dependencies
        queue = [node_id for node_id, degree in in_degree.items() if degree == 0]
        order = []
        
        while queue:
            node_id = queue.pop(0)
            order.append(node_id)
            
            for neighbor in adj[node_id]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)
        
        # If not all nodes are ordered, there's a cycle
        if len(order) != len(self.nodes):
            raise ValueError("Cycle detected in execution graph")
        
        return order
    
    def get_ready_nodes(self, completed_nodes: Set[str]) -> List[Node]:
        """Get nodes that are ready to execute (all dependencies completed)."""
        ready = []
        for node_id, node in self.nodes.items():
            if node.status != NodeStatus.CREATED:
                continue

            # W2-B03 P0 修复：原实现未排除「已完成」节点本身——无依赖的节点在
            # completed 后仍被判为 ready（自返），导致调度重复执行。
            if node_id in completed_nodes:
                continue

            dependencies = self.get_dependencies(node_id)
            if all(dep_id in completed_nodes for dep_id in dependencies):
                ready.append(node)

        return ready
    
    def validate_no_cycles(self) -> bool:
        """Validate graph is a DAG (no cycles)."""
        try:
            self.topological_sort()
            return True
        except ValueError:
            return False
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize graph to dict for API response."""
        return {
            "graph_id": self.graph_id,
            "plan_id": self.plan_id,
            "tenant_id": self.tenant_id,
            "nodes": {nid: node.to_dict() for nid, node in self.nodes.items()},
            "edges": [{"edge_id": e.edge_id, "source_id": e.source_id, "target_id": e.target_id} for e in self.edges],
            "node_count": len(self.nodes),
            "edge_count": len(self.edges),
            "is_valid": self.validate_no_cycles(),
        }


class DependencyResolver:
    """Utility for dependency validation and cycle detection."""
    
    @staticmethod
    def has_cycle(graph: Graph) -> bool:
        """Check if graph has circular dependencies."""
        try:
            graph.topological_sort()
            return False
        except ValueError:
            return True
    
    @staticmethod
    def validate_order(graph: Graph, node_order: List[str]) -> bool:
        """Validate that node order respects all dependencies."""
        order_map = {node_id: idx for idx, node_id in enumerate(node_order)}
        
        for edge in graph.edges:
            source_idx = order_map.get(edge.source_id, -1)
            target_idx = order_map.get(edge.target_id, -1)
            
            if source_idx == -1 or target_idx == -1:
                return False
            if source_idx >= target_idx:
                # Source must come before target
                return False
        
        return True
    
    @staticmethod
    def get_affected_nodes(graph: Graph, node_id: str) -> Set[str]:
        """Get all nodes that depend on the given node (transitive closure)."""
        affected = set()
        queue = [node_id]
        
        while queue:
            current = queue.pop(0)
            for dependent in graph.get_dependents(current):
                if dependent not in affected:
                    affected.add(dependent)
                    queue.append(dependent)
        
        return affected
