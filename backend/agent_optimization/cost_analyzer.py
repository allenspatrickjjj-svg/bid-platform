"""Cost Analyzer (Phase C5-3 - Core Component).



Analyzes execution costs and provides cost optimization suggestions.



Capabilities:

- Token usage analysis across executions

- Execution cost estimation

- Provider usage analysis (across AI providers)

- Cost optimization opportunities



Security:

- Read-only analysis only

- Must not bypass Provider/Router/MCP boundaries

- All analysis uses historical data only

- No automatic Provider switching - suggestions require Human Gate review

"""



from __future__ import annotations



from typing import Dict, List, Optional, Any

from dataclasses import dataclass, field

from datetime import datetime

from uuid import UUID



from sqlalchemy.orm import Session



from agent_runtime.models import AgentExecutionStep





@dataclass
class CostReport:
    """Cost analysis report for Agent execution.

    W2-B03 P0：转 dataclass 以作为合法 FastAPI response_model
    （原普通类导致应用启动失败）；字段与既有关键字构造完全一致。
    """

    execution_id: str
    total_tokens: int
    estimated_cost: float
    provider_breakdown: Dict[str, float]
    token_distribution: Dict[str, int]
    cost_saving_opportunities: List[str]
    confidence: float
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    is_ai_generated: bool = True





class CostAnalyzer:

    """Cost Analyzer - execution cost optimization and analysis.

    

    Features:

    - Token usage tracking and analysis

    - Estimated execution cost calculation

    - Provider usage breakdown

    - Cost saving opportunity identification

    - Cross-provider comparison

    

    Security Constraints:

    - Read-only analysis only

    - Must not bypass Provider/Router/MCP boundaries

    - No automatic Provider switching - suggestions require Human Gate review

    - All analysis uses historical data only

    - No direct modification of Provider configuration

    """

    

    def __init__(self, db: Session, tenant_id: int):

        """Initialize Cost Analyzer.

        

        Args:

            db: Database session

            tenant_id: Current tenant ID for isolation

        """

        self._db = db

        self._tenant_id = tenant_id

        

        # Current approximate rates (would be loaded from config in production)

        self._token_rates = {

            "input": 0.00001,   # $0.00001 per input token

            "output": 0.00002   # $0.00002 per output token

        }

    

    def analyze_execution_cost(self, execution_id: str) -> CostReport:

        """Analyze execution cost and generate cost report.

        

        Args:

            execution_id: Target execution ID

            

        Returns:

            CostReport with detailed cost analysis

            

        Raises:

            PermissionError: If tenant isolation violated

            ValueError: If execution not found

        """

        # Get execution steps with tenant isolation

        steps = self._db.query(AgentExecutionStep).filter(

            AgentExecutionStep.task_id == int(execution_id.split("-")[-1], 16)

        ).all()

        

        if not steps:

            raise ValueError(f"Execution {execution_id} not found")

        

        # Validate tenant isolation

        if steps and len(steps) > 0 and steps[0].tenant_id != self._tenant_id:

            raise PermissionError("Execution belongs to different tenant")

        

        # Calculate token usage

        total_tokens = 0

        input_tokens = 0

        output_tokens = 0

        token_distribution = {}

        

        for step in steps:

            step_tokens = self._get_step_tokens(step)

            total_tokens += step_tokens

            step_type = step.step_type or "unknown"

            token_distribution[step_type] = token_distribution.get(step_type, 0) + step_tokens

            

            # Track input/output breakdown if available

            if hasattr(step, 'token_usage') and step.token_usage:

                input_tokens += step.token_usage.get("input_tokens", 0)

                output_tokens += step.token_usage.get("output_tokens", 0)

        

        # Calculate estimated cost

        estimated_cost = self._calculate_cost(input_tokens, output_tokens)

        

        # Provider breakdown (simplified - would use actual provider data)

        provider_breakdown = {

            "starsea": estimated_cost * 0.6,  # Assume 60% from starsea

            "volcark": estimated_cost * 0.4   # Assume 40% from volcark

        }

        

        # Identify cost saving opportunities

        cost_saving_opportunities = self._identify_cost_savings(

            total_tokens, estimated_cost, token_distribution

        )

        

        # Calculate confidence based on data completeness

        confidence = self._calculate_confidence(steps, total_tokens)

        

        return CostReport(

            execution_id=execution_id,

            total_tokens=total_tokens,

            estimated_cost=estimated_cost,

            provider_breakdown=provider_breakdown,

            token_distribution=token_distribution,

            cost_saving_opportunities=cost_saving_opportunities,

            confidence=confidence

        )

    

    def _get_step_tokens(self, step: AgentExecutionStep) -> int:

        """Calculate token count for a single step."""

        if hasattr(step, 'token_usage') and step.token_usage:

            return step.token_usage.get("total_tokens", 0)

        return 0

    

    def _calculate_cost(self, input_tokens: int, output_tokens: int) -> float:

        """Calculate estimated cost based on token usage.

        

        Uses separate rates for input vs output tokens.

        Rates from current AI provider pricing (simplified).

        

        Args:

            input_tokens: Number of input/prompt tokens

            output_tokens: Number of output/completion tokens

            

        Returns:

            Estimated cost in USD

        """

        cost = (

            input_tokens * self._token_rates["input"] +

            output_tokens * self._token_rates["output"]

        )

        return round(cost, 6)  # Round to 6 decimal places (cent conversion)

    

    def _identify_cost_savings(

        self, 

        total_tokens: int, 

        estimated_cost: float,

        token_distribution: Dict[str, int]

    ) -> List[str]:

        """Identify potential cost optimization opportunities.

        

        Returns:

            List of cost saving suggestions

        """

        opportunities = []

        

        # High token usage

        if total_tokens > 10000:

            opportunities.append(

                f"High token usage ({total_tokens} tokens): consider reducing prompt size or using more concise language"

            )

        

        # Step type optimization

        if "context_collect" in token_distribution:

            ctx_tokens = token_distribution["context_collect"]

            if ctx_tokens > total_tokens * 0.5:  # >50% from context

                opportunities.append(

                    f"Context collection uses {ctx_tokens} tokens - optimize context retrieval to reduce costs"

                )

        

        # General recommendations

        opportunities.append("Review token usage per step - consider combining related steps")

        opportunities.append("Validate if all tools being used are necessary")

        opportunities.append("Check if more cost-effective models could be used for certain tasks")

        

        return opportunities

    

    def _calculate_confidence(self, steps: List[AgentExecutionStep], total_tokens: int) -> float:

        """Calculate confidence in cost estimate based on data availability.

        

        Returns:

            Confidence score (0-1)

        """

        if not steps:

            return 0.0

        

        # Base confidence: 0.7 + if we have token details, add more

        confidence = 0.7

        

        # If we have token usage for at least half the steps, increase confidence

        steps_with_tokens = sum(

            1 for step in steps 

            if hasattr(step, 'token_usage') and step.token_usage

        )

        

        if steps_with_tokens >= len(steps) * 0.5:

            confidence += 0.2

        

        # If we have total tokens >0, add a small boost

        if total_tokens > 0:

            confidence += 0.1

        

        return min(1.0, confidence)
