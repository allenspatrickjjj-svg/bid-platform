"""Tool Selector Analyzer (Phase C5-3 - Core Component).



Analyzes tool selection performance and provides tool recommendations.



Capabilities:

- Tool success rate analysis

- Latency performance by tool

- Failure frequency identification

- Permission failure analysis

- Optimal tool recommendations



Security:

- Read-only analysis only

- Must bypass MCP Runtime

- All recommendations require Human Gate review before application

- No direct tool execution

"""



from __future__ import annotations



from typing import Dict, List, Optional, Any

from dataclasses import dataclass, field

from datetime import datetime
from time_utils import utcnow

from uuid import UUID



from sqlalchemy.orm import Session



from agent_runtime.models import AgentExecutionStep





@dataclass
class ToolRecommendation:
    """Recommended tool for a specific task.

    W2-B03 P0：转 dataclass 以作为合法 FastAPI response_model
    （原普通类导致应用启动失败）；字段与既有关键字构造完全一致。
    requires_human_review 恒为 True（红线：AI 建议≠已批准）。
    """

    tool_name: str
    task_type: str
    success_rate: float
    average_latency: float
    failure_rate: float
    permission_issues: int
    confidence: float
    reason: str
    requires_human_review: bool = True
    created_at: str = field(default_factory=lambda: utcnow().isoformat())
    is_ai_generated: bool = True





class ToolSelectorAnalyzer:

    """Tool Selector Analyzer - performance analysis and recommendation.

    

    Features:

    - Tool success rate tracking

    - Latency performance analysis

    - Failure frequency identification

    - Permission failure detection

    - Optimal tool recommendations

    

    Security Constraints:

    - Read-only analysis only

    - Must bypass MCP Runtime: all analysis uses historical data only

    - No direct tool execution or modification

    - All recommendations must have Human Gate review before application

    - Cannot bypass MCP boundary

    """

    

    def __init__(self, db: Session, tenant_id: int):

        """Initialize Tool Selector Analyzer.

        

        Args:

            db: Database session

            tenant_id: Current tenant ID for isolation

        """

        self._db = db

        self._tenant_id = tenant_id

    

    def analyze_tool_performance(self, tool_name: Optional[str] = None) -> Dict[str, Any]:

        """Analyze tool performance metrics.

        

        Args:

            tool_name: Optional specific tool to analyze

            

        Returns:

            Dictionary with performance metrics for tools

        """

        query = self._db.query(AgentExecutionStep).filter(

            AgentExecutionStep.tenant_id == self._tenant_id

        )

        

        if tool_name:

            query = query.filter(AgentExecutionStep.tool_name == tool_name)

        

        steps = query.all()

        

        if not steps:

            return {

                "tool_count": 0,

                "total_executions": 0,

                "tools": []

            }

        

        # Group by tool

        tool_metrics = {}

        for step in steps:

            tool = step.tool_name or "unknown"

            if tool not in tool_metrics:

                tool_metrics[tool] = {

                    "executions": 0,

                    "successes": 0,

                    "failures": 0,

                    "total_duration": 0.0,

                    "permission_failures": 0

                }

            

            metric = tool_metrics[tool]

            metric["executions"] += 1

            

            if step.status == NodeStatus.COMPLETED:

                metric["successes"] += 1

            elif step.status == NodeStatus.FAILED:

                metric["failures"] += 1

            

            # Check for permission failures in error message

            if step.error_message and "permission" in step.error_message.lower():

                metric["permission_failures"] += 1

            

            # Calculate duration

            if step.started_at and step.completed_at:

                start = datetime.fromisoformat(step.started_at.replace('Z', '+00:00'))

                end = datetime.fromisoformat(step.completed_at.replace('Z', '+00:00'))

                metric["total_duration"] += (end - start).total_seconds()

        

        # Calculate derived metrics

        tools = []

        for tool, metrics in tool_metrics.items():

            total = metrics["executions"]

            successes = metrics["successes"]

            failures = metrics["failures"]

            

            tools.append({

                "tool_name": tool,

                "total_executions": total,

                "success_rate": (successes / total) * 100 if total > 0 else 0,

                "failure_rate": (failures / total) * 100 if total > 0 else 0,

                "average_latency": metrics["total_duration"] / total if total > 0 else 0,

                "permission_failures": metrics["permission_failures"]

            })

        

        return {

            "tool_count": len(tools),

            "total_executions": len(steps),

            "tools": sorted(tools, key=lambda x: x["success_rate"], reverse=True)

        }

    

    def recommend_tool(

        self, 

        task_type: str, 

        required_accuracy: float = 0.8

    ) -> List[ToolRecommendation]:

        """Recommend best tools for a given task type.

        

        Args:

            task_type: Type of task to find tools for

            required_accuracy: Minimum required success rate

            

        Returns:

            List of ToolRecommendation sorted by confidence

        """

        performance = self.analyze_tool_performance()

        recommendations = []

        

        for tool in performance["tools"]:

            # Recommend tools with success rate above threshold

            if tool["success_rate"] >= required_accuracy * 100:

                confidence = self._calculate_confidence(tool, task_type)

                

                recommendations.append(ToolRecommendation(

                    tool_name=tool["tool_name"],

                    task_type=task_type,

                    success_rate=tool["success_rate"],

                    average_latency=tool["average_latency"],

                    failure_rate=tool["failure_rate"],

                    permission_issues=tool["permission_failures"],

                    confidence=confidence,

                    reason=f"Tool {tool['tool_name']} has {tool['success_rate']:.1f}% success rate for similar tasks"

                ))

        

        # Sort by confidence descending

        recommendations.sort(key=lambda x: x.confidence, reverse=True)

        return recommendations

    

    def _calculate_confidence(self, tool: Dict[str, Any], task_type: str) -> float:

        """Calculate recommendation confidence for a tool.

        

        Factors:

        - Success rate (50% weight)

        - Execution volume (20% weight)

        - Low latency (15% weight)

        - No permission issues (15% weight)

        

        Returns:

            Confidence score (0-1)

        """

        # Success rate is primary factor

        success_score = tool["success_rate"] / 100 * 0.5

        

        # Volume - more executions = higher confidence

        volume_score = min(1.0, tool["total_executions"] / 100) * 0.2

        

        # Latency - lower = better

        latency_score = 1.0 / (1 + tool["average_latency"] / 10) * 0.15

        

        # Permission issues - fewer = better

        permission_score = 1.0

        if tool["permission_failures"] > 0:

            permission_score = max(0, 1 - tool["permission_failures"] / 10) * 0.15

        

        return success_score + volume_score + latency_score + permission_score
