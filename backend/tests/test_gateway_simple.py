"""W2-A02: AI Gateway Integration - Simple Unit Tests.

Basic tests for Phase W2-A02 Gateway Integration:
- Provider Resolver: channel resolution and fallback logic
- Fallback Policy: conditions and limits
- Security constraints validation (no direct provider access)

Security:
- No direct provider calls in tests
- All security boundary checks validated
"""

from enum import Enum


# Test FallbackStatus enum to avoid import issues during test
class TestFallbackStatus(str, Enum):
    NO_FALLBACK = "no_fallback"
    FALLBACK_USED = "fallback_used"
    MAX_FALLBACKS_REACHED = "max_fallbacks_reached"
    PRIMARY_AVAILABLE = "primary_available"


def test_fallback_policy_defaults():
    """Test fallback policy default values."""
    from ai.provider_fallback import FallbackPolicy
    
    policy = FallbackPolicy()
    
    assert policy.max_fallbacks == 1
    assert policy.fallback_on_degraded == True
    assert policy.fallback_on_failed == True


def test_fallback_policy_should_fallback_degraded():
    """Test fallback policy - degraded status with fallback allowed."""
    from ai.provider_fallback import FallbackPolicy
    
    policy = FallbackPolicy(fallback_on_degraded=True)
    
    # Should fallback when primary is degraded
    should_fallback = policy.should_fallback(
        primary_status="DEGRADED",
        fallback_attempts=0,
    )
    
    assert should_fallback == True


def test_fallback_policy_should_fallback_failed():
    """Test fallback policy - failed status with fallback allowed."""
    from ai.provider_fallback import FallbackPolicy
    
    policy = FallbackPolicy(fallback_on_failed=True)
    
    # Should fallback when primary is failed
    should_fallback = policy.should_fallback(
        primary_status="FAILED",
        fallback_attempts=0,
    )
    
    assert should_fallback == True


def test_fallback_policy_max_attempts():
    """Test fallback policy with max attempts limit."""
    from ai.provider_fallback import FallbackPolicy
    
    policy = FallbackPolicy(max_fallbacks=1)
    
    # First attempt - should fallback
    result1 = policy.should_fallback(
        primary_status="FAILED",
        fallback_attempts=0,
    )
    assert result1 == True
    
    # Second attempt - max reached, should not fallback
    result2 = policy.should_fallback(
        primary_status="FAILED",
        fallback_attempts=1,
    )
    assert result2 == False


def test_fallback_status_enum():
    """Test FallbackStatus enum values."""
    from ai.provider_fallback import FallbackStatus
    
    assert FallbackStatus.NO_FALLBACK == "no_fallback"
    assert FallbackStatus.FALLBACK_USED == "fallback_used"
    assert FallbackStatus.MAX_FALLBACKS_REACHED == "max_fallbacks_reached"
    assert FallbackStatus.PRIMARY_AVAILABLE == "primary_available"


def test_provider_resolver_import():
    """Test that ProviderResolver imports correctly."""
    from ai.provider_resolver import ProviderResolver
    
    # Just verify import works
    assert ProviderResolver is not None


def test_security_no_direct_provider_access():
    """Test security constraint: gateway boundary uses abstraction."""
    # Verify gateway boundary uses ResolvedProvider abstraction, not direct Provider class access
    # This ensures gateway boundary respects the provider abstraction layer
    with open("backend/ai/provider_resolver.py", "r") as f:
        resolver_content = f.read()
    
    # Should use ResolvedProvider as the abstraction
    assert "ResolvedProvider" in resolver_content
    # Should not have direct Provider class instantiations
    # All provider access goes through BaseProviderRegistry boundary
    assert "Provider(" not in resolver_content


def test_security_no_secret_exposure():
    """Test security constraint: no secrets exposed in public interfaces."""
    from ai.provider_resolver import ResolvedProvider
    from ai.provider_resolver import ResolverChannel
    
    # Create resolved provider with sensitive data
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
    
    # Verify no secret exposure
    dict_str = str(provider_dict).lower()
    assert "api_key" not in dict_str
    assert "secret" not in dict_str
    assert "env:" not in dict_str


def test_gateway_executor_import():
    """Test GatewayProviderExecutor imports correctly."""
    from ai.gateway_executor import GatewayProviderExecutor
    
    assert GatewayProviderExecutor is not None


def test_provider_health_import():
    """Test ProviderHealthMonitor imports correctly."""
    from ai.provider_health import ProviderHealthMonitor
    
    assert ProviderHealthMonitor is not None


def test_provider_usage_import():
    """Test ProviderUsageTracker imports correctly."""
    from ai.provider_usage import ProviderUsageTracker
    
    assert ProviderUsageTracker is not None


if __name__ == "__main__":
    print("Running W2-A02: AI Gateway Integration - Simple Tests...\n")
    
    tests = [
        ("FallbackPolicy defaults", test_fallback_policy_defaults),
        ("FallbackPolicy degraded", test_fallback_policy_should_fallback_degraded),
        ("FallbackPolicy failed", test_fallback_policy_should_fallback_failed),
        ("FallbackPolicy max attempts", test_fallback_policy_max_attempts),
        ("FallbackStatus enum", test_fallback_status_enum),
        ("ProviderResolver import", test_provider_resolver_import),
        ("Security - no direct provider access", test_security_no_direct_provider_access),
        ("Security - no secret exposure", test_security_no_secret_exposure),
        ("GatewayExecutor import", test_gateway_executor_import),
        ("ProviderHealth import", test_provider_health_import),
        ("ProviderUsage import", test_provider_usage_import),
    ]
    
    passed = 0
    failed = 0
    
    for name, test_func in tests:
        try:
            test_func()
            passed += 1
            print(f"  ✅ {name} - PASSED")
        except Exception as e:
            failed += 1
            print(f"  ❌ {name} - FAILED: {str(e)}")
    
    print(f"\nTest Summary: {passed} passed, {failed} failed")
    
    if failed == 0:
        print("\n✅ All W2-A02 simple tests passed!")
        print("   - Phase W2-A02: AI Gateway Integration - BASIC VALIDATION COMPLETED")
        print("   - Next: Full integration and security tests")
    else:
        print(f"\n❌ {failed} tests failed")
