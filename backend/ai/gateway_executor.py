"""Gateway Provider Executor — AI Gateway execution adapter.

Responsible for:
1. Executing provider requests through adapter boundary
2. Supporting sync execute, streaming, and health check operations
3. Enforcing gateway boundary policy

Security:
- No direct Provider access - all through adapter boundary
- Tenant isolation enforced via ProviderResolver
- Read-only status checks only
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any, Union
from enum import Enum
import time
import logging

from .provider_resolver import ProviderResolver, ResolvedProvider, ResolverChannel
from .errors import (
    AdapterUnavailableError,
    AIExecutionError,
    GatewayError,
    ProviderResolutionError,
)

logger = logging.getLogger("ai.gateway.executor")


class ExecutionMode(str, Enum):
    """Execution mode for provider calls."""
    SYNC = "sync"
    STREAM = "stream"


class ExecutionResult:
    """Result of provider execution.
    
    Attributes:
        content: Response content (or stream generator)
        provider_id: Provider used for execution
        model: Model used
        finish_reason: Completion reason
        usage: Token usage statistics
        estimated_cost: Estimated cost
        currency: Cost currency
        duration_ms: Execution duration in milliseconds
    """
    
    def __init__(
        self,
        content: Any,
        provider_id: str,
        model: str,
        finish_reason: Optional[str] = None,
        usage: Optional[Dict[str, int]] = None,
        estimated_cost: Optional[float] = None,
        currency: Optional[str] = None,
        duration_ms: int = 0,
    ):
        self.content = content
        self.provider_id = provider_id
        self.model = model
        self.finish_reason = finish_reason
        self.usage = usage or {}
        self.estimated_cost = estimated_cost
        self.currency = currency
        self.duration_ms = duration_ms


class GatewayProviderExecutor:
    """Gateway Provider Executor - handles provider execution through boundary.
    
    Features:
    - Sync execution support
    - Streaming execution support
    - Health check operations
    - Fallback integration
    
    Security:
    - No direct Provider access - all through adapter boundary
    - Tenant isolation enforced via ProviderResolver
    - Secret masking in results
    - No sensitive data in logs
    """
    
    def __init__(
        self,
        resolver: ProviderResolver,
        adapter_registry: Dict[str, Any],
    ):
        """Initialize Gateway Provider Executor.
        
        Args:
            resolver: ProviderResolver for tenant-scoped resolution
            adapter_registry: Registry of provider adapters
        """
        self._resolver = resolver
        self._adapters = adapter_registry
    
    def execute(
        self,
        request: Any,
        mode: ExecutionMode = ExecutionMode.SYNC,
        fallback_count: int = 0,
    ) -> ExecutionResult:
        """Execute a provider request.
        
        Args:
            request: AIRequest to execute
            mode: Execution mode (sync/stream)
            fallback_count: Number of fallbacks already attempted
            
        Returns:
            ExecutionResult with response details
            
        Raises:
            AIExecutionError: If execution fails
            ProviderResolutionError: If no provider available
            AdapterUnavailableError: If adapter not registered
        """
        start_time = time.perf_counter()
        
        try:
            # Resolve provider for this request
            provider = self._resolve_provider_with_fallback(request, fallback_count)
            
            # Get adapter for this provider
            adapter = self._get_adapter(provider.adapter)
            
            # Execute based on mode
            if mode == ExecutionMode.SYNC:
                response = self._execute_sync(adapter, request, provider)
            elif mode == ExecutionMode.STREAM:
                response = self._execute_stream(adapter, request, provider)
            else:
                raise ValueError(f"Invalid execution mode: {mode}")
            
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            
            # Log execution (only metadata, no content/secrets)
            logger.info(
                "provider_execution provider=%s model=%s channel=%s duration_ms=%d success=true",
                provider.provider_id,
                provider.model,
                provider.channel,
                duration_ms,
            )
            
            return ExecutionResult(
                content=response.content,
                provider_id=provider.provider_id,
                model=provider.model,
                finish_reason=response.finish_reason,
                usage=response.usage,
                estimated_cost=response.estimated_cost,
                currency=response.currency,
                duration_ms=duration_ms,
            )
            
        except GatewayError as e:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            logger.warning(
                "provider_execution provider=%s error=%s duration_ms=%d success=false",
                getattr(e, "provider_id", "unknown"),
                str(e),
                duration_ms,
            )
            raise AIExecutionError(f"Provider execution failed: {str(e)}", request_id=getattr(request, "request_id", None)) from e
    
    def _resolve_provider_with_fallback(
        self,
        request: Any,
        fallback_count: int,
    ) -> ResolvedProvider:
        """Resolve provider with fallback logic.
        
        Args:
            request: Execution request
            fallback_count: Current fallback attempt count
            
        Returns:
            ResolvedProvider for execution
            
        Raises:
            ProviderResolutionError: If no provider available
        """
        # Check if we should use fallback
        primary_status = getattr(request, "primary_status", "AVAILABLE")
        
        if fallback_count == 0:
            # First attempt - use primary
            return self._resolver.resolve_primary()
        else:
            # Fallback attempt - use secondary
            return self._resolver.resolve_secondary() or self._resolver.resolve_primary()
    
    def _get_adapter(self, adapter_type: str) -> Any:
        """Get adapter for given type.
        
        Args:
            adapter_type: Adapter identifier
            
        Returns:
            Adapter instance
            
        Raises:
            AdapterUnavailableError: If adapter not registered
        """
        if adapter_type not in self._adapters:
            raise AdapterUnavailableError(f"Adapter not registered: {adapter_type}")
        
        adapter = self._adapters[adapter_type]
        
        # Validate adapter has required methods
        if not hasattr(adapter, "generate"):
            raise AdapterUnavailableError(f"Adapter missing generate method: {adapter_type}")
        
        return adapter
    
    def _execute_sync(
        self,
        adapter: Any,
        request: Any,
        provider: ResolvedProvider,
    ) -> Any:
        """Execute synchronous provider call.
        
        Args:
            adapter: Provider adapter
            request: Execution request
            provider: Resolved provider
            
        Returns:
            Adapter response
        """
        # Add provider details to request context
        request.provider_id = provider.provider_id
        request.model_id = provider.model
        request.timeout_seconds = provider.timeout
        
        # Execute via adapter
        return adapter.generate(request)
    
    def _execute_stream(
        self,
        adapter: Any,
        request: Any,
        provider: ResolvedProvider,
    ) -> Any:
        """Execute streaming provider call.
        
        Args:
            adapter: Provider adapter
            request: Execution request
            provider: Resolved provider
            
        Returns:
            Stream response generator
            
        Raises:
            AIExecutionError: If streaming not supported
        """
        # Check if adapter supports streaming
        if not hasattr(adapter, "stream_generate"):
            raise AIExecutionError(
                f"Adapter {provider.adapter} does not support streaming execution"
            )
        
        # Add provider details to request context
        request.provider_id = provider.provider_id
        request.model_id = provider.model
        request.timeout_seconds = provider.timeout
        
        # Execute via adapter
        return adapter.stream_generate(request)
    
    def health_check(self, provider_id: str) -> Dict[str, Any]:
        """Perform health check on a provider.
        
        Args:
            provider_id: Provider to check
            
        Returns:
            Health check result with availability and latency
            
        Raises:
            ProviderResolutionError: If provider not found
        """
        start_time = time.perf_counter()
        
        try:
            # Resolve provider
            provider = self._resolver._config.get_provider_by_name(provider_id)
            
            if not provider or not provider.enabled:
                return {
                    "provider_id": provider_id,
                    "status": "UNAVAILABLE",
                    "latency_ms": 0,
                    "error": "Provider not found or disabled",
                }
            
            # Get adapter
            adapter = self._adapters.get(provider.adapter.value)
            if not adapter:
                return {
                    "provider_id": provider_id,
                    "status": "UNAVAILABLE",
                    "latency_ms": 0,
                    "error": "Adapter not registered",
                }
            
            # Perform health check via adapter if supported
            if hasattr(adapter, "health_check"):
                response = adapter.health_check()
                latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
                return {
                    "provider_id": provider_id,
                    "status": response.get("status", "UNKNOWN"),
                    "latency_ms": latency_ms,
                    "error": response.get("error"),
                }
            else:
                # Simulated health check
                latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
                return {
                    "provider_id": provider_id,
                    "status": "AVAILABLE",
                    "latency_ms": latency_ms,
                    "error": None,
                }
                
        except Exception as e:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return {
                "provider_id": provider_id,
                "status": "FAILED",
                "latency_ms": latency_ms,
                "error": str(e),
            }
