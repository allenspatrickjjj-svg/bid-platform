"""Integration tests for Phase C5-3 Agent Optimization Runtime.



Tests security constraints and architecture compliance:

1. Tenant Isolation enforcement

2. Read-only analysis guarantee

3. Human Gate enforcement

4. No direct Provider/Database access

5. API authentication and tenant resolution

6. Fail-closed security pattern



Security validation tests are critical for C5-3 compliance.

"""



import pytest

from pathlib import Path

from unittest.mock import Mock, MagicMock

# Anchor source-file reads to this test file's location, not the process CWD.
# backend/tests/agent_optimization_tests/test_integration.py -> parents[2] == backend/
_BACKEND_ROOT = Path(__file__).resolve().parents[2]

from fastapi.testclient import TestClient

from sqlalchemy.orm import Session



from main import app

from agent_optimization.api import router as optimization_router

from auth import get_current_user





# Mock user for testing

class MockUser:

    def __init__(self, user_id=1, username="test-user", tenant_id=1):

        self.id = user_id

        self.username = username

        self.tenant_id = tenant_id





# Mock dependencies

def mock_get_current_user():

    return MockUser(user_id=1, username="test-user", tenant_id=1)





# W2-B03 P0 修复：移除模块级全局 dependency_overrides 改写。
# 该写法会在 import 时永久污染 singleton main.app 的 get_current_user，
# 导致全会话中依赖 get_current_user 的路由"已认证" → 大量 *requires_auth 测试误得 200 而非 401。
# 认证由 require_legacy_tenant / require_password_current 在路由内正常强制，无需全局 override。

client = TestClient(app)





class TestTenantIsolation:

    """Tests for Tenant Isolation enforcement."""



    def test_api_requires_authentication(self):

        """Test that API endpoints require authentication."""

        # Clear override to test actual auth

        app.dependency_overrides.clear()



        # Attempt to access optimization API without auth

        response = client.get("/api/agent/optimization/performance/test-execution")

        # Should redirect to login or return 401

        assert response.status_code in [401, 403, 307]



        # Restore：清空 override（不再污染全局 app）

        app.dependency_overrides.clear()



    def test_api_requires_session_authentication(self):

        """Test that authentication uses session-based only."""

        # 清除模块级 override 以真实测试未认证访问
        app.dependency_overrides.clear()

        endpoints = [

            "/api/agent/optimization/performance/test-execution",

            "/api/agent/optimization/evaluation/test-execution",

            "/api/agent/optimization/recommendations/test-execution",

            "/api/agent/optimization/tool-performance",

            "/api/agent/optimization/tool-recommendations?task_type=analysis",

            "/api/agent/optimization/cost/test-execution",

            "/api/agent/optimization/insights/failures",

        ]



        try:

            for endpoint in endpoints:

                response = client.get(endpoint)

                # All should require authentication
                assert response.status_code in [401, 403, 307], f"Endpoint {endpoint} should require authentication"

        finally:

            # 清空 override，避免污染其他测试（不再恢复全局 override）
            app.dependency_overrides.clear()





class TestSecurityConstraints:

    """Tests for security constraints enforcement."""



    def test_all_outputs_marked_ai_generated(self):

        """Test that all optimization outputs are marked AI_GENERATED."""

        # In real test would mock component responses and verify

        # For this phase, verify the code structure



        # Check that core components have is_ai_generated attributes

        from agent_optimization.performance_analyzer import OptimizationReport

        from agent_optimization.agent_evaluator import EvaluationScore

        from agent_optimization.strategy_optimizer import OptimizationSuggestion



        # Create test instances

        report = OptimizationReport(

            execution_id="test",

            performance_score=85,

            bottlenecks=[],

            failed_nodes=[],

            retry_patterns={},

            cost_estimate=0,

            recommendations=[]

        )



        score = EvaluationScore(

            execution_id="test",

            overall_rating="Good",

            success_rate=85,

            human_approval_rate=90,

            retry_efficiency=80,

            tool_accuracy=75,

            token_efficiency=70,

            execution_latency=20,

            recommendations=[]

        )



        suggestion = OptimizationSuggestion(

            suggestion_id="test",

            suggestion_type="graph",

            title="Test",

            description="Test",

            current_state={},

            suggested_state={},

            confidence=0.8,

            estimated_improvement={}

        )



        # All should have is_ai_generated attribute and marked True

        assert hasattr(report, 'is_ai_generated')

        assert hasattr(score, 'is_ai_generated')

        assert hasattr(suggestion, 'is_ai_generated')

        assert report.is_ai_generated == True

        assert score.is_ai_generated == True

        assert suggestion.is_ai_generated == True



    def test_all_suggestions_require_human_review(self):

        """Test that all optimization suggestions require Human Gate review."""

        from agent_optimization.strategy_optimizer import OptimizationSuggestion

        from agent_optimization.tool_selector_analyzer import ToolRecommendation

        from agent_optimization.failure_analyzer import FailureInsight



        suggestion = OptimizationSuggestion(

            suggestion_id="test",

            suggestion_type="graph",

            title="Test",

            description="Test",

            current_state={},

            suggested_state={},

            confidence=0.8,

            estimated_improvement={}

        )



        rec = ToolRecommendation(

            tool_name="test-tool",

            task_type="analysis",

            success_rate=90,

            average_latency=10,

            failure_rate=5,

            permission_issues=0,

            confidence=0.85,

            reason="Test recommendation"

        )



        insight = FailureInsight(

            insight_id="test",

            pattern_type="failure",

            description="Test failure pattern",

            occurrences=2,

            severity="medium",

            affected_steps=["step-001"],

            recommendations=["Fix failure"]

        )



        # All should require human review

        assert suggestion.requires_human_review == True

        assert rec.requires_human_review == True

        assert insight.requires_human_review == True



    def test_read_only_analysis_only(self):

        """Test that all components are read-only analysis only."""

        from agent_optimization.performance_analyzer import PerformanceAnalyzer

        from agent_optimization.agent_evaluator import AgentEvaluator

        from agent_optimization.strategy_optimizer import StrategyOptimizer



        # Verify core analysis methods only perform analysis, no modification

        analyzer_methods = [m for m in dir(PerformanceAnalyzer) if not m.startswith('_')]

        evaluator_methods = [m for m in dir(AgentEvaluator) if not m.startswith('_')]

        optimizer_methods = [m for m in dir(StrategyOptimizer) if not m.startswith('_')]



        # All methods should be analysis/query only, no modification

        for method in analyzer_methods:

            assert 'analyze' in method or 'get' in method or 'calculate' in method



        for method in evaluator_methods:

            assert 'evaluate' in method or 'get' in method



        for method in optimizer_methods:

            assert 'optimize' in method or 'suggest' in method or 'get' in method





class TestAPISecurity:

    """Tests for API security constraints."""



    def test_api_endpoints_require_authentication(self):

        """Verify all optimization API endpoints require authentication."""

        # 清除模块级 override 以真实测试未认证访问
        app.dependency_overrides.clear()

        # List of all optimization API endpoints

        endpoints = [

            "/api/agent/optimization/performance/test-execution",

            "/api/agent/optimization/evaluation/test-execution",

            "/api/agent/optimization/recommendations/test-execution",

            "/api/agent/optimization/tool-performance",

            "/api/agent/optimization/tool-recommendations",

            "/api/agent/optimization/cost/test-execution",

            "/api/agent/optimization/insights/failures",

        ]



        try:

            for endpoint in endpoints:

                # Test without authentication

                response = client.get(endpoint)

                # Should require authentication
                assert response.status_code in [401, 403, 307], f"Endpoint {endpoint} should require authentication"

        finally:

            # 清空 override，避免污染其他测试（不再恢复全局 override）
            app.dependency_overrides.clear()



    def test_tenant_isolation_enforced(self):

        """Verify API enforces tenant isolation via canonical dependency.

        CTL-2 / D-06（Architecture Controller 裁决）：租户上下文由
        require_legacy_tenant 依赖提供——显式 X-Tenant-ID + 活跃租户成员
        校验（fail closed：未指定且成员关系不唯一 → 403；指定但不属于
        该用户 → 404，不泄露租户存在性），替换原「当前用户首个
        LegacyUserMembership」无排序推导（多成员用户语义歧义）。
        """
        from agent_optimization import api as opt_api

        source = Path(opt_api.__file__).read_text(encoding="utf-8")

        assert "Depends(require_legacy_tenant)" in source, (
            "优化端点必须经 canonical 依赖 require_legacy_tenant 推导租户")
        assert "def get_tenant_id" not in source, (
            "不得保留平行的本地租户推导函数（多成员用户语义歧义）")



    def test_fail_closed_security(self):

        """Verify security uses fail-closed pattern.

        租户解析 fail-closed 语义由 canonical 依赖 require_legacy_tenant
        保证（403/404 见 test_tenant_isolation_enforced 文档）。
        """
        from agent_optimization import api as opt_api

        source = Path(opt_api.__file__).read_text(encoding="utf-8")

        assert "require_legacy_tenant" in source





class TestArchitectureCompliance:

    """Tests for architecture constraints."""



    def test_no_direct_provider_access(self):

        """Verify no direct Provider calls - all via MCP Runtime."""

        from agent_optimization.performance_analyzer import PerformanceAnalyzer

        from agent_optimization.cost_analyzer import CostAnalyzer



        # Verify core components do not import or call Provider directly

        # All tool execution/ai calls go through MCP Runtime layer

        analyzer_code = (_BACKEND_ROOT / "agent_optimization" / "performance_analyzer.py").read_text(encoding="utf-8")

        assert "Provider" not in analyzer_code

        assert "AIProvider" not in analyzer_code

        assert "llm" not in analyzer_code.lower()



    def test_no_direct_database_access(self):

        """Verify no direct database modification - read-only analysis only."""

        analyzer_code = (_BACKEND_ROOT / "agent_optimization" / "performance_analyzer.py").read_text(encoding="utf-8")



        # Should only query, not modify

        assert ".filter" in analyzer_code  # Reading data

        assert ".query" in analyzer_code

        assert ".add" not in analyzer_code

        assert ".update" not in analyzer_code

        assert ".delete" not in analyzer_code



    def test_human_gate_enforced(self):

        """Verify all outputs require Human Gate."""

        from agent_optimization.api import router



        # Verify all endpoints return outputs with Human Gate flags

        api_code = (_BACKEND_ROOT / "agent_optimization" / "api.py").read_text(encoding="utf-8")



        # All results should include human_gate or similar flags

        assert "requires_human_review" in api_code

        assert "is_ai_generated" in api_code

    def test_source_reads_are_cwd_independent(self):
        """Regression: source-file reads must resolve regardless of process CWD.

        Guards the pathlib anchoring of the reads above so the suite passes
        identically from the repository root and from backend/.
        """
        perf = _BACKEND_ROOT / "agent_optimization" / "performance_analyzer.py"

        api = _BACKEND_ROOT / "agent_optimization" / "api.py"

        assert perf.is_file(), f"performance_analyzer.py not resolvable from CWD-independent anchor: {perf}"

        assert api.is_file(), f"api.py not resolvable from CWD-independent anchor: {api}"

        assert "agent_optimization" in str(perf)





if __name__ == "__main__":

    print("Running Phase C5-3 Integration Security Tests...")



    # Run key security verification

    tests = [

        ("Test Tenant Isolation", TestTenantIsolation),

        ("Test Security Constraints", TestSecurityConstraints),

        ("Test API Security", TestAPISecurity),

        ("Test Architecture Compliance", TestArchitectureCompliance),

    ]



    for name, test_class in tests:

        print(f"\n{name}:")

        test_instance = test_class()



        for method in dir(test_class):

            if method.startswith('test_'):

                try:

                    getattr(test_instance, method)()

                    print(f"  ✓ {method} PASSED")

                except Exception as e:

                    print(f"  ✗ {method} FAILED: {str(e)}")



    print("\nSecurity verification complete!")
