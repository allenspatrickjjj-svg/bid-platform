"""Agent Optimization API Layer (Phase C5-3).



REST API endpoints for Agent Optimization and Analysis features.



Endpoints:

- GET /api/agent/optimization/{execution_id}: Get performance optimization report

- GET /api/agent/evaluation/{execution_id}: Get agent evaluation score

- GET /api/agent/recommendations/{execution_id}: Get optimization suggestions

- GET /api/agent/insights/failures: Get failure pattern insights



Security:

- Tenant Isolation: All endpoints require authenticated session

- Session-based authentication only

- All results are tenant-isolated

- Fail closed on authentication/authorization

- All outputs marked AI_GENERATED

- Human Gate required for any changes



API Prefix: /api/agent/optimization

"""



from __future__ import annotations



from typing import Dict, List, Optional, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from sqlalchemy.orm import Session



from database import get_db

from auth import require_password_current
from legacy_tenant_http import require_legacy_tenant

from models import User



# Import all optimization components

from .performance_analyzer import PerformanceAnalyzer, OptimizationReport

from .agent_evaluator import AgentEvaluator, EvaluationScore

from .strategy_optimizer import StrategyOptimizer, OptimizationSuggestion

from .tool_selector_analyzer import ToolSelectorAnalyzer, ToolRecommendation

from .cost_analyzer import CostAnalyzer, CostReport

from .failure_analyzer import FailureAnalyzer, FailureInsight





# CTL-2（Architecture Controller 裁决 D-06）：租户上下文改用平台 canonical 依赖
# require_legacy_tenant（显式 X-Tenant-ID + 活跃租户成员校验，fail closed），替换
# 原「当前用户首个 LegacyUserMembership」无排序推导（多成员用户语义歧义）。
# 原 get_tenant_id() 已删除，杜绝两条并行的租户推导路径。





# Create router with tag for API documentation

router = APIRouter(

    prefix="/api/agent/optimization",

    tags=["agent-optimization"],

    responses={status.HTTP_401_UNAUTHORIZED: {"description": "Not authenticated"}},

)





@router.get("/performance/{execution_id}", response_model=OptimizationReport)

def get_performance_optimization(

    execution_id: str,

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

    db: Session = Depends(get_db),

) -> OptimizationReport:

    """Get performance optimization report for an Agent execution.

    

    Returns:

        OptimizationReport with performance metrics, bottlenecks, and recommendations

    

    Security:

    - Requires authenticated session

    - Tenant-isolated results only

    - All analysis marked AI_GENERATED

    """

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    

    try:

        analyzer = PerformanceAnalyzer(db, tenant_id)

        report = analyzer.analyze_execution(execution_id, graph=None)

        

        # In production, graph would be passed or retrieved from DB

        # For this phase, return partial report with performance data

        return report

        

    except PermissionError as e:

        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    except ValueError as e:

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    except Exception as e:

        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analysis failed: {str(e)}")





@router.get("/evaluation/{execution_id}", response_model=EvaluationScore)

def get_agent_evaluation(

    execution_id: str,

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

    db: Session = Depends(get_db),

) -> EvaluationScore:

    """Get multi-dimensional evaluation score for an Agent execution.

    

    Returns:

        EvaluationScore with scores across all evaluation dimensions:

        - Success Rate (0-100)

        - Human Approval Rate (0-100)

        - Retry Efficiency (0-100)

        - Tool Selection Accuracy (0-100)

        - Token Efficiency (0-100)

        - Execution Latency (seconds)

    

    Security:

    - Requires authenticated session

    - Tenant-isolated results only

    - All results marked AI_GENERATED

    - Human Gate enforcement: all evaluations are suggestions only

    """

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    

    try:

        evaluator = AgentEvaluator(db, tenant_id)

        score = evaluator.evaluate_execution(execution_id)

        

        # Verify all results are AI_GENERATED

        assert score.is_ai_generated == True

        

        return score

        

    except PermissionError as e:

        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    except ValueError as e:

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    except Exception as e:

        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Evaluation failed: {str(e)}")





@router.get("/recommendations/{execution_id}", response_model=List[OptimizationSuggestion])

def get_optimization_recommendations(

    execution_id: str,

    include: List[str] = Query(["all"], description="Types of recommendations to include (graph, tool, prompt, context, all)"),

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

    db: Session = Depends(get_db),

) -> List[OptimizationSuggestion]:

    """Get optimization suggestions for an Agent execution.

    

    Args:

        execution_id: Target execution ID

        include: Types of recommendations to generate (default: all)

    

    Returns:

        List of OptimizationSuggestion instances, each requiring Human Gate review

    

    Security:

    - Requires authenticated session

    - All suggestions require Human Gate approval

    - No automatic application - must go through Future Execution review

    - All marked AI_GENERATED

    """

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    

    try:

        optimizer = StrategyOptimizer(db, tenant_id)

        suggestions = []

        

        # In production, would retrieve graph and steps

        # For this phase, return suggestion skeleton

        

        if "graph" in include or "all" in include:

            suggestions.extend(optimizer.optimize_graph(None))

        

        if "tool" in include or "all" in include:

            # Need steps for tool order suggestions

            from agent_runtime.models import AgentExecutionStep

            steps = db.query(AgentExecutionStep).filter(

                AgentExecutionStep.task_id == int(execution_id.split("-")[-1], 16)

            ).all()

            suggestions.extend(optimizer.optimize_tool_order(steps))

        

        if "prompt" in include or "all" in include:

            suggestions.extend(optimizer.optimize_prompt_strategy(execution_id))

        

        if "context" in include or "all" in include:

            suggestions.extend(optimizer.optimize_context_retrieval(execution_id))

        

        # Verify all suggestions require Human Gate

        for suggestion in suggestions:

            assert suggestion.requires_human_review == True

            assert suggestion.is_ai_generated == True

        

        return suggestions

        

    except PermissionError as e:

        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    except ValueError as e:

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    except Exception as e:

        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to generate recommendations: {str(e)}")





@router.get("/tool-performance", response_model=Dict[str, Any])

def get_tool_performance(

    tool_name: Optional[str] = Query(None, description="Filter by specific tool"),

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

    db: Session = Depends(get_db),

) -> Dict[str, Any]:

    """Get tool performance metrics for optimization.

    

    Provides:

    - Success rate per tool

    - Average latency

    - Failure frequency

    - Permission issue count

    

    Security:

    - Requires authenticated session

    - Tenant-isolated performance data

    """

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    

    try:

        analyzer = ToolSelectorAnalyzer(db, tenant_id)

        performance = analyzer.analyze_tool_performance(tool_name)

        return performance

        

    except Exception as e:

        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analysis failed: {str(e)}")





@router.get("/tool-recommendations", response_model=List[ToolRecommendation])

def get_tool_recommendations(

    task_type: str = Query(..., description="Task type to get recommendations for"),

    min_success_rate: float = Query(0.8, description="Minimum success rate (0-1)"),

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

    db: Session = Depends(get_db),

) -> List[ToolRecommendation]:

    """Get recommended tools for a specific task type.

    

    Args:

        task_type: Type of task to recommend tools for

        min_success_rate: Minimum required success rate (default: 0.8 = 80%)

    

    Returns:

        List of ToolRecommendation sorted by confidence

    

    Security:

    - Requires authenticated session

    - All recommendations require Human Gate approval

    - Must not bypass MCP Runtime - suggestions only

    """

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    

    try:

        analyzer = ToolSelectorAnalyzer(db, tenant_id)

        recommendations = analyzer.recommend_tool(

            task_type=task_type,

            required_accuracy=min_success_rate

        )

        

        # Verify all recommendations require Human Gate

        for rec in recommendations:

            assert rec.requires_human_review == True

            assert rec.is_ai_generated == True

        

        return recommendations

        

    except Exception as e:

        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Recommendations failed: {str(e)}")





@router.get("/cost/{execution_id}", response_model=CostReport)

def get_cost_analysis(

    execution_id: str,

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

    db: Session = Depends(get_db),

) -> CostReport:

    """Get cost analysis and optimization suggestions for execution.

    

    Returns:

        CostReport with token usage, estimated cost, and saving opportunities

    

    Security:

    - Requires authenticated session

    - All analysis uses historical data only

    - No automatic Provider switching - suggestions require Human Gate

    """

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    

    try:

        analyzer = CostAnalyzer(db, tenant_id)

        report = analyzer.analyze_execution_cost(execution_id)

        

        assert report.is_ai_generated == True

        return report

        

    except PermissionError as e:

        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    except ValueError as e:

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    except Exception as e:

        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Cost analysis failed: {str(e)}")





@router.get("/insights/failures", response_model=List[FailureInsight])

def get_failure_insights(

    execution_id: Optional[str] = Query(None, description="Filter by specific execution"),

    severity: Optional[str] = Query(None, description="Filter by severity: low, medium, high, critical"),

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

    db: Session = Depends(get_db),

) -> List[FailureInsight]:

    """Get failure pattern insights across executions.

    

    Args:

        execution_id: Optional specific execution ID

        severity: Optional filter by severity level

    

    Returns:

        List of FailureInsight instances with pattern analysis

    

    Security:

    - Requires authenticated session

    - All insights marked AI_GENERATED

    - Requires Human Gate review before addressing failures

    """

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    

    try:

        analyzer = FailureAnalyzer(db, tenant_id)

        insights = analyzer.analyze_failures(execution_id)

        

        # Filter by severity if specified

        if severity:

            insights = [i for i in insights if i.severity == severity.lower()]

        

        for insight in insights:

            assert insight.is_ai_generated == True

            assert insight.requires_human_review == True

        

        return insights

        

    except Exception as e:

        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Insight analysis failed: {str(e)}")
