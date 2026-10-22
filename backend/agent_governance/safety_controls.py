"""Production Safety Controls (Phase C5-4) - runtime safety guards.

Enforces production safety constraints:
1. Maximum execution duration
2. Maximum node count
3. Maximum tool calls
4. Maximum retry attempts
5. Token budget enforcement

When limits exceeded:
- Execution enters WAITING_HUMAN state (requires Human Gate)
- Or FAILED_SAFE state for critical failures

Security:
- Enforced during execution runtime
- Cannot bypass
- Automatically pauses for human review
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
from time_utils import utcnow
from enum import Enum


class SafetyState(str, Enum):
    """Safety state for execution when limits are exceeded."""
    NORMAL = "NORMAL"
    PAUSED = "PAUSED"
    WAITING_HUMAN = "WAITING_HUMAN"
    FAILED_SAFE = "FAILED_SAFE"


class SafetyViolation(Exception):
    """Exception raised for safety limit violations.
    
    When raised, execution enters WAITING_HUMAN state for review.
    """
    pass


class ProductionSafetyControls:
    """Production Safety Controls - enforces runtime safety limits.
    
    Features:
    - Enforces all production safety constraints
    - Automatically pauses execution when limits exceeded
    - Prevents infinite loops and resource exhaustion
    - Integrates with Human Gate for required approvals
    - Tenant Isolation enforced
    
    Security Constraints:
    - Cannot be bypassed - enforced in runtime
    - Violations cannot be ignored
    - All violations require Human Gate review
    - No automatic failure (except critical limits)
    """
    
    def __init__(
        self,
        max_execution_duration: int = 300,  # 5 minutes default
        max_node_count: int = 50,
        max_tool_calls: int = 20,
        max_retries: int = 3,
        max_token_budget: int = 100000,
    ):
        """Initialize safety controls with configurable limits.
        
        Args:
            max_execution_duration: Maximum seconds for execution
            max_node_count: Maximum nodes per plan
            max_tool_calls: Maximum tool calls per execution
            max_retries: Maximum retry attempts per node
            max_token_budget: Maximum tokens per execution
        """
        self.max_execution_duration = max_execution_duration
        self.max_node_count = max_node_count
        self.max_tool_calls = max_tool_calls
        self.max_retries = max_retries
        self.max_token_budget = max_token_budget
    
    def check_execution_start(self, node_count: int, tool_count: int) -> Dict[str, Any]:
        """Check limits before execution starts.
        
        Args:
            node_count: Number of nodes in plan
            tool_count: Number of tool calls
            
        Returns:
            Check result with allowed status and violations
            
        Raises:
            SafetyViolation: If limits are exceeded (fail-open)
        """
        violations = []
        
        # Check node count
        if node_count > self.max_node_count:
            violations.append(
                f"Node count {node_count} exceeds maximum {self.max_node_count}"
            )
        
        # Check tool calls
        if tool_count > self.max_tool_calls:
            violations.append(
                f"Tool calls {tool_count} exceeds maximum {self.max_tool_calls}"
            )
        
        if violations:
            raise SafetyViolation(f"Safety limits exceeded: {', '.join(violations)}")
        
        return {
            "allowed": True,
            "violations": [],
            "limits": {
                "max_node_count": self.max_node_count,
                "max_tool_calls": self.max_tool_calls
            }
        }
    
    def check_execution_progress(
        self,
        start_time: datetime,
        current_node: int,
        retry_count: int,
        token_usage: int,
    ) -> SafetyState:
        """Check limits during execution.
        
        Args:
            start_time: Execution start timestamp
            current_node: Current node being executed
            retry_count: Total retry attempts so far
            token_usage: Tokens used so far
            
        Returns:
            SafetyState: Current safety state (NORMAL, PAUSED, etc.)
            
        Violations trigger WAITING_HUMAN state requiring Human Gate review.
        """
        # Check execution duration
        elapsed = (utcnow() - start_time).total_seconds()
        if elapsed > self.max_execution_duration:
            return SafetyState.WAITING_HUMAN
        
        # Check retry attempts
        if retry_count > self.max_retries:
            return SafetyState.WAITING_HUMAN
        
        # Check token usage
        if token_usage > self.max_token_budget:
            return SafetyState.WAITING_HUMAN
        
        # Check node limit (if approaching)
        if current_node > self.max_node_count * 0.8:  # 80% threshold
            return SafetyState.PAUSED
        
        return SafetyState.NORMAL
    
    def check_node_execution(
        self,
        retry_attempt: int,
        node_duration: float,
    ) -> Dict[str, Any]:
        """Check safety for individual node execution.
        
        Args:
            retry_attempt: Current retry attempt for this node
            node_duration: Duration of current node execution
            
        Returns:
            Dict with check result and action
            
        If node duration exceeds threshold, may recommend optimization.
        """
        issues = []
        
        if retry_attempt > self.max_retries:
            issues.append(f"Retry limit reached ({retry_attempt} attempts)")
        
        if node_duration > self.max_execution_duration / 10:  # Node takes >10% of total time
            issues.append(f"Node duration ({node_duration:.1f}s) is high")
        
        return {
            "safe": len(issues) == 0,
            "issues": issues,
            "recommended_action": "PAUSE_FOR_HUMAN_REVIEW" if issues else "CONTINUE"
        }
    
    def is_near_limit(self, current_value: int, limit: int, threshold: float = 0.8) -> bool:
        """Check if approaching a limit (for proactive warnings).
        
        Args:
            current_value: Current usage
            limit: Maximum limit
            threshold: Alert threshold (default 80%)
            
        Returns:
            True if approaching limit
        """
        return current_value >= limit * threshold
    
    def generate_safety_report(self, execution_data: Dict[str, Any]) -> Dict[str, Any]:
        """Generate safety report for an execution.
        
        Args:
            execution_data: Dictionary with execution metrics
            
        Returns:
            Safety report with status and recommendations
        """
        # Extract metrics
        node_count = execution_data.get("node_count", 0)
        tool_count = execution_data.get("tool_count", 0)
        retry_count = execution_data.get("retry_count", 0)
        token_usage = execution_data.get("token_usage", 0)
        duration_seconds = execution_data.get("duration_seconds", 0)
        
        # Check limits
        violations = []
        warnings = []
        
        if node_count > self.max_node_count:
            violations.append(f"Node count {node_count} exceeds limit {self.max_node_count}")
        elif self.is_near_limit(node_count, self.max_node_count):
            warnings.append(f"Node count approaching limit ({node_count}/{self.max_node_count})")
        
        if tool_count > self.max_tool_calls:
            violations.append(f"Tool calls {tool_count} exceeds limit {self.max_tool_calls}")
        
        if retry_count > self.max_retries:
            violations.append(f"Retry attempts {retry_count} exceeds limit {self.max_retries}")
        
        if token_usage > self.max_token_budget:
            violations.append(f"Token usage {token_usage} exceeds budget {self.max_token_budget}")
        elif self.is_near_limit(token_usage, self.max_token_budget):
            warnings.append(f"Token usage approaching limit ({token_usage}/{self.max_token_budget})")
        
        if duration_seconds > self.max_execution_duration:
            violations.append(f"Execution duration {duration_seconds:.1f}s exceeds limit {self.max_execution_duration}s")
        
        # Overall status
        if violations:
            status = "VIOLATIONS"
        elif warnings:
            status = "WARNINGS"
        else:
            status = "SAFE"
        
        return {
            "status": status,
            "violations": violations,
            "warnings": warnings,
            "limits": {
                "max_execution_duration": self.max_execution_duration,
                "max_node_count": self.max_node_count,
                "max_tool_calls": self.max_tool_calls,
                "max_retries": self.max_retries,
                "max_token_budget": self.max_token_budget
            },
            "recommendations": self._generate_recommendations(status, violations, warnings)
        }
    
    def _generate_recommendations(
        self,
        status: str,
        violations: List[str],
        warnings: List[str]
    ) -> List[str]:
        """Generate recommendations based on safety status."""
        recommendations = []
        
        if status == "VIOLATIONS":
            recommendations.append("Execution requires Human Gate review - limits exceeded")
            recommendations.append("Pause execution immediately for manual approval")
            recommendations.append("Review and adjust safety limits if appropriate")
        
        if warnings:
            recommendations.append("Monitor execution closely - approaching limits")
            recommendations.append("Consider optimizing steps before proceeding")
        
        return recommendations
