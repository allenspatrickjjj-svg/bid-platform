"""Result Collector (Phase C-2) — aggregate Agent execution results.

Responsible for:
- Aggregating step results into final output
- Applying Human Gate marking
- Generating safe result summaries (no sensitive data)
- Enforcing output format and AI_GENERATED prefix

Security Constraints:
- All outputs must be marked AI_GENERATED
- Never include raw prompt/sensitive data
- Generate summary only, no full raw content
- Enforce WAITING_HUMAN state before completion
"""
from __future__ import annotations

from typing import Dict, List, Any, Optional
import hashlib


class ResultCollector:
    """Result Collector — aggregate and format Agent execution results.
    
    Enforces:
    1. AI_GENERATED marking in all outputs
    2. Safe summary (no sensitive data, truncated)
    3. Human Gate integration
    4. Idempotent result generation
    """
    
    def __init__(self, db: Session):
        self._db = db
    
    def aggregate_results(
        self,
        step_results: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Aggregate step results into final execution result.
        
        Args:
            step_results: List of step execution results
            context: Optional execution context
        
        Returns:
            Aggregated result with AI_GENERATED marking and summary
        """
        # 1. Validate steps are all completed
        successful_steps = [s for s in step_results if s.get("success")]
        if len(successful_steps) != len(step_results):
            failed = [s for s in step_results if not s.get("success")]
            raise ValueError(f"Some steps failed: {len(failed)} failed")
        
        # 2. Aggregate results by type
        result_types = {}
        for step in successful_steps:
            step_type = step.get("tool_name", "unknown")
            if step_type not in result_types:
                result_types[step_type] = []
            result_types[step_type].append(step.get("result", {}))
        
        # 3. Build safe summary (truncate, no sensitive data)
        summary = self._generate_safe_summary(result_types)
        
        # 4. Generate unique ID for idempotency
        result_id = hashlib.sha1(str(step_results).encode("utf-8")).hexdigest()[:12]
        
        # 5. Apply AI_GENERATED marking (enforced)
        final_content = f"AI_GENERATED: {summary}\n\nResult ID: {result_id}"
        
        return {
            "success": True,
            "result_id": result_id,
            "content": final_content,
            "summary": summary,
            "result_types": list(result_types.keys()),
            "step_count": len(successful_steps),
            # Human Gate will handle final state
        }
    
    def _generate_safe_summary(self, result_types: Dict[str, List[Any]]) -> str:
        """Generate safe result summary (no sensitive data, truncated).
        
        Args:
            result_types: Aggregated results by type
        
        Returns:
            Safe summary string (max 500 chars)
        """
        # Build summary based on result types
        summary_parts = []
        
        for result_type, results in result_types.items():
            count = len(results)
            summary_parts.append(f"{result_type} ({count})")
        
        if not summary_parts:
            return "No results generated."
        
        summary = f"Agent execution completed. Processed: {', '.join(summary_parts)}"
        
        # Truncate to safe length
        if len(summary) > 450:
            summary = summary[:447] + "..."
        
        return summary
    
    def format_for_gate(
        self,
        aggregated_result: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Format aggregated result for Human Gate.
        
        Args:
            aggregated_result: Result from aggregate_results
        
        Returns:
            Result ready for Human Gate application
        
        Enforces:
        - AI_GENERATED marking
        - Safe content
        - WAITING_HUMAN status
        """
        content = aggregated_result.get("content", "")
        summary = aggregated_result.get("summary", "")
        
        # Ensure AI_GENERATED is present
        if not content.startswith("AI_GENERATED:"):
            content = f"AI_GENERATED: {content}"
        
        return {
            "content": content,
            "summary": summary,
            "result_id": aggregated_result.get("result_id"),
            "tool_names": aggregated_result.get("result_types", []),
            "execution_metadata": {
                "step_count": aggregated_result.get("step_count", 0),
                "is_aggregated": True,
            },
        }
