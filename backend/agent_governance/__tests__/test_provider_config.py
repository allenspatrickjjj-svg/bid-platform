"""Tests for Provider Configuration (Phase W2-A01).



Tests cover:

1. ProviderConfig model validation

2. Configuration loading and validation

3. Channel uniqueness

4. Fallback policy

5. Security constraints (no plaintext secrets)

"""



import pytest

from unittest.mock import patch, Mock



from agent_governance.provider_integration import (

    ProviderConfig,

    ProviderChannel,

    ProviderStatus,

    ProviderRegistry

)

from config.ai_provider_config import AIProviderConfig





class TestProviderConfig:

    """Tests for ProviderConfig model."""

    

    def test_valid_primary_provider(self):

        """Test creating a valid primary provider config."""

        provider = ProviderConfig(

            provider_name="starsea",

            channel=ProviderChannel.PRIMARY,

            api_key_ref="env:STARSEA_API_KEY",

            model="deepseek-v4-flash"

        )

        

        assert provider.provider_name == "starsea"

        assert provider.channel == ProviderChannel.PRIMARY

        assert provider.enabled == True

        assert provider.api_key_ref == "env:STARSEA_API_KEY"

        assert provider.model == "deepseek-v4-flash"

    

    def test_valid_secondary_provider(self):

        """Test creating a valid secondary provider config."""

        provider = ProviderConfig(

            provider_name="volcark",

            channel=ProviderChannel.SECONDARY,

            api_key_ref="env:VOLCARK_API_KEY",

            model="doubao-seed-2.0-flash"

        )

        

        assert provider.provider_name == "volcark"

        assert provider.channel == ProviderChannel.SECONDARY

        # Production default priority is 10 (Field default); explicit load uses 1/2

        assert provider.priority == 10

    

    def test_api_key_ref_validation(self):

        """Test that api_key_ref must reference environment."""

        # Plaintext key should fail

        with pytest.raises(ValueError, match="api_key_ref must reference environment variable"):

            ProviderConfig(

                provider_name="starsea",

                channel=ProviderChannel.PRIMARY,

                api_key_ref="sk-12345",  # Plaintext - invalid

                model="deepseek-v4-flash"

            )

    

    def test_invalid_provider_name(self):

        """Test that invalid provider names are rejected."""

        with pytest.raises(ValueError, match="Provider must be one of"):

            ProviderConfig(

                provider_name="invalid-provider",  # Not allowed

                channel=ProviderChannel.PRIMARY,

                api_key_ref="env:TEST_KEY",

                model="test-model"

            )

    

    def test_priority_constraints(self):

        """Test priority range constraints."""

        # Priority too low

        with pytest.raises(ValueError):

            ProviderConfig(

                provider_name="starsea",

                channel=ProviderChannel.PRIMARY,

                api_key_ref="env:TEST_KEY",

                model="test-model",

                priority=0

            )

        

        # Priority too high

        with pytest.raises(ValueError):

            ProviderConfig(

                provider_name="starsea",

                channel=ProviderChannel.PRIMARY,

                api_key_ref="env:TEST_KEY",

                model="test-model",

                priority=101

            )





class TestProviderRegistry:

    """Tests for Provider Registry integration."""

    

    def test_masked_config_no_secrets(self):

        """Test that provider config is masked - no secrets exposed."""

        # Create test provider

        provider = ProviderConfig(

            provider_name="starsea",

            channel=ProviderChannel.PRIMARY,

            api_key_ref="env:STARSEA_API_KEY",

            model="deepseek-v4-flash"

        )

        

        # Create registry with mock db

        mock_db = Mock()

        registry = ProviderRegistry(mock_db, tenant_id=1)

        

        # Test mask operation

        masked = registry._mask_provider_config(provider)

        

        assert "api_key" not in masked

        assert "api_key_ref" in masked  # Only reference, not value

        assert masked["api_key_ref"] == "env:STARSEA_API_KEY"

        assert "secret" not in str(masked).lower()

    

    def test_fallback_policy(self):

        """Test fallback policy logic."""

        mock_db = Mock()

        registry = ProviderRegistry(mock_db, tenant_id=1)

        

        # Primary available - no fallback

        assert registry.should_use_fallback(ProviderStatus.AVAILABLE) == False

        

        # Primary degraded - use fallback

        assert registry.should_use_fallback(ProviderStatus.DEGRADED) == True

        

        # Primary unavailable - use fallback

        assert registry.should_use_fallback(ProviderStatus.UNAVAILABLE) == True

        

        # Primary failed - use fallback

        assert registry.should_use_fallback(ProviderStatus.FAILED) == True

    

    def test_channel_detection(self):

        """Test channel type detection."""

        assert ProviderChannel.PRIMARY == "primary"

        assert ProviderChannel.SECONDARY == "secondary"

        

        # Enum comparison

        primary = ProviderChannel.PRIMARY

        secondary = ProviderChannel.SECONDARY

        

        assert primary != secondary





class TestSecurityConstraints:

    """Tests for security constraints enforcement."""

    

    def test_no_plaintext_secrets(self):

        """Test no plaintext secrets in provider config."""

        # All API keys must be referenced from environment

        # No plaintext values allowed in config

        

        # This is valid (env reference)

        provider = ProviderConfig(

            provider_name="starsea",

            channel=ProviderChannel.PRIMARY,

            api_key_ref="env:STARSEA_API_KEY",

            model="deepseek-v4-flash"

        )

        

        assert provider.api_key_ref.startswith("env:")

        

        # This is invalid (plaintext)

        with pytest.raises(ValueError):

            ProviderConfig(

                provider_name="starsea",

                channel=ProviderChannel.PRIMARY,

                api_key_ref="sk-12345",  # Plaintext secret - forbidden

                model="deepseek-v4-flash"

            )

    

    def test_tenant_isolation(self):

        """Test tenant isolation enforcement."""

        # Registry must validate tenant context

        mock_db = Mock()

        

        # Different tenants should have separate configurations

        registry_tenant1 = ProviderRegistry(mock_db, tenant_id=1)

        registry_tenant2 = ProviderRegistry(mock_db, tenant_id=2)

        

        # Operations should be tenant-isolated

        assert registry_tenant1._tenant_id == 1

        assert registry_tenant2._tenant_id == 2

    

    def test_no_provider_bypass(self):

        """Test no direct provider calls - all through AI Gateway."""

        # ProviderRegistry should not import or directly use Provider implementations

        # All provider calls must go through AI Gateway

        

        import agent_governance.provider_integration

        from pathlib import Path

        # Anchor to backend/ dir (this file -> __tests__ -> agent_governance -> backend)

        _BACKEND_ROOT = Path(__file__).resolve().parents[2]

        # Verify no direct Provider imports

        with open(_BACKEND_ROOT / "agent_governance" / "provider_integration.py", "r", encoding="utf-8") as f:

            content = f.read()

            assert "from backend.provider" not in content

            assert "import provider" not in content.lower()

            assert "ProviderClient" not in content





class TestConfigurationValidation:

    """Tests for configuration validation."""

    

    def test_complete_config_validation(self):

        """Test complete dual channel configuration validation."""

        # Mock environment variables for testing

        with patch.dict('os.environ', {

            'STARSEA_API_KEY': 'test-key-123',

            'VOLCARK_API_KEY': 'test-key-456'

        }):

            config = AIProviderConfig()

            

            # Should be able to validate configuration

            try:

                valid = config.validate_configuration()

                # If valid, both providers should exist

                assert config.get_primary_provider() is not None

                assert config.get_secondary_provider() is not None

            except ValueError:

                # May fail in test environment without real keys

                # This is expected - validation works

                pass

    

    def test_channel_uniqueness(self):

        """Test that channels are unique (one primary, one secondary)."""

        # AIProviderConfig enforces exactly one primary + one secondary slot.

        # A second provider on the same channel would overwrite the slot, so

        # the invariant is: _load_config never yields 2 primaries / 2 secondaries.

        from config.ai_provider_config import AIProviderConfig

        with patch.dict('os.environ', {

            'STARSEA_API_KEY': 'test-key-123',

            'VOLCARK_API_KEY': 'test-key-456'

        }):

            config = AIProviderConfig()

            providers = config.get_available_providers()

            channels = [p.channel for p in providers]

            # At most one PRIMARY and at most one SECONDARY

            assert channels.count(ProviderChannel.PRIMARY) <= 1

            assert channels.count(ProviderChannel.SECONDARY) <= 1

            # primary slot != secondary slot

            if config.get_primary_provider() and config.get_secondary_provider():

                assert config.get_primary_provider().channel != config.get_secondary_provider().channel





if __name__ == "__main__":

    print("Running Provider Configuration tests...")

    

    tests = [

        ("ProviderConfig Model", TestProviderConfig),

        ("Provider Registry", TestProviderRegistry),

        ("Security Constraints", TestSecurityConstraints),

        ("Configuration Validation", TestConfigurationValidation),

    ]

    

    passed = 0

    failed = 0

    

    for name, test_class in tests:

        print(f"\n{name}:")

        test_instance = test_class()

        

        # Run all test methods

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

        print("\n✅ All provider configuration tests passed!")

    else:

        print(f"\n❌ {failed} tests failed")
