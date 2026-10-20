"""Task Planner (Phase C-2) — decompose Agent tasks into executable steps.

Responsible for:
- Analyzing user request and Agent capabilities
- Generating execution plan (steps + Tool selection)
- Dependencies and ordering between steps
- Idempotency planning

Security:
- Tenant isolation enforced via Agent context
- Only uses read-only data for planning
- No direct data modification
"""
from __future__ import annotations

import hashlib
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session

from .models import AgentDefinition, AgentTask


class TaskPlanner:
    """Task Planner — decompose requests into executable steps."""
    
    def __init__(self, db: Session, tenant_id: int):
        self._db = db
        self._tenant_id = tenant_id
    
    def generate_plan(
        self,
        agent: AgentDefinition,
        task: AgentTask,
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Generate execution plan for an Agent task.
        
        Args:
            agent: Agent definition with capabilities
            task: Agent task record
            context: Agent context package (project/tender/etc.)
        
        Returns:
            Execution plan with steps and dependencies
        
        Raises:
            ValueError: If Agent is not enabled or context is invalid
        """
        # Validate Agent is enabled
        if not agent.enabled:
            raise ValueError(f"Agent '{agent.name}' is disabled")
        
        # Validate tenant match
        if task.tenant_id != self._tenant_id or agent.tenant_id != self._tenant_id:
            raise ValueError("Tenant mismatch")
        
        # Generate plan based on Agent capabilities
        # This is a simplified version - real implementation uses capability-based planning
        capabilities = agent.capabilities or []
        
        plan = {
            "plan_id": f"plan-{task.request_id or task.id}",
            "agent_name": agent.name,
            "agent_display": agent.display_name,
            "tenant_id": self._tenant_id,
            "task_id": task.id,
            "request_id": task.request_id,
            "steps": self._build_steps(capabilities, context),
            "capabilities": capabilities,
            "context_hash": self._hash_context(context),
        }
        
        return plan
    
    def _build_steps(self, capabilities: List[str], context: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Build execution steps based on Agent capabilities."""
        steps = []
        
        # For analysis capability: project context analysis
        if "analysis" in capabilities:
            steps.append({
                "step_id": "step-analysis-1",
                "step_type": "analysis",
                "name": "Project Context Analysis",
                "description": "Analyze project basic information and tender requirements",
                "tool_name": "get_project_context",
                "depends_on": [],
                "required": True,
            })
        
        # For scoring capability: score rule and item analysis
        if "scoring" in capabilities:
            steps.append({
                "step_id": "step-scoring-1",
                "step_type": "tool",
                "name": "Score Item Analysis",
                "description": "Extract and analyze scoring criteria",
                "tool_name": "get_score_items",
                "depends_on": ["step-analysis-1"] if "analysis" in capabilities else [],
                "required": True,
            })
            steps.append({
                "step_id": "step-scoring-2",
                "step_type": "tool",
                "name": "Score Calculation",
                "description": "Calculate scores based on criteria",
                "tool_name": "calculate_scores",
                "depends_on": ["step-scoring-1"],
                "required": True,
            })
        
        # For solution capability: product and cost analysis
        if "solution" in capabilities:
            steps.append({
                "step_id": "step-solution-1",
                "step_type": "tool",
                "name": "Product Recommendation",
                "description": "Recommend products matching requirements",
                "tool_name": "get_products",
                "depends_on": ["step-analysis-1"] if "analysis" in capabilities else [],
                "required": True,
            })
            steps.append({
                "step_id": "step-solution-2",
                "step_type": "tool",
                "name": "Cost Analysis",
                "description": "Analyze product and project costs",
                "tool_name": "get_cost",
                "depends_on": ["step-solution-1"],
                "required": True,
            })
        
        # Default step if no specific capabilities
        if not steps:
            steps.append({
                "step_id": "step-default",
                "step_type": "planning",
                "name": "Basic Context Check",
                "description": "Verify agent context and permissions",
                "tool_name": "get_task_package",
                "depends_on": [],
                "required": True,
            })
        
        return steps
    
    def _hash_context(self, context: Dict[str, Any]) -> str:
        """Generate SHA-256 hash of context for idempotency."""
        import json
        context_str = json.dumps(context, sort_keys=True).encode("utf-8")
        return hashlib.sha256(context_str).hexdigest()[:64]
