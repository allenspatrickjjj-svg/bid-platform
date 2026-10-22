"""Execution Performance Analyzer (Phase C5-3 - Core Component).



Analyzes Agent execution performance to identify bottlenecks and optimization opportunities.



Input metrics:

- Execution timeline

- Node duration breakdown

- Retry history

- Failure events

- Token usage

- Tool usage statistics



Output:

- OptimizationReport with performance score, bottlenecks, recommendations



Security:

- Read-only analysis

- Tenant Isolation enforced

- No direct modification of execution data

"""



from __future__ import annotations



from typing import Dict, List, Optional, Any

from dataclasses import dataclass, field

from datetime import datetime, timedelta
from time_utils import utcnow

from uuid import UUID

import math



from sqlalchemy.orm import Session



from execution_graph.models import Graph, Node, NodeStatus

from agent_runtime.models import AgentExecutionStep

from execution_runtime.checkpoint import ExecutionCheckpoint





@dataclass
class OptimizationReport:
    """Performance optimization report with analysis results.

    W2-B03 P0：原为普通类且被 agent_optimization/api.py 用作
    ``response_model=OptimizationReport``，FastAPI 无法从普通类
    生成响应模型 → 应用启动即失败。转 dataclass 保持既有
    关键字构造与属性访问语义不变，并补齐文档承诺的
    is_ai_generated 标记（红线：AI 输出必须可识别为 AI 生成）。
    """

    execution_id: str
    performance_score: float
    bottlenecks: List[Dict[str, Any]]
    failed_nodes: List[str]
    retry_patterns: Dict[str, Any]
    cost_estimate: float
    recommendations: List[str]
    is_ai_generated: bool = True
    created_at: str = field(default_factory=lambda: utcnow().isoformat())





class PerformanceAnalyzer:

    """Analyzes Agent execution performance to identify optimization opportunities.

    

    Features:

    - Performance scoring (0-100) across multiple dimensions

    - Bottleneck detection (slow nodes, high retry, long duration)

    - Retry pattern analysis

    - Cost estimation based on token usage

    - Read-only analysis only (no execution modification)

    

    Security Constraints:

    - Tenant Isolation: all operations require tenant_id

    - Read-only: no modification to execution data

    - Does not bypass MCP or Human Gate

    """

    

    def __init__(self, db: Session, tenant_id: int):

        """Initialize Performance Analyzer.

        

        Args:

            db: Database session

            tenant_id: Current tenant ID for isolation

        """

        self._db = db

        self._tenant_id = tenant_id

        self._checkpoint = ExecutionCheckpoint(db, tenant_id)

    

    def analyze_execution(self, execution_id: str, graph: Graph) -> OptimizationReport:

        """Analyze execution performance and generate optimization report.

        

        Args:

            execution_id: Target execution ID

            graph: Execution graph to analyze

            

        Returns:

            OptimizationReport with performance analysis

            

        Raises:

            PermissionError: If tenant isolation violated

            ValueError: If execution not found

        """

        # Verify tenant isolation

        if graph.tenant_id != self._tenant_id:

            raise PermissionError("Graph belongs to different tenant")

        

        # Get execution steps from database

        steps = self._db.query(AgentExecutionStep).filter(

            AgentExecutionStep.task_id == int(execution_id.split("-")[-1], 16)

        ).all()

        

        # Calculate performance metrics

        total_duration = self._calculate_total_duration(steps)

        node_durations = self._get_node_durations(graph, steps)

        retry_data = self._analyze_retries(steps)

        token_data = self._analyze_token_usage(steps)

        

        # Detect bottlenecks

        bottlenecks = self._detect_bottlenecks(node_durations, retry_data, steps)

        

        # Calculate performance score (0-100)

        performance_score = self._calculate_performance_score(

            total_duration,

            retry_data,

            token_data,

            len([s for s in steps if s.status == NodeStatus.COMPLETED])

        )

        

        # Estimate cost (based on token usage)

        cost_estimate = self._estimate_cost(token_data)

        

        # Get failed nodes

        failed_nodes = [

            step.step_id for step in steps 

            if step.status == NodeStatus.FAILED

        ]

        

        # Generate recommendations

        recommendations = self._generate_recommendations(

            bottlenecks, retry_data, token_data, failed_nodes

        )

        

        # Create optimization report

        report = OptimizationReport(

            execution_id=execution_id,

            performance_score=performance_score,

            bottlenecks=bottlenecks,

            failed_nodes=failed_nodes,

            retry_patterns=retry_data,

            cost_estimate=cost_estimate,

            recommendations=recommendations

        )

        

        return report

    

    def _calculate_total_duration(self, steps: List[AgentExecutionStep]) -> float:

        """Calculate total execution duration in seconds."""

        total = 0.0

        for step in steps:

            if step.started_at and step.completed_at:

                start = datetime.fromisoformat(step.started_at.replace('Z', '+00:00'))

                end = datetime.fromisoformat(step.completed_at.replace('Z', '+00:00'))

                total += (end - start).total_seconds()

        return total

    

    def _get_node_durations(

        self, 

        graph: Graph, 

        steps: List[AgentExecutionStep]

    ) -> Dict[str, float]:

        """Calculate duration for each node."""

        durations = {}

        for step in steps:

            if step.started_at and step.completed_at:

                start = datetime.fromisoformat(step.started_at.replace('Z', '+00:00'))

                end = datetime.fromisoformat(step.completed_at.replace('Z', '+00:00'))

                durations[step.step_id] = (end - start).total_seconds()

        return durations

    

    def _analyze_retries(self, steps: List[AgentExecutionStep]) -> Dict[str, Any]:

        """Analyze retry patterns from execution history."""

        retry_count = 0

        retry_steps = []

        

        for step in steps:

            if step.result_summary and "retry" in step.result_summary.lower():

                retry_count += 1

                retry_steps.append(step.step_id)

        

        return {

            "total_retries": retry_count,

            "retry_rate": retry_count / len(steps) if steps else 0,

            "retry_steps": retry_steps

        }

    

    def _analyze_token_usage(self, steps: List[AgentExecutionStep]) -> Dict[str, int]:

        """Analyze token usage across steps."""

        total_tokens = 0

        for step in steps:

            if hasattr(step, 'token_usage') and step.token_usage:

                total_tokens += step.token_usage.get("total_tokens", 0)

        return {"total_tokens": total_tokens}

    

    def _detect_bottlenecks(

        self, 

        node_durations: Dict[str, float], 

        retry_data: Dict[str, Any],

        steps: List[AgentExecutionStep]

    ) -> List[Dict[str, Any]]:

        """Detect execution bottlenecks.

        

        Identifies:

        - Nodes with above-average duration

        - Nodes with high retry rates

        - Failed nodes

        """

        bottlenecks = []

        

        if not node_durations:

            return bottlenecks

        

        avg_duration = sum(node_durations.values()) / len(node_durations)

        

        # Slow nodes (above 2x average)

        for step_id, duration in node_durations.items():

            if duration > avg_duration * 2:

                bottlenecks.append({

                    "type": "slow_node",

                    "step_id": step_id,

                    "duration_seconds": round(duration, 2),

                    "avg_duration_seconds": round(avg_duration, 2),

                    "severity": "high" if duration > avg_duration * 3 else "medium"

                })

        

        # High retry steps

        retry_rate = retry_data.get("retry_rate", 0)

        if retry_rate > 0.2:  # >20% retry rate

            bottlenecks.append({

                "type": "high_retry",

                "step_ids": retry_data.get("retry_steps", []),

                "retry_rate": round(retry_rate * 100, 1),

                "severity": "medium" if retry_rate > 0.5 else "low"

            })

        

        return bottlenecks

    

    def _calculate_performance_score(

        self,

        total_duration: float,

        retry_data: Dict[str, Any],

        token_data: Dict[str, int],

        completed_steps: int

    ) -> float:

        """Calculate overall performance score (0-100).

        

        Factors:

        - Execution duration (40% weight)

        - Retry rate (30% weight)

        - Token efficiency (20% weight)

        - Completion rate (10% weight)

        """

        # Duration score: inverse of log(duration + 1)

        duration_score = min(40, 40 / math.log(total_duration + 2))

        

        # Retry score: penalize high retry rates

        retry_rate = retry_data.get("retry_rate", 0)

        retry_score = 30 * (1 - min(retry_rate * 2, 1))

        

        # Token score: based on token count (lower = better)

        total_tokens = token_data.get("total_tokens", 0)

        token_score = 20 / (1 + math.log(total_tokens / 1000 + 1))

        

        # Completion score: based on completed steps

        completion_rate = completed_steps / max(1, len(self._db.query(AgentExecutionStep).filter(

            AgentExecutionStep.task_id == int(self._execution_id.split("-")[-1], 16)

        ).all()))

        completion_score = 10 * completion_rate

        

        total_score = duration_score + retry_score + token_score + completion_score

        return min(100, max(0, total_score))

    

    def _estimate_cost(self, token_data: Dict[str, int]) -> float:

        """Estimate execution cost based on token usage.

        

        Uses approximate rates:

        - Input tokens: ~$0.0001 per 1K tokens

        - Output tokens: ~$0.0002 per 1K tokens

        

        Returns:

            Estimated cost in USD

        """

        total_tokens = token_data.get("total_tokens", 0)

        # Simplified estimate - in production would use actual model rates

        return (total_tokens / 1000) * 0.00015  # Average rate

    

    def _generate_recommendations(

        self,

        bottlenecks: List[Dict[str, Any]],

        retry_data: Dict[str, Any],

        token_data: Dict[str, int],

        failed_nodes: List[str]

    ) -> List[str]:

        """Generate optimization recommendations based on analysis."""

        recommendations = []

        

        # Slow node recommendations

        slow_nodes = [b for b in bottlenecks if b["type"] == "slow_node"]

        if slow_nodes:

            recommendations.append(

                f"Optimize slow nodes: {', '.join([b['step_id'] for b in slow_nodes])} - consider caching or parallelization"

            )

        

        # Retry recommendations

        high_retry = [b for b in bottlenecks if b["type"] == "high_retry"]

        if high_retry:

            recommendations.append(

                f"Investigate retry patterns: {len(high_retry)} steps with high retry rates - verify tool availability and error handling"

            )

        

        # Failed node recommendations

        if failed_nodes:

            recommendations.append(

                f"Address failed nodes: {', '.join(failed_nodes)} - review error logs and validate input data"

            )

        

        # Token recommendations

        total_tokens = token_data.get("total_tokens", 0)

        if total_tokens > 10000:

            recommendations.append(

                "High token usage: consider reducing context size or using more concise prompts"

            )

        

        # General recommendations

        recommendations.append("Review execution graph for unnecessary sequential steps that could be parallelized")

        recommendations.append("Validate tool selection - ensure appropriate tools are being used for each step type")

        

        return recommendations
