"""AI Provider Dual Channel Configuration (Phase W2-A01).

Defines configuration for primary/secondary AI providers:
- starsea: Primary provider
- volcark: Secondary provider

Security Constraints:
- API keys referenced from environment only (no hardcoding)
- No direct API key exposure in code
- Tenant Isolation enforced at runtime
- All provider calls routed through AI Gateway
- No direct provider bypass

Schema:
- provider_name: Unique provider identifier
- channel: primary/secondary
- priority: Routing priority
- enabled: Toggle provider availability
- api_key_ref: Reference to environment variable
- model: Default model for this provider
- timeout: Request timeout in seconds
- retry_policy: Retry configuration
"""

from __future__ import annotations

from typing import Dict, Optional, List
from enum import Enum
from pydantic import BaseModel, Field, field_validator
import os


class ProviderChannel(str, Enum):
    """Provider channel type - primary or secondary."""
    PRIMARY = "primary"
    SECONDARY = "secondary"


class RetryPolicy(BaseModel):
    """Retry policy configuration for provider."""
    max_retries: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0


class ProviderConfig(BaseModel):
    """AI Provider configuration.
    
    All fields validated at load time.
    API key must reference environment variable only.
    """
    provider_name: str = Field(..., description="Unique provider identifier")
    channel: ProviderChannel = Field(..., description="Channel: primary or secondary")
    priority: int = Field(default=10, ge=1, le=100, description="Routing priority (lower = higher)")
    enabled: bool = Field(default=True, description="Provider availability")
    api_key_ref: str = Field(..., description="Environment variable name for API key")
    model: str = Field(..., description="Default model for this provider")
    timeout_seconds: int = Field(default=60, ge=10, le=300, description="Request timeout in seconds")
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    
    @field_validator('api_key_ref')
    @classmethod
    def validate_api_key_ref(cls, v):
        """Validate API key references environment, not hardcoded value."""
        if not v.startswith('env:'):
            raise ValueError("api_key_ref must reference environment variable (format: env:VAR_NAME)")
        return v

    @field_validator('provider_name')
    @classmethod
    def validate_provider_name(cls, v):
        """Validate provider name is allowed."""
        allowed_providers = {'starsea', 'volcark'}
        if v not in allowed_providers:
            raise ValueError(f"Provider must be one of: {allowed_providers}")
        return v


class AIProviderConfig:
    """AI Provider Configuration Manager - handles dual channel setup.
    
    Features:
    - Loads provider configuration from environment
    - Validates all configuration
    - Provides access to primary/secondary providers
    - Fallback policy enforcement
    
    Security:
    - Read-only access to configuration
    - No direct API key exposure
    - Tenant Isolation enforced at runtime
    - All provider calls via AI Gateway
    """
    
    def __init__(self):
        self._providers: Dict[str, ProviderConfig] = {}
        self._primary: Optional[ProviderConfig] = None
        self._secondary: Optional[ProviderConfig] = None
        self._load_config()
    
    def _load_config(self) -> None:
        """Load and validate provider configuration.
        
        Reads from environment variables:
        - STARSEA_API_KEY: API key for primary provider
        - VOLCARK_API_KEY: API key for secondary provider
        
        Configuration rules:
        - Exactly one primary provider
        - Exactly one secondary provider
        - Both providers must be enabled
        """
        # Load primary provider (starsea)
        starsea_key = os.getenv("STARSEA_API_KEY")
        if starsea_key:
            # Primary provider configuration
            primary = ProviderConfig(
                provider_name="starsea",
                channel=ProviderChannel.PRIMARY,
                priority=1,
                enabled=True,
                api_key_ref="env:STARSEA_API_KEY",
                model="deepseek-v4-flash",
                timeout_seconds=60,
                retry_policy=RetryPolicy(max_retries=3)
            )
            self._providers["starsea"] = primary
            self._primary = primary
        
        # Load secondary provider (volcark)
        volcark_key = os.getenv("VOLCARK_API_KEY")
        if volcark_key:
            secondary = ProviderConfig(
                provider_name="volcark",
                channel=ProviderChannel.SECONDARY,
                priority=2,
                enabled=True,
                api_key_ref="env:VOLCARK_API_KEY",
                model="doubao-seed-2.0-flash",
                timeout_seconds=90,
                retry_policy=RetryPolicy(max_retries=2)
            )
            self._providers["volcark"] = secondary
            self._secondary = secondary
    
    def get_primary_provider(self) -> Optional[ProviderConfig]:
        """Get primary provider (starsea).
        
        Returns:
            ProviderConfig if available, None if not configured/disabled
            
        Raises:
            ValueError: If primary provider is required but not available
        """
        return self._primary
    
    def get_secondary_provider(self) -> Optional[ProviderConfig]:
        """Get secondary provider (volcark).
        
        Returns:
            ProviderConfig if available, None if not configured/disabled
        """
        return self._secondary
    
    def get_available_providers(self) -> List[ProviderConfig]:
        """Get all enabled providers.
        
        Returns:
            List of enabled provider configurations
        """
        return [p for p in self._providers.values() if p.enabled]
    
    def get_provider_by_name(self, provider_name: str) -> Optional[ProviderConfig]:
        """Get provider by name.
        
        Args:
            provider_name: Provider identifier
            
        Returns:
            ProviderConfig if exists, None otherwise
        """
        return self._providers.get(provider_name)
    
    def validate_configuration(self) -> bool:
        """Validate configuration is complete and valid.
        
        Returns:
            True if configuration is valid
            
        Raises:
            ValueError: If configuration is invalid
        """
        # Must have primary provider
        if not self._primary or not self._primary.enabled:
            raise ValueError("Primary provider (starsea) not configured or disabled")
        
        # Must have secondary provider for fallback
        if not self._secondary or not self._secondary.enabled:
            raise ValueError("Secondary provider (volcark) not configured or disabled")
        
        # Validate channel uniqueness
        channels = [p.channel for p in self._providers.values()]
        if len(set(channels)) != 2:
            raise ValueError("Must have exactly one primary and one secondary provider")
        
        # Validate all config fields
        for provider in self._providers.values():
            # Check API key is referenced from env
            if not provider.api_key_ref.startswith('env:'):
                raise ValueError(f"Invalid api_key_ref for {provider.provider_name}: must reference environment")
        
        return True
    
    def has_fallback(self) -> bool:
        """Check if fallback is available.
        
        Returns:
            True if secondary provider is available and enabled
        """
        return self._secondary is not None and self._secondary.enabled
    
    def get_provider_for_channel(self, channel: ProviderChannel) -> Optional[ProviderConfig]:
        """Get provider for specific channel.
        
        Args:
            channel: Primary or Secondary
            
        Returns:
            ProviderConfig for requested channel
        """
        for provider in self._providers.values():
            if provider.channel == channel and provider.enabled:
                return provider
        return None


# Create global instance
provider_config = AIProviderConfig()
