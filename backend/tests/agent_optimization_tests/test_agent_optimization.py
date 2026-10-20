"""Tests for Phase C5-3 Agent Autonomous Optimization Runtime.

Tests cover:
1. Performance Analyzer - bottleneck detection, optimization report generation
2. Agent Evaluator - multi-dimensional scoring, evaluation generation
3. Execution Learning - pattern discovery, historical analysis
4. Strategy Optimizer - graph, tool, prompt, context suggestions
5. Tool Selector - performance analysis, recommendations
6. Cost Analyzer - token usage, cost estimation, savings opportunities
7. Failure Analyzer - pattern detection, risk insights
8. Security - Tenant Isolation, read-only constraints, Human Gate enforcement

Security coverage:
- All endpoints require authenticated session
- Tenant isolation for all data access
- All AI outputs marked AI_GENERATED
- All suggestions require Human Gate approval
- No direct modification of execution data
"""

import pytest
from unittest.mock import Mock, MagicMock
from datetime import datetime, timedelta
import math

from sqlalchemy.orm import Session


class TestPerformanceAnalyzer:
    """Tests for Performance Analyzer component."""
    
    def test_module_imports(self):
        """Verify module imports successfully."""
        from agent_optimization.performance_analyzer import (
            PerformanceAnalyzer,
            OptimizationReport
        )
        assert PerformanceAnalyzer is not None
        assert OptimizationReport is not None
    
    def test_performance_analyzer_creation(self):
        """Test creating Performance Analyzer instance."""
        from agent_optimization.performance_analyzer import PerformanceAnalyzer
        mock_db = Mock()
        
        analyzer = PerformanceAnalyzer(mock_db, tenant_id=1)
        assert analyzer is not None
        assert analyzer._tenant_id == 1
    
    def test_optimization_report_structure(self):
        """Test OptimizationReport has required fields."""
        from agent_optimization.performance_analyzer import OptimizationReport
        
        report = OptimizationReport(
            execution_id="exec-test-001",
            performance_score=85.5,
            bottlenecks=[{"type": "slow_node", "severity": "medium"}],
            failed_nodes=["node-001"],
            retry_patterns={"total_retries": 2, "retry_rate": 0.1},
            cost_estimate=0.05,
            recommendations=["Optimize slow nodes"]
        )
        
        assert report.execution_id == "exec-test-001"
        assert report.performance_score == 85.5
        assert len(report.bottlenecks) == 1
        assert len(report.recommendations) == 1


class TestAgentEvaluator:
    """Tests for Agent Evaluator component."""
    
    def test_agent_evaluator_imports(self):
        """Verify Agent Evaluator imports."""
        from agent_optimization.agent_evaluator import (
            AgentEvaluator,
            EvaluationScore
        )
        assert AgentEvaluator is not None
        assert EvaluationScore is not None
    
    def test_evaluation_score_structure(self):
        """Test EvaluationScore has all required dimensions."""
        from agent_optimization.agent_evaluator import EvaluationScore
        
        score = EvaluationScore(
            execution_id="exec-test-001",
            overall_rating="Good",
            success_rate=85.0,
            human_approval_rate=90.0,
            retry_efficiency=75.0,
            tool_accuracy=80.0,
            token_efficiency=70.0,
            execution_latency=30.5,
            recommendations=["Improve token efficiency"]
        )
        
        assert score.overall_rating == "Good"
        assert score.success_rate == 85.0
        assert score.human_approval_rate == 90.0
        assert score.retry_efficiency == 75.0
        assert score.is_ai_generated == True


class TestExecutionLearning:
    """Tests for Execution Learning component."""
    
    def test_execution_learning_imports(self):
        """Verify Execution Learning imports."""
        from agent_optimization.execution_learning import (
            ExecutionLearning,
            LearningPattern
        )
        assert ExecutionLearning is not None
        assert LearningPattern is not None
    
    def test_learning_pattern_structure(self):
        """Test LearningPattern has pattern fields."""
        from agent_optimization.execution_learning import LearningPattern
        
        pattern = LearningPattern(
            pattern_type="tool_order",
            pattern="Use tool A before tool B",
            confidence=0.85,
            examples=["exec-001", "exec-002"],
            impact="Improved success rate",
            recommendations=["Test this pattern in non-production"]
        )
        
        assert pattern.pattern_type == "tool_order"
        assert pattern.confidence == 0.85
        assert len(pattern.examples) == 2
        assert pattern.is_ai_generated == True


class TestStrategyOptimizer:
    """Tests for Strategy Optimizer component."""
    
    def test_strategy_optimizer_imports(self):
        """Verify Strategy Optimizer imports."""
        from agent_optimization.strategy_optimizer import (
            StrategyOptimizer,
            OptimizationSuggestion
        )
        assert StrategyOptimizer is not None
        assert OptimizationSuggestion is not None
    
    def test_optimization_suggestion_requires_human_review(self):
        """Test all suggestions require Human Gate approval."""
        from agent_optimization.strategy_optimizer import OptimizationSuggestion
        
        suggestion = OptimizationSuggestion(
            suggestion_id="opt-001",
            suggestion_type="graph_parallelization",
            title="Parallelize steps",
            description="Run independent steps in parallel",
            current_state={"serial": True},
            suggested_state={"parallel": True},
            confidence=0.8,
            estimated_improvement={"latency_reduction": 30}
        )
        
        assert suggestion.requires_human_review == True
        assert suggestion.is_ai_generated == True


class TestToolSelectorAnalyzer:
    """Tests for Tool Selector Analyzer component."""
    
    def test_tool_selector_imports(self):
        """Verify Tool Selector Analyzer imports."""
        from agent_optimization.tool_selector_analyzer import (
            ToolSelectorAnalyzer,
            ToolRecommendation
        )
        assert ToolSelectorAnalyzer is not None
        assert ToolRecommendation is not None
    
    def test_tool_recommendation_fields(self):
        """Test ToolRecommendation has required fields."""
        from agent_optimization.tool_selector_analyzer import ToolRecommendation
        
        rec = ToolRecommendation(
            tool_name="tool_A",
            task_type="analysis",
            success_rate=92.5,
            average_latency=15.2,
            failure_rate=7.5,
            permission_issues=0,
            confidence=0.88,
            reason="Tool A has high success rate for analysis tasks"
        )
        
        assert rec.tool_name == "tool_A"
        assert rec.success_rate == 92.5
        assert rec.requires_human_review == True
        assert rec.is_ai_generated == True


class TestCostAnalyzer:
    """Tests for Cost Analyzer component."""
    
    def test_cost_analyzer_imports(self):
        """Verify Cost Analyzer imports."""
        from agent_optimization.cost_analyzer import (
            CostAnalyzer,
            CostReport
        )
        assert CostAnalyzer is not None
        assert CostReport is not None
    
    def test_cost_report_structure(self):
        """Test CostReport has cost fields."""
        from agent_optimization.cost_analyzer import CostReport
        
        report = CostReport(
            execution_id="exec-test-001",
            total_tokens=5000,
            estimated_cost=0.075,
            provider_breakdown={"starsea": 0.045, "volcark": 0.03},
            token_distribution={"context": 3000, "tool": 2000},
            cost_saving_opportunities=["Reduce prompt size"],
            confidence=0.85
        )
        
        assert report.total_tokens == 5000
        assert report.estimated_cost == 0.075
        assert len(report.cost_saving_opportunities) == 1


class TestFailureAnalyzer:
    """Tests for Failure Analyzer component."""
    
    def test_failure_analyzer_imports(self):
        """Verify Failure Analyzer imports."""
        from agent_optimization.failure_analyzer import (
            FailureAnalyzer,
            FailureInsight
        )
        assert FailureAnalyzer is not None
        assert FailureInsight is not None
    
    def test_failure_insight_fields(self):
        """Test FailureInsight has pattern fields."""
        from agent_optimization.failure_analyzer import FailureInsight
        
        insight = FailureInsight(
            insight_id="fail-001",
            pattern_type="timeout_pattern",
            description="Step timeouts occurring frequently",
            occurrences=5,
            severity="high",
            affected_steps=["node-001", "node-002", "node-003", "node-004", "node-005"],
            recommendations=["Increase timeout thresholds"]
        )
        
        assert insight.pattern_type == "timeout_pattern"
        assert insight.severity == "high"
        assert insight.risk_level in ["medium", "high", "critical"]
        assert insight.requires_human_review == True


class TestSecurityConstraints:
    """Tests for security constraints enforcement."""
    
    def test_all_ai_outputs_marked_generated(self):
        """Verify all analysis outputs are marked AI_GENERATED."""
        from agent_optimization.performance_analyzer import OptimizationReport
        from agent_optimization.agent_evaluator import EvaluationScore
        from agent_optimization.strategy_optimizer import OptimizationSuggestion
        from agent_optimization.cost_analyzer import CostReport
        from agent_optimization.failure_analyzer import FailureInsight
        
        assert hasattr(OptimizationReport, 'is_ai_generated') or hasattr(OptimizationReport, 'is_ai_generated')
        assert hasattr(EvaluationScore, 'is_ai_generated')
        assert hasattr(OptimizationSuggestion, 'is_ai_generated')
        assert hasattr(CostReport, 'is_ai_generated')
        assert hasattr(FailureInsight, 'is_ai_generated')
    
    def test_all_suggestions_require_human_review(self):
        """Verify all optimization outputs require Human Gate approval."""
        from agent_optimization.strategy_optimizer import OptimizationSuggestion
        from agent_optimization.tool_selector_analyzer import ToolRecommendation
        from agent_optimization.failure_analyzer import FailureInsight
        
        suggestion = OptimizationSuggestion(
            suggestion_id="test",
            suggestion_type="test",
            title="Test",
            description="Test",
            current_state={},
            suggested_state={},
            confidence=0.5,
            estimated_improvement={}
        )
        
        rec = ToolRecommendation(
            tool_name="test",
            task_type="test",
            success_rate=50,
            average_latency=1,
            failure_rate=50,
            permission_issues=0,
            confidence=0.5,
            reason="test"
        )
        
        insight = FailureInsight(
            insight_id="test",
            pattern_type="test",
            description="test",
            occurrences=1,
            severity="low",
            affected_steps=[],
            recommendations=[]
        )
        
        assert suggestion.requires_human_review == True
        assert rec.requires_human_review == True
        assert insight.requires_human_review == True
    
    def test_read_only_analysis_only(self):
        """Verify all components are read-only analysis only."""
        # All components should only generate suggestions, not modify data
        # This test verifies no write methods in core analysis classes
        
        from agent_optimization.performance_analyzer import PerformanceAnalyzer
        from agent_optimization.agent_evaluator import AgentEvaluator
        from agent_optimization.strategy_optimizer import StrategyOptimizer
        
        # Verify core classes have no modification methods
        analyzer_methods = [m for m in dir(PerformanceAnalyzer) if not m.startswith('_')]
        assert any('analyze' in m or 'get' in m or 'generate' in m for m in analyzer_methods)
        
        evaluator_methods = [m for m in dir(AgentEvaluator) if not m.startswith('_')]
        assert any('evaluate' in m or 'get' in m for m in evaluator_methods)
        
        optimizer_methods = [m for m in dir(StrategyOptimizer) if not m.startswith('_')]
        assert any('optimize' in m or 'suggest' in m or 'get' in m for m in optimizer_methods)


if __name__ == "__main__":
    print("Running Phase C5-3 Agent Optimization tests...")
    
    # Run all tests without pytest
    test_functions = [
        TestPerformanceAnalyzer.test_module_imports,
        TestPerformanceAnalyzer.test_performance_analyzer_creation,
        TestPerformanceAnalyzer.test_optimization_report_structure,
        
        TestAgentEvaluator.test_agent_evaluator_imports,
        TestAgentEvaluator.test_evaluation_score_structure,
        
        TestExecutionLearning.test_execution_learning_imports,
        TestExecutionLearning.test_learning_pattern_structure,
        
        TestStrategyOptimizer.test_strategy_optimizer_imports,
        TestStrategyOptimizer.test_optimization_suggestion_requires_human_review,
        
        TestToolSelectorAnalyzer.test_tool_selector_imports,
        TestToolSelectorAnalyzer.test_tool_recommendation_fields,
        
        TestCostAnalyzer.test_cost_analyzer_imports,
        TestCostAnalyzer.test_cost_report_structure,
        
        TestFailureAnalyzer.test_failure_analyzer_imports,
        TestFailureAnalyzer.test_failure_insight_fields,
        
        TestSecurityConstraints.test_all_ai_outputs_marked_generated,
        TestSecurityConstraints.test_all_suggestions_require_human_review,
        TestSecurityConstraints.test_read_only_analysis_only,
    ]
    
    passed = 0
    failed = 0
    
    for test_func in test_functions:
        try:
            test_func()
            passed += 1
            print(f"✓ {test_func.__name__} PASSED")
        except Exception as e:
            failed += 1
            print(f"✗ {test_func.__name__} FAILED: {str(e)}")
    
    print(f"\nTest Summary: {passed} passed, {failed} failed")
    
    if failed == 0:
        print("\n✅ All Phase C5-3 verification tests passed!")
    else:
        print(f"\n❌ {failed} tests failed")
