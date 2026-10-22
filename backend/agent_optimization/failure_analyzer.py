"""Failure Pattern Detector (Phase C5-3 - Core Component).



Identifies failure patterns and provides risk insights.



Capabilities:

- Repeated failure detection

- Timeout pattern identification

- Permission failure tracking

- Tool unavailable error detection

- Risk assessment and warnings



Security:

- Read-only analysis only

- Tenant Isolation enforced

- All insights marked AI_GENERATED

- No automatic correction - only suggestions

- Requires Human Gate review for addressing

"""



from __future__ import annotations



from typing import Dict, List, Optional, Any

from dataclasses import dataclass, field

from datetime import timedelta
from time_utils import utcnow

from uuid import UUID



from sqlalchemy.orm import Session



from agent_runtime.models import AgentExecutionStep





@dataclass
class FailureInsight:
    """Failure pattern insight with risk assessment.

    W2-B03 P0：转 dataclass 以作为合法 FastAPI response_model
    （原普通类导致应用启动失败）。risk_level 由 severity +
    occurrences 经 __post_init__ 派生，与原 __init__ 行为一致。
    """

    SEVERITY_LEVELS = {
        "low": 1,
        "medium": 2,
        "high": 3,
        "critical": 4
    }

    insight_id: str
    pattern_type: str
    description: str
    occurrences: int
    severity: str
    affected_steps: List[str]
    recommendations: List[str]
    risk_level: str = ""
    created_at: str = field(default_factory=lambda: utcnow().isoformat())
    is_ai_generated: bool = True
    requires_human_review: bool = True

    def __post_init__(self) -> None:
        self.risk_level = self._calculate_risk_level(self.severity, self.occurrences)

    def _calculate_risk_level(self, severity: str, occurrences: int) -> str:

        """Calculate overall risk level based on severity and frequency."""

        base_score = self.SEVERITY_LEVELS.get(severity.lower(), 1)

        # Add points for occurrences

        if occurrences >= 5:

            base_score += 1

        elif occurrences >= 10:

            base_score += 2



        if base_score >= 4:

            return "critical"

        elif base_score >= 3:

            return "high"

        elif base_score >= 2:

            return "medium"

        else:

            return "low"





class FailureAnalyzer:

    """Failure Pattern Detector - identifies and analyzes execution failures.



    Features:

    - Repeated failure detection (same error occurring multiple times)

    - Timeout pattern identification (steps timing out frequently)

    - Permission failure tracking (access denied errors)

    - Tool unavailable error detection

    - Risk assessment and prioritization



    Security Constraints:

    - Read-only analysis only

    - Tenant Isolation enforced

    - All insights marked AI_GENERATED

    - No automatic correction of failures - only suggestions

    - Requires Human Gate review before any action

    """



    def __init__(self, db: Session, tenant_id: int):

        """Initialize Failure Analyzer.



        Args:

            db: Database session

            tenant_id: Current tenant ID for isolation

        """

        self._db = db

        self._tenant_id = tenant_id



    def analyze_failures(self, execution_id: Optional[str] = None) -> List[FailureInsight]:

        """Analyze execution failures and generate failure insights.



        Args:

            execution_id: Optional specific execution ID to analyze



        Returns:

            List of FailureInsight instances with pattern analysis



        Raises:

            PermissionError: If tenant isolation violated

        """

        # Get failure steps with tenant isolation

        query = self._db.query(AgentExecutionStep).filter(

            AgentExecutionStep.tenant_id == self._tenant_id,

            AgentExecutionStep.status == "FAILED"

        )



        if execution_id:

            query = query.filter(

                AgentExecutionStep.task_id == int(execution_id.split("-")[-1], 16)

            )



        failed_steps = query.all()



        if not failed_steps:

            return []



        insights = []



        # Check for repeated failure patterns

        error_groups = self._group_by_error_message(failed_steps)



        for error_msg, steps in error_groups.items():

            if len(steps) >= 2:  # At least 2 occurrences = pattern

                insight = self._create_failure_insight(error_msg, steps)

                if insight:

                    insights.append(insight)



        return insights



    def analyze_execution_failures(self, execution_id: str) -> Dict[str, Any]:

        """Analyze failures for a specific execution.



        Args:

            execution_id: Target execution ID



        Returns:

            Dictionary with failure analysis for the execution

        """

        steps = self._db.query(AgentExecutionStep).filter(

            AgentExecutionStep.task_id == int(execution_id.split("-")[-1], 16),

            AgentExecutionStep.status == "FAILED"

        ).all()



        return {

            "execution_id": execution_id,

            "total_failures": len(steps),

            "failure_types": self._group_by_error_message(steps),

            "timeout_failures": sum(1 for s in steps if self._is_timeout_error(s.error_message)),

            "permission_failures": sum(1 for s in steps if self._is_permission_error(s.error_message)),

            "tool_unavailable_failures": sum(1 for s in steps if self._is_tool_unavailable(s.error_message))

        }



    def _group_by_error_message(self, steps: List[AgentExecutionStep]) -> Dict[str, List[AgentExecutionStep]]:

        """Group failed steps by their error message."""

        groups = {}

        for step in steps:

            error_msg = step.error_message or "unknown_error"

            # Normalize error message to group similar ones

            normalized = self._normalize_error(error_msg)

            if normalized not in groups:

                groups[normalized] = []

            groups[normalized].append(step)

        return groups



    def _normalize_error(self, error_msg: str) -> str:

        """Normalize error message to group similar failures."""

        if not error_msg:

            return "unknown_error"



        # Make lowercase and remove noise

        msg = error_msg.lower()



        # Normalize common patterns

        if "timeout" in msg:

            return "timeout_error"

        if "permission" in msg or "access denied" in msg:

            return "permission_error"

        if "not found" in msg or "unavailable" in msg:

            return "tool_unavailable"

        if "connection" in msg:

            return "connection_error"

        if "invalid" in msg:

            return "invalid_input_error"



        return error_msg[:100]  # Truncate long errors



    def _is_timeout_error(self, error_msg: Optional[str]) -> bool:

        """Check if error is a timeout."""

        if not error_msg:

            return False

        return "timeout" in error_msg.lower()



    def _is_permission_error(self, error_msg: Optional[str]) -> bool:

        """Check if error is a permission/access issue."""

        if not error_msg:

            return False

        msg = error_msg.lower()

        return "permission" in msg or "access denied" in msg or "forbidden" in msg



    def _is_tool_unavailable(self, error_msg: Optional[str]) -> bool:

        """Check if error indicates tool is unavailable."""

        if not error_msg:

            return False

        msg = error_msg.lower()

        return "unavailable" in msg or "not found" in msg or "failed to connect" in msg



    def _create_failure_insight(

        self,

        error_msg: str,

        steps: List[AgentExecutionStep]

    ) -> Optional[FailureInsight]:

        """Create FailureInsight from grouped failed steps."""

        if len(steps) < 2:

            return None



        # Determine pattern type

        pattern_type = "repeated_failure"

        if self._is_timeout_error(error_msg):

            pattern_type = "timeout_pattern"

        elif self._is_permission_error(error_msg):

            pattern_type = "permission_failure"

        elif self._is_tool_unavailable(error_msg):

            pattern_type = "tool_unavailable"



        # Calculate severity

        occurrences = len(steps)

        if occurrences >= 5:

            severity = "high"

        elif occurrences >= 3:

            severity = "medium"

        else:

            severity = "low"



        # Get affected step IDs

        affected_steps = [step.step_id for step in steps]



        # Generate recommendations

        recommendations = self._generate_recommendations(

            pattern_type, error_msg, occurrences

        )



        return FailureInsight(

            insight_id=f"failure-{UUID().hex[:8]}",

            pattern_type=pattern_type,

            description=f"Repeated {pattern_type.replace('_', ' ')}: '{error_msg}' occurred {occurrences} times",

            occurrences=occurrences,

            severity=severity,

            affected_steps=affected_steps,

            recommendations=recommendations

        )



    def _generate_recommendations(

        self,

        pattern_type: str,

        error_msg: str,

        occurrences: int

    ) -> List[str]:

        """Generate recommendations for addressing failure patterns."""

        recommendations = []



        if pattern_type == "timeout_pattern":

            recommendations.extend([

                "Increase timeout thresholds for affected tools",

                "Implement retries with exponential backoff",

                "Consider parallelization to reduce individual step durations"

            ])



        elif pattern_type == "permission_failure":

            recommendations.extend([

                "Verify tenant permissions for affected tools",

                "Check if API keys have required access rights",

                "Review role-based access control (RBAC) configuration"

            ])



        elif pattern_type == "tool_unavailable":

            recommendations.extend([

                "Verify tool availability and connectivity",

                "Check if tool dependencies are properly configured",

                "Consider alternative tools for similar functionality"

            ])



        elif pattern_type == "repeated_failure":

            recommendations.extend([

                "Analyze root cause of repeated errors",

                "Add error handling for this failure scenario",

                "Validate input data before tool execution"

            ])



        # General recommendations

        recommendations.append("Monitor failure rates over time")

        recommendations.append("Log additional debug information for failed steps")



        return recommendations
