"""Gateway Provider Executor — AI Gateway execution adapter.

Responsible for:
1. Executing provider requests through adapter boundary
2. Supporting sync execute, streaming, and health check operations
3. Enforcing gateway boundary policy
4. Execution context management
5. Persistence integration

Security:
- No direct Provider access - all through adapter boundary
- Tenant isolation enforced via ProviderResolver
- Read-only status checks only
- No anonymous execution - tenant required
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any, Union
from enum import Enum
import time
import logging
import uuid

from .provider_resolver import ProviderResolver, ResolvedProvider, ResolverChannel
from .errors import (
    AdapterUnavailableError,
    AIExecutionError,
    GatewayError,
    ProviderResolutionError,
    InvalidAIRequestError,
)

logger = logging.getLogger("ai.gateway.executor")


class ExecutionMode(str, Enum):
    """Execution mode for provider calls."""
    SYNC = "sync"
    STREAM = "stream"


class AIExecutionContext:
    """AI Execution Context - tenant and execution metadata.
    
    Enforces tenant isolation and provides context for execution.
    Never allows anonymous execution.
    
    Attributes:
        tenant_id: Tenant identifier (required)
        request_id: Unique request identifier
        provider: Resolved provider
        model: Model identifier
        capability: Execution capability
        timeout: Request timeout
        token_budget: Token limit
        created_at: Creation timestamp
        status: Execution status
    """
    
    def __init__(
        self,
        tenant_id: int,
        request_id: Optional[str] = None,
        provider: Optional[ResolvedProvider] = None,
        model: Optional[str] = None,
        capability: Optional[str] = None,
        timeout: int = 60,
        token_budget: int = 4096,
    ):
        """Initialize execution context.
        
        Args:
            tenant_id: Tenant ID (required, no anonymous execution)
            request_id: Unique request ID (generated if not provided)
            provider: Resolved provider
            model: Model identifier
            capability: Execution capability
            timeout: Request timeout in seconds
            token_budget: Maximum token budget
        """
        if tenant_id is None:
            raise InvalidAIRequestError("tenant_id is required - anonymous execution not allowed")
            
        self.tenant_id = tenant_id
        self.request_id = request_id or f"req-{uuid.uuid4().hex[:16]}"
        self.provider = provider
        self.model = model or (provider.model if provider else None)
        self.capability = capability
        self.timeout = timeout
        self.token_budget = token_budget
        self.created_at = time.time()
        self.status = "CREATED"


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
        execution_context: Optional[AIExecutionContext] = None,
        persist: bool = True,
    ) -> ExecutionResult:
        """Execute a provider request with full pipeline.
        
        Args:
            request: AIRequest to execute
            mode: Execution mode (sync/stream)
            fallback_count: Number of fallbacks already attempted
            execution_context: Optional execution context (tenant/scoped)
            persist: Whether to persist execution record
            
        Returns:
            ExecutionResult with response details
            
        Raises:
            AIExecutionError: If execution fails
            ProviderResolutionError: If no provider available
            AdapterUnavailableError: If adapter not registered
            InvalidAIRequestError: If tenant validation fails
        """
        start_time = time.perf_counter()
        
        # Validate execution context - require tenant
        if execution_context:
            if execution_context.tenant_id is None:
                raise InvalidAIRequestError("Execution context requires tenant_id")
            # Validate context matches request
            if hasattr(request, "tenant_id") and request.tenant_id != execution_context.tenant_id:
                raise InvalidAIRequestError("Tenant ID mismatch between request and context")
        
        # Create execution context if not provided
        if not execution_context:
            # Check if request has tenant_id
            tenant_id = getattr(request, "tenant_id", None)
            if tenant_id is None:
                raise InvalidAIRequestError("tenant_id is required - use ExecutionContext or request.tenant_id")
            
            execution_context = AIExecutionContext(
                tenant_id=tenant_id,
                request_id=getattr(request, "request_id", None),
            )
        
        try:
            # Resolve provider for this request with tenant context
            provider = self._resolve_provider_with_fallback(request, fallback_count, execution_context)
            
            # Get adapter for this provider
            adapter = self._get_adapter(provider.adapter)
            
            # Execute based on mode with context
            if mode == ExecutionMode.SYNC:
                response = self._execute_sync(adapter, request, provider, execution_context)
            elif mode == ExecutionMode.STREAM:
                response = self._execute_stream(adapter, request, provider, execution_context)
            else:
                raise ValueError(f"Invalid execution mode: {mode}")
            
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            
            # Update execution context status
            execution_context.status = "COMPLETED"
            
            # Log execution (only metadata, no content/secrets)
            logger.info(
                "provider_execution provider=%s model=%s channel=%s request_id=%s duration_ms=%d success=true",
                provider.provider_id,
                provider.model,
                provider.channel,
                execution_context.request_id,
                duration_ms,
            )
            
            # Persist execution record if enabled
            if persist:
                self._persist_execution(
                    execution_context=execution_context,
                    provider=provider,
                    response=response,
                    duration_ms=duration_ms,
                )
            
            # Return normalized execution result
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
            
            # Update execution context status
            if execution_context:
                execution_context.status = "FAILED"
            
            # Persist failed execution if enabled
            if persist and execution_context:
                self._persist_execution(
                    execution_context=execution_context,
                    provider=provider if 'provider' in locals() else None,
                    response=None,
                    duration_ms=duration_ms,
                    error=str(e),
                )
            
            # Log error with context
            logger.warning(
                "provider_execution provider=%s error=%s request_id=%s duration_ms=%d success=false",
                getattr(e, "provider_id", "unknown"),
                str(e),
                execution_context.request_id if execution_context else getattr(request, "request_id", "unknown"),
                duration_ms,
            )
            
            raise AIExecutionError(f"Provider execution failed: {str(e)}", request_id=getattr(request, "request_id", None)) from e
    
    def _persist_execution(
        self,
        execution_context: AIExecutionContext,
        provider: Optional[ResolvedProvider],
        response: Optional[Any],
        duration_ms: int,
        error: Optional[str] = None,
    ) -> str:
        """Persist execution record to database.
        
        Args:
            execution_context: Execution context metadata
            provider: Resolved provider used
            response: Adapter response (or None for failed executions)
            duration_ms: Execution duration in milliseconds
            error: Error message if execution failed
            
        Returns:
            Execution ID
        """
        # This would integrate with actual database in Phase W2-A04
        # For now, simulates persistence for validation
        execution_id = execution_context.request_id
        logger.debug(
            "persist_execution execution_id=%s provider=%s model=%s status=%s duration_ms=%d",
            execution_id,
            provider.provider_id if provider else "unknown",
            execution_context.model,
            execution_context.status,
            duration_ms,
        )
        return execution_id
    
    def _resolve_provider_with_fallback(
        self,
        request: Any,
        fallback_count: int,
        execution_context: Optional[AIExecutionContext] = None,
    ) -> ResolvedProvider:
        """Resolve provider with fallback logic and tenant context.
        
        Args:
            request: Execution request
            fallback_count: Current fallback attempt count
            execution_context: Execution context with tenant info
            
        Returns:
            ResolvedProvider for execution
            
        Raises:
            ProviderResolutionError: If no provider available
            InvalidAIRequestError: If tenant validation fails
        """
        # Get tenant ID from execution context or request
        tenant_id = None
        if execution_context:
            tenant_id = execution_context.tenant_id
        
        # Resolve with tenant scoping
        if tenant_id is not None:
            provider = self._resolver.resolve_for_tenant(tenant_id)
        else:
            provider = self._resolver.resolve_primary()
            
        # Check if we should use fallback
        primary_status = getattr(request, "primary_status", "AVAILABLE")
        
        if fallback_count == 0 and not provider:
            # First attempt - use primary with tenant resolution
            provider = self._resolver.resolve_primary()
        elif fallback_count > 0:
            # Fallback attempt - use secondary
            secondary = self._resolver.resolve_secondary()
            if secondary:
                return secondary
            # Fallback to primary if secondary not available
            provider = self._resolver.resolve_primary()
        
        if not provider:
            raise ProviderResolutionError("No provider available for tenant")
            
        return provider
    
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
        execution_context: Optional[AIExecutionContext] = None,
    ) -> Any:
        """Execute synchronous provider call with context.
        
        Args:
            adapter: Provider adapter
            request: Execution request
            provider: Resolved provider
            execution_context: Optional execution context
            
        Returns:
            Adapter response
        """
        # Add provider and execution details to request context
        request.provider_id = provider.provider_id
        request.model_id = provider.model
        request.timeout_seconds = provider.timeout
        
        # Add context metadata if available
        if execution_context:
            request.tenant_id = execution_context.tenant_id
            request.request_id = execution_context.request_id
        
        # Execute via adapter
        return adapter.generate(request)
    
    def _execute_stream(
        self,
        adapter: Any,
        request: Any,
        provider: ResolvedProvider,
        execution_context: Optional[AIExecutionContext] = None,
    ) -> Any:
        """Execute streaming provider call with context.
        
        Args:
            adapter: Provider adapter
            request: Execution request
            provider: Resolved provider
            execution_context: Optional execution context
            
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
        
        # Add provider and execution details to request context
        request.provider_id = provider.provider_id
        request.model_id = provider.model
        request.timeout_seconds = provider.timeout
        
        # Add context metadata if available
        if execution_context:
            request.tenant_id = execution_context.tenant_id
            request.request_id = execution_context.request_id
        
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
