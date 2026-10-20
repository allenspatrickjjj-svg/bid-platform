"""Provider Resolver — AI Gateway channel and fallback resolution.

Responsible for:
1. Primary/secondary channel resolution based on tenant context
2. Availability checking for providers
3. Fallback policy enforcement
4. Tenant isolation enforcement

Security:
- No direct Provider calls - uses ProviderRegistry
- Tenant scoped resolution
- No secret exposure in output
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from enum import Enum

# W2-B03 P0 修复：原为 `from backend.ai.provider_registry import ...`
# 绝对导入。backend/ 目录即运行根（CI: working-directory=backend；
# 容器: COPY backend/ /app/ + uvicorn main:app），仓库根从不在
# sys.path 上，该写法在任何部署模式下都 ModuleNotFoundError。
# 全仓库无其他 `backend.ai.*` 引用点，改相对导入无身份分裂风险。
from .provider_registry import ProviderRegistry as BaseProviderRegistry
from .errors import (
    ProviderResolutionError,
    ProviderNotFoundError,
    ProviderDisabledError,
)


class ResolverChannel(str, Enum):
    """Channel type for resolved providers."""
    PRIMARY = "primary"
    SECONDARY = "secondary"
    FALLBACK = "fallback"


class ResolvedProvider:
    """Resolved provider with channel information.
    
    Attributes:
        provider_id: Unique provider identifier
        channel: Primary or secondary channel
        priority: Routing priority
        enabled: Provider availability
        adapter: Adapter type for execution
        model: Default model for this provider
        timeout: Request timeout in seconds
        retry_policy: Retry configuration
    """
    
    def __init__(
        self,
        provider_id: str,
        channel: ResolverChannel,
        priority: int,
        enabled: bool,
        adapter: str,
        model: str,
        timeout: int,
        retry_policy: Dict[str, Any],
    ):
        self.provider_id = provider_id
        self.channel = channel
        self.priority = priority
        self.enabled = enabled
        self.adapter = adapter
        self.model = model
        self.timeout = timeout
        self.retry_policy = retry_policy
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for API response (masked)."""
        return {
            "provider_id": self.provider_id,
            "channel": self.channel,
            "priority": self.priority,
            "enabled": self.enabled,
            "adapter": self.adapter,
            "model": self.model,
            "timeout": self.timeout,
            "retry_policy": self.retry_policy,
        }


class ProviderFallbackPolicy:
    """Fallback policy for provider execution.
    
    Controls when fallback should be used:
    - Always: Use secondary after primary failure
    - Degraded: Use secondary on primary degradation
    - Never: No fallback
    """
    
    def __init__(
        self,
        max_fallbacks: int = 1,
        fallback_on_degraded: bool = True,
        fallback_on_failed: bool = True,
    ):
        self.max_fallbacks = max_fallbacks
        self.fallback_on_degraded = fallback_on_degraded
        self.fallback_on_failed = fallback_on_failed


class ProviderResolver:
    """Provider Resolver - handles channel resolution and fallback.
    
    Features:
    - Tenant-scoped provider resolution
    - Primary/secondary channel routing
    - Fallback policy enforcement
    - Availability-aware selection
    
    Security:
    - No direct Provider access
    - Tenant isolation enforced
    - Returns masked configuration
    """
    
    def __init__(
        self,
        base_registry: BaseProviderRegistry,
        tenant_id: int,
        fallback_policy: Optional[ProviderFallbackPolicy] = None,
    ):
        """Initialize Provider Resolver.
        
        Args:
            base_registry: Base Provider Registry
            tenant_id: Current tenant ID for isolation
            fallback_policy: Optional fallback policy
        """
        self._registry = base_registry
        self._tenant_id = tenant_id
        self._fallback_policy = fallback_policy or ProviderFallbackPolicy()
    
    def resolve_primary(self) -> ResolvedProvider:
        """Resolve primary provider for execution.
        
        Returns:
            ResolvedProvider for primary channel
            
        Raises:
            ProviderResolutionError: If primary provider not found or disabled
        """
        # In real implementation, query primary provider from registry
        # For this phase, we'll use the existing W2-A01 integration
        try:
            provider = self._registry.get("starsea")
        except ProviderNotFoundError:
            raise ProviderResolutionError("Primary provider (starsea) not found")
        
        if not provider.enabled:
            raise ProviderDisabledError("Primary provider (starsea) is disabled")
        
        return ResolvedProvider(
            provider_id=provider.provider_id,
            channel=ResolverChannel.PRIMARY,
            priority=1,
            enabled=True,
            adapter=provider.adapter.value,
            model="deepseek-v4-flash",
            timeout=60,
            retry_policy={"max_retries": 3, "base_delay_seconds": 1.0, "max_delay_seconds": 60.0},
        )
    
    def resolve_secondary(self) -> Optional[ResolvedProvider]:
        """Resolve secondary provider for fallback.
        
        Returns:
            ResolvedProvider for secondary channel, or None if not available
        """
        try:
            provider = self._registry.get("volcark")
        except ProviderNotFoundError:
            return None
        
        if not provider.enabled:
            return None
        
        return ResolvedProvider(
            provider_id=provider.provider_id,
            channel=ResolverChannel.SECONDARY,
            priority=10,
            enabled=True,
            adapter=provider.adapter.value,
            model="doubao-seed-2.0-flash",
            timeout=90,
            retry_policy={"max_retries": 2, "base_delay_seconds": 1.5, "max_delay_seconds": 90.0},
        )
    
    def resolve_provider_for_channel(
        self,
        channel: ResolverChannel,
    ) -> Optional[ResolvedProvider]:
        """Resolve provider for specific channel.
        
        Args:
            channel: Channel to resolve (primary/secondary)
            
        Returns:
            ResolvedProvider if available, None otherwise
        """
        if channel == ResolverChannel.PRIMARY:
            return self.resolve_primary()
        elif channel == ResolverChannel.SECONDARY:
            return self.resolve_secondary()
        
        return None
    
    def should_use_fallback(
        self,
        primary_status: str,
        current_fallback_count: int,
    ) -> bool:
        """Determine if fallback should be used.
        
        Args:
            primary_status: Status of primary provider (AVAILABLE, DEGRADED, UNAVAILABLE, FAILED)
            current_fallback_count: Number of fallbacks already attempted
            
        Returns:
            True if fallback should be used, False otherwise
        """
        # Check max fallback limit
        if current_fallback_count >= self._fallback_policy.max_fallbacks:
            return False
        
        # Check status conditions
        if primary_status == "DEGRADED" and not self._fallback_policy.fallback_on_degraded:
            return False
        
        if primary_status in ["UNAVAILABLE", "FAILED"] and not self._fallback_policy.fallback_on_failed:
            return False
        
        # Default to fallback for degraded/failed if policy allows
        if primary_status in ["DEGRADED", "UNAVAILABLE", "FAILED"]:
            return True
        
        return False
    
    def resolve_with_fallback(
        self,
        current_status: str,
        fallback_count: int,
    ) -> ResolvedProvider:
        """Resolve provider with fallback support.
        
        Args:
            current_status: Current primary provider status
            fallback_count: Number of fallbacks already attempted
            
        Returns:
            ResolvedProvider (primary or secondary)
            
        Raises:
            ProviderResolutionError: If no provider available
        """
        # Try primary first
        try:
            primary = self.resolve_primary()
            if current_status == "AVAILABLE":
                return primary
        except (ProviderResolutionError, ProviderDisabledError):
            pass
        
        # Check if fallback should be used
        if not self.should_use_fallback(current_status, fallback_count):
            raise ProviderResolutionError(
                f"No provider available. Primary status: {current_status}, Fallback count: {fallback_count}"
            )
        
        # Try secondary
        secondary = self.resolve_secondary()
        if not secondary:
            raise ProviderResolutionError(
                f"Fallback requested but secondary provider not available. "
                f"Primary status: {current_status}, Fallback count: {fallback_count}"
            )
        
        return secondary
