"""Context Explainability (Phase C-3) — provide AI execution source attribution.

Responsible for:
- Outputting which data sources were used for AI execution
- Supporting audit and debugging
- Enforcing minimum exposure (no sensitive data)
- Generating human-readable source attribution

Security Constraints:
- No sensitive data output (only source paths, no content)
- Must show exactly which sources contributed to execution
- No AI blackbox: every execution has traceable sources
"""
from __future__ import annotations

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session


class ContextExplainer:
    """Context Explainability — source attribution for AI execution results.
    
    Enforces:
    1. No blackbox: every execution has traceable source paths
    2. No sensitive data: only source identifiers, no content
    3. Human-readable: clear summary of data used
    """
    
    def __init__(self, db: Session):
        self._db = db
    
    def get_execution_sources(
        self,
        execution_id: str,
        tenant_id: int,
    ) -> Dict[str, Any]:
        """Get data sources used for a specific Agent execution.
        
        Args:
            execution_id: Execution identifier
            tenant_id: Current tenant ID
        
        Returns:
            Source attribution with paths and confidence
        
        Example:
        ```json
        {
            "execution_id": "exec-123",
            "tenant_id": "t-001",
            "sources": [
                "project.basic.summary",
                "commercial.terms.payment",
                "score_rules.technical.requirements",
                "products.selected.items"
            ],
            "confidence": {
                "project.basic": 0.95,
                "commercial.terms": 0.85,
                "score_rules": 0.90,
                "products": 0.75
            },
            "is_complete": True
        }
        ```
        
        Raises:
            PermissionError: If execution not found or access denied
        """
        # Get execution from database
        from agent_runtime.models import AgentTask
        execution = self._db.query(AgentTask).filter(
            AgentTask.tenant_id == tenant_id,
            AgentTask.request_id == execution_id,
        ).first()
        
        if not execution:
            raise PermissionError(f"Execution {execution_id} not found or access denied")
        
        # Get associated steps and their tools (source attribution)
        from agent_runtime.models import AgentExecutionStep
        steps = self._db.query(AgentExecutionStep).filter(
            AgentExecutionStep.task_id == execution.id,
            AgentExecutionStep.status == "completed",
        ).all()
        
        # Aggregate sources from completed steps
        sources = []
        confidence = {}
        
        for step in steps:
            step_sources = self._get_step_sources(step)
            for src in step_sources:
                if src["path"] not in sources:
                    sources.append(src["path"])
                    confidence[src["path"]] = src["confidence"]
        
        return {
            "execution_id": execution_id,
            "tenant_id": tenant_id,
            "task_id": execution.task_id,
            "sources": sorted(sources),
            "confidence": confidence,
            "is_complete": execution.status in ["COMPLETED", "WAITING_HUMAN"],
            "step_count": len(steps),
        }
    
    def _get_step_sources(self, step) -> List[Dict[str, Any]]:
        """Extract sources from a single execution step."""
        # Map tool names to source paths (Phase C-3 mapping)
        tool_source_map = {
            "get_project_context": "project.basic",
            "get_score_items": "score_rules.items",
            "get_products": "products.listed",
            "get_cost": "cost.summary",
            "get_strategy": "commercial.strategy",
            "get_task_package": "task.package",
        }
        
        path = tool_source_map.get(step.tool_name, f"tool.{step.tool_name}")
        
        # Extract confidence from step metadata if available
        confidence = 0.8
        if step.result_metadata and "confidence" in step.result_metadata:
            confidence = float(step.result_metadata["confidence"])
        
        return [{"path": path, "confidence": confidence}]
    
    def format_for_human(self, sources_result: Dict[str, Any]) -> str:
        """Format source attribution as human-readable summary.
        
        Args:
            sources_result: Result from get_execution_sources
        
        Returns:
            Human-readable string explaining data sources used
        """
        sources = sources_result.get("sources", [])
        execution_id = sources_result.get("execution_id", "unknown")
        
        if not sources:
            return f"Execution {execution_id}: No source data available"
        
        summary = f"Execution {execution_id} used {len(sources)} data sources:\n"
        for i, src in enumerate(sources, 1):
            summary += f"  {i}. {src}\n"
        
        summary += "\nThis summary helps you understand how AI made its decisions."
        return summary
    
    def validate_sources_complete(self, sources_result: Dict[str, Any]) -> bool:
        """Validate that all required sources are present (no blackbox).
        
        Args:
            sources_result: Source attribution result
        
        Returns:
            True if all sources are accounted for
        
        Raises:
            ValueError: If sources are incomplete
        """
        required_sources = ["project.basic", "score_rules"]  # Minimum required for analysis
        available_sources = set(sources_result.get("sources", []))
        
        missing = [s for s in required_sources if s not in available_sources]
        if missing:
            raise ValueError(f"Execution missing required sources: {missing}")
        
        return True
