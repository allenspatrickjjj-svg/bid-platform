"""W2-A02: AI Gateway Integration - Basic Tests.

Tests core functionality for Phase W2-A02:
1. Provider Resolver - primary/secondary resolution
2. Gateway Executor - execution boundary enforcement
3. Fallback Policy - primary/secondary fallback logic
4. Provider Health - availability tracking

Security:
- No direct provider calls
- All tests validate gateway boundary
- Tenant isolation checks
- No secret exposure
"""

import pytest
from unittest.mock import Mock, patch
from datetime import datetime

from ai.provider_resolver import (
    ProviderResolver,
    ResolvedProvider,
    ResolverChannel,
    ProviderFallbackPolicy,
)
from ai.entities import AdapterType
from ai.gateway_executor import GatewayProviderExecutor, ExecutionMode
from ai.provider_fallback import FallbackPolicy, FallbackExecutor
from ai.provider_health import ProviderHealthMonitor, HealthCheckResult, ProviderHealthStatus
from ai.provider_usage import ProviderUsageTracker


class TestProviderResolver:
    """Tests for Provider Resolver - channel and fallback resolution."""
    
    def test_resolve_primary(self):
        """Test resolving primary provider."""
        # Mock base registry
        mock_registry = Mock()
        
        # Create mock providers
        mock_provider = Mock()
        mock_provider.provider_id = "starsea"
        mock_provider.adapter = AdapterType.OPENAI_COMPAT
        mock_provider.enabled = True
        
        mock_registry.get.return_value = mock_provider
        
        # Create resolver
        resolver = ProviderResolver(mock_registry, tenant_id=1)
        
        # Resolve primary
        primary = resolver.resolve_primary()
        
        assert isinstance(primary, ResolvedProvider)
        assert primary.provider_id == "starsea"
        assert primary.channel == ResolverChannel.PRIMARY
        assert primary.enabled == True
    
    def test_resolve_secondary(self):
        """Test resolving secondary provider."""
        # Mock base registry
        mock_registry = Mock()
        
        # Create mock providers
        mock_provider = Mock()
        mock_provider.provider_id = "volcark"
        mock_provider.adapter = AdapterType.OPENAI_COMPAT
        mock_provider.enabled = True
        
        mock_registry.get.return_value = mock_provider
        
        # Create resolver
        resolver = ProviderResolver(mock_registry, tenant_id=1)
        
        # Resolve secondary
        secondary = resolver.resolve_secondary()
        
        assert isinstance(secondary, ResolvedProvider)
        assert secondary.provider_id == "volcark"
        assert secondary.channel == ResolverChannel.SECONDARY
        assert secondary.enabled == True
    
    def test_fallback_policy_primary_available(self):
        """Test fallback policy when primary is available."""
        # W2-B03 P0 修复：决策逻辑在 ai/provider_fallback.FallbackPolicy
        # （provider_resolver.ProviderFallbackPolicy 仅是配置容器，无决策方法）。
        policy = FallbackPolicy()

        # Primary available - no fallback
        should_fallback = policy.should_fallback(
            primary_status="AVAILABLE",
            fallback_attempts=0
        )

        assert should_fallback == False

    def test_fallback_policy_primary_degraded(self):
        """Test fallback policy when primary is degraded."""
        policy = FallbackPolicy(fallback_on_degraded=True)

        # Primary degraded - fallback allowed
        should_fallback = policy.should_fallback(
            primary_status="DEGRADED",
            fallback_attempts=0
        )

        assert should_fallback == True

    def test_fallback_policy_max_attempts(self):
        """Test fallback policy with max attempts limit."""
        policy = FallbackPolicy(max_fallbacks=1)

        # First fallback - allowed
        should_fallback1 = policy.should_fallback(
            primary_status="FAILED",
            fallback_attempts=0
        )
        assert should_fallback1 == True

        # Second fallback - max reached
        should_fallback2 = policy.should_fallback(
            primary_status="FAILED",
            fallback_attempts=1
        )
        assert should_fallback2 == False


class TestGatewayExecutor:
    """Tests for Gateway Provider Executor - boundary enforcement."""
    
    def test_execute_sync(self):
        """Test synchronous execution through gateway boundary."""
        # Mock registry
        mock_registry = Mock()
        
        # Create providers
        mock_primary = Mock()
        mock_primary.provider_id = "starsea"
        mock_primary.adapter = AdapterType.OPENAI_COMPAT
        mock_primary.enabled = True
        
        mock_registry.get.return_value = mock_primary
        
        # Mock adapter
        mock_adapter = Mock()
        mock_adapter.generate.return_value = Mock(
            content="Test response",
            request_id="req-123",
            finish_reason="stop",
            usage={"prompt_tokens": 10, "completion_tokens": 5},
            estimated_cost=0.001,
        )
        
        # Create executor
        from ai.provider_resolver import ProviderResolver as BaseResolver
        resolver = BaseResolver(mock_registry, tenant_id=1)
        executor = GatewayProviderExecutor(resolver, {"openai_compat": mock_adapter})
        
        # Execute
        mock_request = Mock()
        mock_request.provider_id = "starsea"
        mock_request.model_id = "deepseek-v4-flash"
        
        result = executor.execute(mock_request, mode=ExecutionMode.SYNC)
        
        assert result.provider_id == "starsea"
        assert result.content == "Test response"
        assert result.usage == {"prompt_tokens": 10, "completion_tokens": 5}
    
    def test_adapter_not_found(self):
        """Test error when adapter not registered."""
        # Mock registry（provider 可正常解析，但 adapter_registry 为空）
        mock_registry = Mock()
        mock_primary = Mock()
        mock_primary.provider_id = "starsea"
        mock_primary.adapter = AdapterType.OPENAI_COMPAT
        mock_primary.enabled = True
        mock_registry.get.return_value = mock_primary

        # Create executor
        from ai.provider_resolver import ProviderResolver as BaseResolver
        resolver = BaseResolver(mock_registry, tenant_id=1)
        executor = GatewayProviderExecutor(resolver, {})

        # Execute - should raise adapter unavailable
        mock_request = Mock()
        mock_request.provider_id = "starsea"

        with pytest.raises(Exception) as exc_info:
            executor.execute(mock_request)

        assert "Adapter not registered" in str(exc_info.value)


class TestProviderHealth:
    """Tests for Provider Health Monitor."""
    
    def test_record_health_check(self):
        """Test recording health check results."""
        monitor = ProviderHealthMonitor()
        
        # Record a check
        result = HealthCheckResult(
            provider_id="starsea",
            timestamp=datetime.now(),
            status=ProviderHealthStatus.AVAILABLE,
            latency_ms=100.5,
        )
        
        monitor.record_health_check(result)
        
        # Verify record exists
        history = monitor.get_health_history("starsea")
        assert len(history) == 1
        assert history[0].status == ProviderHealthStatus.AVAILABLE
    
    def test_current_status(self):
        """Test current status calculation."""
        monitor = ProviderHealthMonitor()
        
        # Record multiple checks
        for i in range(5):
            result = HealthCheckResult(
                provider_id="starsea",
                timestamp=datetime.now(),
                status=ProviderHealthStatus.AVAILABLE,
                latency_ms=100.0 + i,
            )
            monitor.record_health_check(result)
        
        # Get aggregated metrics
        metrics = monitor.get_metrics("starsea")
        assert metrics is not None
        assert metrics.current_status == ProviderHealthStatus.AVAILABLE
        assert metrics.total_checks == 5


class TestProviderUsage:
    """Tests for Provider Usage Tracker."""
    
    def test_record_execution(self):
        """Test recording execution metrics."""
        tracker = ProviderUsageTracker()
        
        # Record an execution
        record = tracker.record_execution(
            execution_id="exec-123",
            provider_id="starsea",
            model="deepseek-v4-flash",
            tenant_id=1,
            tokens_prompt=100,
            tokens_completion=50,
            estimated_cost=0.001,
            execution_duration_ms=500,
        )
        
        assert record.execution_id == "exec-123"
        assert record.tokens_total == 150
        assert record.success == True
    
    def test_get_provider_records(self):
        """Test querying provider records."""
        tracker = ProviderUsageTracker()
        
        # Record multiple executions
        for i in range(5):
            tracker.record_execution(
                execution_id=f"exec-{i}",
                provider_id="starsea",
                model="deepseek-v4-flash",
                tenant_id=1,
                tokens_prompt=100 + i,
                tokens_completion=50 + i,
                estimated_cost=0.001 + (i * 0.0001),
                execution_duration_ms=500 + i * 10,
            )
        
        # Get records
        records = tracker.get_provider_records("starsea", tenant_id=1, limit=10)
        assert len(records) == 5
        assert records[0].execution_id == "exec-4"


class TestSecurityConstraints:
    """Tests for security constraints enforcement."""
    
    def test_no_direct_provider_access(self):
        """Test no direct Provider access - all through gateway."""
        # Verify no direct Provider imports in gateway modules
        import ai.gateway_executor
        import ai.provider_resolver
        import ai.provider_fallback

        # Check that gateway modules don't import concrete provider clients/SDKs
        # （W2-B03 P0 修复：原断言 ``"Provider" not in resolver 源码`` 自相矛盾——
        # 该模块本身就是关于 Provider 的解析器；改为检查具体 SDK/客户端导入）
        gateway_src = open(ai.gateway_executor.__file__).read()
        resolver_src = open(ai.provider_resolver.__file__).read()
        fallback_src = open(ai.provider_fallback.__file__).read()

        for src in (gateway_src, resolver_src, fallback_src):
            assert "ProviderClient" not in src
            assert "import openai" not in src
            assert "import anthropic" not in src
            assert "import requests" not in src
            assert "import httpx" not in src
    
    def test_secret_masking(self):
        """Test that secrets are masked in all outputs."""
        from ai.provider_resolver import ResolvedProvider
        
        # Create resolved provider
        provider = ResolvedProvider(
            provider_id="starsea",
            channel=ResolverChannel.PRIMARY,
            priority=1,
            enabled=True,
            adapter="openai_compat",
            model="deepseek-v4-flash",
            timeout=60,
            retry_policy={"max_retries": 3},
        )
        
        # Convert to dict - should not have secrets
        provider_dict = provider.to_dict()
        
        assert "api_key" not in str(provider_dict).lower()
        assert "secret" not in str(provider_dict).lower()
        assert "env:" not in str(provider_dict).lower()


if __name__ == "__main__":
    print("Running W2-A02: AI Gateway Integration tests...")
    
    tests = [
        ("ProviderResolver", TestProviderResolver),
        ("GatewayExecutor", TestGatewayExecutor),
        ("ProviderHealth", TestProviderHealth),
        ("ProviderUsage", TestProviderUsage),
        ("SecurityConstraints", TestSecurityConstraints),
    ]
    
    passed = 0
    failed = 0
    
    for name, test_class in tests:
        print(f"\n{name}:")
        test_instance = test_class()
        
        for method in dir(test_class):
            if method.startswith('test_'):
                try:
                    getattr(test_instance, method)()
                    passed += 1
                    print(f"  ✓ {method} PASSED")
                except Exception as e:
                    failed += 1
                    print(f"  ✗ {method} FAILED: {str(e)}")
    
    print(f"\nTest Summary: {passed} passed, {failed} failed")
    
    if failed == 0:
        print("\n✅ All W2-A02 basic tests passed!")
    else:
        print(f"\n❌ {failed} tests failed")
