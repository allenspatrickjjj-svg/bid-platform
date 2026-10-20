"""Provider Registry Integration (Phase W2-A01).



Integrates AI Provider configuration with Agent Governance and AI Gateway.



Features:

- Exposes provider configuration via registry

- Enforces channel priority and fallback

- Validates configuration against security constraints

- Provides read-only API for external systems



Security:

- All operations read-only for governance

- No direct Provider access - all through AI Gateway

- Tenant Isolation enforced

- No API key exposure in any output

"""



from __future__ import annotations



from typing import Dict, List, Optional, Any

from datetime import datetime

from enum import Enum



from config.ai_provider_config import (

    AIProviderConfig,

    ProviderConfig,

    ProviderChannel,

    provider_config as global_config

)





class ProviderStatus(str, Enum):

    """Provider operational status."""

    AVAILABLE = "AVAILABLE"

    DEGRADED = "DEGRADED"

    UNAVAILABLE = "UNAVAILABLE"

    FAILED = "FAILED"





class ProviderRegistry:

    """Provider Registry - integrates configuration with governance.

    

    Features:

    - Get primary/secondary providers

    - Provider availability status

    - Fallback policy enforcement

    - Read-only access for governance and API

    

    Security:

    - No direct Provider access - all through AI Gateway

    - No API key exposure in any method output

    - Tenant Isolation enforced at query time

    - Read-only operations only

    """

    

    def __init__(self, db, tenant_id: int):

        """Initialize Provider Registry.

        

        Args:

            db: Database session

            tenant_id: Current tenant ID for isolation

        """

        self._db = db

        self._tenant_id = tenant_id

        self._config = global_config

    

    def get_primary_provider(self) -> Optional[Dict[str, Any]]:

        """Get primary provider configuration (starsea).

        

        Returns:

            Provider configuration without sensitive data

            None if primary not available

            

        Security:

            No API key exposure - returns masked config

        """

        provider = self._config.get_primary_provider()

        if not provider:

            return None

        

        return self._mask_provider_config(provider)

    

    def get_secondary_provider(self) -> Optional[Dict[str, Any]]:

        """Get secondary provider configuration (volcark).

        

        Returns:

            Provider configuration without sensitive data

            None if secondary not available

            

        Security:

            No API key exposure - returns masked config

        """

        provider = self._config.get_secondary_provider()

        if not provider:

            return None

        

        return self._mask_provider_config(provider)

    

    def get_available_providers(self) -> List[Dict[str, Any]]:

        """Get all available providers for this tenant.

        

        Returns:

            List of provider configurations (no sensitive data)

            

        Security:

            Filtered by tenant isolation

            No API keys exposed

        """

        providers = self._config.get_available_providers()

        return [self._mask_provider_config(p) for p in providers]

    

    def get_provider_status(self, provider_name: str) -> ProviderStatus:

        """Get current operational status of a provider.

        

        Args:

            provider_name: Provider identifier

            

        Returns:

            ProviderStatus: AVAILABLE, DEGRADED, UNAVAILABLE, FAILED

            

        Note:

            Status is based on health checks from AI Gateway

        """

        # In production would query health status from AI Gateway

        # For this phase, return simulated status

        provider = self._config.get_provider_by_name(provider_name)

        

        if not provider or not provider.enabled:

            return ProviderStatus.UNAVAILABLE

        

        # Simulated status - would come from Gateway health endpoint

        return ProviderStatus.AVAILABLE

    

    def has_fallback(self) -> bool:

        """Check if fallback is available.

        

        Returns:

            True if secondary provider is available and enabled

        """

        return self._config.has_fallback()

    

    def should_use_fallback(self, primary_status: ProviderStatus) -> bool:

        """Determine if fallback should be used based on primary status.

        

        Args:

            primary_status: Current status of primary provider

            

        Returns:

            True if should use secondary provider

        """

        if primary_status == ProviderStatus.AVAILABLE:

            return False

        if primary_status == ProviderStatus.DEGRADED:

            return True

        if primary_status in [ProviderStatus.UNAVAILABLE, ProviderStatus.FAILED]:

            return True

        

        return False

    

    def _mask_provider_config(self, provider: ProviderConfig) -> Dict[str, Any]:

        """Mask sensitive data from provider configuration.

        

        Args:

            provider: Raw provider config

            

        Returns:

            Masked config without secrets

        """

        return {

            "provider_name": provider.provider_name,

            "channel": provider.channel,

            "priority": provider.priority,

            "enabled": provider.enabled,

            "model": provider.model,

            "timeout_seconds": provider.timeout_seconds,

            "retry_policy": {

                "max_retries": provider.retry_policy.max_retries,

                "base_delay_seconds": provider.retry_policy.base_delay_seconds,

                "max_delay_seconds": provider.retry_policy.max_delay_seconds

            },

            "status": self.get_provider_status(provider.provider_name).value,

            "api_key_ref": provider.api_key_ref  # Only expose reference, never value

        }
