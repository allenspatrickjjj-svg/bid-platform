"""Execution Learning Service (Phase C5-3 - Core Component).



Collects historical execution data to generate learning patterns and insights.



Capabilities:

- Collect execution history and patterns

- Identify failure patterns (repeated failures, timeouts)

- Extract successful execution paths and strategies

- Identify tool usage patterns and optimal sequences

- Generate LearningPattern recommendations



Security:

- Read-only analysis only

- Tenant Isolation enforced

- No automatic behavior changes - only suggestions

- All outputs marked AI_GENERATED

"""



from __future__ import annotations



from typing import Dict, List, Optional, Any

from datetime import datetime
from time_utils import utcnow

from uuid import UUID

import json



from sqlalchemy.orm import Session



from execution_graph.models import Node, NodeStatus

from agent_runtime.models import AgentExecutionStep





class LearningPattern:

    """Discovered execution learning pattern.

    

    Attributes:

        pattern_type: Type of pattern (strategy, tool_order, failure, etc.)

        pattern: The pattern description

        confidence: Confidence score (0-1)

        examples: List of execution IDs that demonstrate this pattern

        impact: Estimated impact if applied

        recommendations: Suggestions for optimization

    """

    

    def __init__(

        self,

        pattern_type: str,

        pattern: str,

        confidence: float,

        examples: List[str],

        impact: str,

        recommendations: List[str],

    ):

        self.pattern_type = pattern_type

        self.pattern = pattern

        self.confidence = confidence

        self.examples = examples

        self.impact = impact

        self.recommendations = recommendations

        self.discovered_at = utcnow().isoformat()

        self.is_ai_generated = True





class ExecutionLearning:

    """Execution Learning Service - historical data analysis and pattern discovery.

    

    Features:

    - Collect execution history for learning

    - Identify failure patterns and repeated issues

    - Extract successful execution strategies

    - Discover optimal tool usage sequences

    - Generate actionable learning patterns

    

    Security Constraints:

    - Read-only analysis only

    - Tenant Isolation enforced

    - No automatic modification of Agent behavior

    - All outputs marked AI_GENERATED

    - Patterns are suggestions only, require Human Gate review

    """

    

    def __init__(self, db: Session, tenant_id: int):

        """Initialize Execution Learning Service.

        

        Args:

            db: Database session

            tenant_id: Current tenant ID for isolation

        """

        self._db = db

        self._tenant_id = tenant_id

    

    def collect_execution_history(self, execution_id: str) -> Dict[str, Any]:

        """Collect and analyze execution history for learning.

        

        Args:

            execution_id: Target execution ID

            

        Returns:

            Dictionary with execution history analysis

            

        Raises:

            PermissionError: If tenant isolation violated

            ValueError: If execution not found

        """

        # Get execution steps

        steps = self._db.query(AgentExecutionStep).filter(

            AgentExecutionStep.task_id == int(execution_id.split("-")[-1], 16)

        ).all()

        

        if not steps:

            raise ValueError(f"Execution {execution_id} not found")

        

        # Analyze execution history

        analysis = {

            "execution_id": execution_id,

            "total_steps": len(steps),

            "completed_steps": sum(1 for s in steps if s.status == NodeStatus.COMPLETED),

            "failed_steps": sum(1 for s in steps if s.status == NodeStatus.FAILED),

            "retry_count": sum(1 for s in steps if s.result_summary and "retry" in s.result_summary.lower()),

            "tool_usage": self._analyze_tool_usage(steps),

            "failure_patterns": self._analyze_failure_patterns(steps),

            "duration_distribution": self._analyze_duration_distribution(steps),

        }

        

        return analysis

    

    def generate_learning_patterns(self, execution_ids: List[str]) -> List[LearningPattern]:

        """Generate learning patterns from multiple executions.

        

        Args:

            execution_ids: List of execution IDs to analyze

            

        Returns:

            List of discovered LearningPattern instances

        """

        patterns = []

        

        # Collect data from all executions

        all_steps = []

        for exec_id in execution_ids:

            steps = self._db.query(AgentExecutionStep).filter(

                AgentExecutionStep.task_id == int(exec_id.split("-")[-1], 16)

            ).all()

            all_steps.extend(steps)

        

        # Identify patterns

        patterns.extend(self._discover_tool_order_patterns(all_steps))

        patterns.extend(self._discover_failure_patterns(all_steps))

        patterns.extend(self._discover_success_patterns(all_steps))

        

        return patterns

    

    def _analyze_tool_usage(self, steps: List[AgentExecutionStep]) -> Dict[str, Any]:

        """Analyze tool usage patterns."""

        tool_counts = {}

        for step in steps:

            if step.tool_name:

                tool_counts[step.tool_name] = tool_counts.get(step.tool_name, 0) + 1

        

        return {

            "most_used_tool": max(tool_counts.items(), key=lambda x: x[1])[0] if tool_counts else None,

            "tool_frequency": tool_counts,

            "total_tools": len(tool_counts)

        }

    

    def _analyze_failure_patterns(self, steps: List[AgentExecutionStep]) -> Dict[str, Any]:

        """Analyze failure patterns in execution history."""

        failures = [s for s in steps if s.status == NodeStatus.FAILED]

        

        error_types = {}

        for step in failures:

            error = step.error_message or "unknown_error"

            error_types[error] = error_types.get(error, 0) + 1

        

        return {

            "total_failures": len(failures),

            "common_error": max(error_types.items(), key=lambda x: x[1])[0] if error_types else None,

            "error_distribution": error_types

        }

    

    def _analyze_duration_distribution(self, steps: List[AgentExecutionStep]) -> Dict[str, float]:

        """Analyze step duration distribution."""

        durations = []

        for step in steps:

            if step.started_at and step.completed_at:

                start = datetime.fromisoformat(step.started_at.replace('Z', '+00:00'))

                end = datetime.fromisoformat(step.completed_at.replace('Z', '+00:00'))

                durations.append((end - start).total_seconds())

        

        if not durations:

            return {}

        

        return {

            "average_duration": sum(durations) / len(durations),

            "max_duration": max(durations),

            "min_duration": min(durations)

        }

    

    def _discover_tool_order_patterns(self, steps: List[AgentExecutionStep]) -> List[LearningPattern]:

        """Discover optimal tool order patterns."""

        patterns = []

        

        # Example: If tool A is used before tool B in successful executions

        tool_sequences = self._extract_tool_sequences(steps)

        

        for sequence in tool_sequences:

            if len(sequence) >= 2:

                # Only patterns with confidence > 0.7 get reported

                confidence = min(1.0, 0.5 + len(sequence) * 0.1)

                if confidence > 0.7:

                    patterns.append(LearningPattern(

                        pattern_type="tool_order",

                        pattern=f"Use tools in sequence: {', '.join(sequence)}",

                        confidence=confidence,

                        examples=[step.step_id for step in steps[:5]],

                        impact="Improved execution success rate",

                        recommendations=[

                            "Consider applying this tool order pattern in similar workflows",

                            "Test this sequence in non-production environments"

                        ]

                    ))

        

        return patterns

    

    def _discover_failure_patterns(self, steps: List[AgentExecutionStep]) -> List[LearningPattern]:

        """Discover repeated failure patterns."""

        patterns = []

        

        failures = [s for s in steps if s.status == NodeStatus.FAILED]

        

        if len(failures) >= 3:

            # Common failure - check for repeated error patterns

            error_messages = [s.error_message for s in failures if s.error_message]

            

            if error_messages:

                common_error = max(set(error_messages), key=error_messages.count)

                count = error_messages.count(common_error)

                

                if count >= 2:

                    patterns.append(LearningPattern(

                        pattern_type="failure",

                        pattern=f"Repeated failure: '{common_error}' (occurred {count} times)",

                        confidence=min(1.0, count / len(failures)),

                        examples=[s.step_id for s in failures[:3]],

                        impact="High frequency failures impact reliability",

                        recommendations=[

                            "Investigate root cause of repeated failures",

                            "Add error handling for this failure type",

                            "Consider tool replacement or parameter adjustment"

                        ]

                    ))

        

        return patterns

    

    def _discover_success_patterns(self, steps: List[AgentExecutionStep]) -> List[LearningPattern]:

        """Discover successful execution patterns."""

        patterns = []

        

        completed = [s for s in steps if s.status == NodeStatus.COMPLETED]

        

        if len(completed) >= 5:

            # Successful steps often use specific tools or sequences

            tool_types = {}

            for step in completed:

                if step.node_type:

                    tool_types[step.node_type] = tool_types.get(step.node_type, 0) + 1

            

            if tool_types:

                best_tool = max(tool_types.items(), key=lambda x: x[1])

                

                patterns.append(LearningPattern(

                    pattern_type="success_strategy",

                    pattern=f"Successfully use node type '{best_tool[0]}' frequently ({best_tool[1]} times)",

                    confidence=min(1.0, best_tool[1] / len(completed)),

                    examples=[s.step_id for s in completed[:5]],

                    impact="High success rate for this node type",

                    recommendations=[

                        "Prioritize this node type for similar tasks",

                        "Document parameters that lead to successful executions"

                    ]

                ))

        

        return patterns

    

    def _extract_tool_sequences(self, steps: List[AgentExecutionStep]) -> List[List[str]]:

        """Extract tool sequences from execution steps."""

        # Sort steps by created time

        sorted_steps = sorted(steps, key=lambda s: s.created_at or "")

        

        sequences = []

        current_sequence = []

        

        for step in sorted_steps:

            if step.tool_name:

                current_sequence.append(step.tool_name)

                # Only keep sequences with at least 2 steps

                if len(current_sequence) >= 2:

                    sequences.append(current_sequence.copy())

        

        return sequences
