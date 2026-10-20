"""Agent Autonomous Optimization Runtime (Phase C5-3) - Performance Analysis & Optimization.

Core Components:
1. Performance Analyzer: Execution performance analysis and bottleneck detection
2. Agent Evaluator: Multi-dimensional agent evaluation (success, approval, efficiency)
3. Execution Learning: Historical pattern collection and insight generation
4. Strategy Optimizer: Graph/tool ordering/prompt/context optimization suggestions
5. Tool Selector: Tool recommendation and selection analysis
6. Cost Analyzer: Token usage and execution cost optimization
7. Failure Analyzer: Failure pattern detection and risk insight

Security Constraints:
- Tenant Isolation: all operations bound to tenant_id
- Read-only analysis: no modification to executions or business data
- Human Gate required for all optimization suggestions (no auto-apply)
- No Provider bypass: all tool/execution calls via MCP Runtime
"""

from .performance_analyzer import PerformanceAnalyzer, OptimizationReport
from .agent_evaluator import AgentEvaluator, EvaluationScore
from .execution_learning import ExecutionLearning, LearningPattern
from .strategy_optimizer import StrategyOptimizer, OptimizationSuggestion
from .tool_selector_analyzer import ToolSelectorAnalyzer, ToolRecommendation
from .cost_analyzer import CostAnalyzer, CostReport
from .failure_analyzer import FailureAnalyzer, FailureInsight
from .api import router

__all__ = [
    # Performance Analysis
    "PerformanceAnalyzer",
    "OptimizationReport",
    
    # Agent Evaluation
    "AgentEvaluator",
    "EvaluationScore",
    
    # Execution Learning
    "ExecutionLearning",
    "LearningPattern",
    
    # Strategy Optimization
    "StrategyOptimizer",
    "OptimizationSuggestion",
    
    # Tool Selection
    "ToolSelectorAnalyzer",
    "ToolRecommendation",
    
    # Cost Optimization
    "CostAnalyzer",
    "CostReport",
    
    # Failure Detection
    "FailureAnalyzer",
    "FailureInsight",
    
    # API
    "router",
]
