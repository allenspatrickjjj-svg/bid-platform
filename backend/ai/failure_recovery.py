"""Failure Recovery Runtime — Provider failure handling and recovery policy.

Responsible for:
1. Unified error handling for provider failures
2. Fallback policy enforcement
3. Circuit breaker integration
4. Audit event logging
5. Safe error transformation

Security:
- No provider internal errors exposed to clients
- Credentials never leaked
- Stack traces masked in responses
- Fallback decisions auditable
"""

from __future__ import annotations

from typing import Dict, Optional, Any, Callable
from enum import Enum
import time
import logging
from functools import wraps

from .errors import (
    ProviderUnavailableError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderNetworkError,
    AIExecutionError,
    GatewayError,
)
from .execution_persistence import (
    ExecutionPersistenceService,
    ExecutionStatus,
    ExecutionAuditEvent,
)

logger = logging.getLogger("ai.failure.recovery")


class FailureType(str, Enum):
    """Types of provider failures."""
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    RATE_LIMIT = "rate_limit"
    UNAVAILABLE = "unavailable"
    AUTHENTICATION = "authentication"
    AUTHORIZATION = "authorization"
    BAD_REQUEST = "bad_request"
    INTERNAL_ERROR = "internal_error"
    UNKNOWN = "unknown"


class FallbackPolicy(str, Enum):
    """Fallback behavior configuration."""
    NEVER = "never"
    ON_FAILURE = "on_failure"
    ON_DEGRADED = "on_degraded"
    ALWAYS = "always"


class FailureRecoveryResult:
    """Result of failure recovery attempt.
    
    Attributes:
        should_fallback: Whether fallback should be attempted
        fallback_count: Number of fallbacks attempted
        next_provider: Next provider to use for fallback
        error_safe: Whether error can be safely exposed
        error_message: Sanitized error message for client
        audit_metadata: Metadata for audit logging
    """
    
    def __init__(
        self,
        should_fallback: bool,
        fallback_count: int = 0,
        next_provider: Optional[str] = None,
        error_safe: bool = True,
        error_message: Optional[str] = None,
        audit_metadata: Optional[Dict[str, Any]] = None,
    ):
        self.should_fallback = should_fallback
        self.fallback_count = fallback_count
        self.next_provider = next_provider
        self.error_safe = error_safe
        self.error_message = error_message
        self.audit_metadata = audit_metadata or {}


class FailureRecoveryManager:
    """Failure Recovery Manager - handles provider error handling and recovery.
    
    Features:
    - Unified error type mapping
    - Fallback policy enforcement
    - Circuit breaker coordination
    - Audit event logging
    - Safe error transformation
    
    Security:
    - No provider internal errors exposed
    - Credentials masked in errors
    - Error messages sanitized
    - Fallback decisions logged
    """
    
    def __init__(
        self,
        persistence: ExecutionPersistenceService,
        circuit_breaker: Any,  # CircuitBreaker type
        max_retries: int = 2,
        max_fallbacks: int = 1,
    ):
        """Initialize failure recovery manager.
        
        Args:
            persistence: Execution persistence service
            circuit_breaker: Circuit breaker for fault tolerance
            max_retries: Maximum retry attempts
            max_fallbacks: Maximum fallback attempts
        """
        self._persistence = persistence
        self._circuit_breaker = circuit_breaker
        self.max_retries = max_retries
        self.max_fallbacks = max_fallbacks
        
        # Failure counts per execution
        self._failure_counts: Dict[str, int] = {}
        self._circuit_open: Dict[str, bool] = {}
    
    def classify_failure(self, error: Exception) -> FailureType:
        """Classify provider error into standardized failure type.
        
        Args:
            error: Original exception
            
        Returns:
            FailureType classification
        """
        error_type = type(error).__name__
        
        if isinstance(error, ProviderTimeoutError):
            return FailureType.TIMEOUT
        elif isinstance(error, ProviderNetworkError):
            return FailureType.NETWORK_ERROR
        elif isinstance(error, ProviderRateLimitError):
            return FailureType.RATE_LIMIT
        elif isinstance(error, ProviderUnavailableError):
            return FailureType.UNAVAILABLE
        elif "timeout" in error_type.lower():
            return FailureType.TIMEOUT
        elif "connection" in error_type.lower() or "network" in error_type.lower():
            return FailureType.NETWORK_ERROR
        elif "rate" in error_type.lower() or "limit" in error_type.lower():
            return FailureType.RATE_LIMIT
        elif "unavailable" in error_type.lower() or "503" in str(error):
            return FailureType.UNAVAILABLE
        elif "401" in str(error) or "authentication" in error_type.lower():
            return FailureType.AUTHENTICATION
        elif "403" in str(error) or "forbidden" in error_type.lower():
            return FailureType.AUTHORIZATION
        elif "400" in str(error) or "bad_request" in error_type.lower():
            return FailureType.BAD_REQUEST
        elif "500" in str(error) or "internal" in error_type.lower():
            return FailureType.INTERNAL_ERROR
        
        return FailureType.UNKNOWN
    
    def should_attempt_fallback(
        self,
        failure_type: FailureType,
        fallback_count: int,
        policy: FallbackPolicy = FallbackPolicy.ON_FAILURE,
    ) -> bool:
        """Determine if fallback should be attempted.
        
        Args:
            failure_type: Type of failure
            fallback_count: Number of fallbacks already attempted
            policy: Fallback policy
            
        Returns:
            True if fallback should be attempted
        """
        # Check fallback limits
        if fallback_count >= self.max_fallbacks:
            return False
        
        # Check policy configuration
        if policy == FallbackPolicy.NEVER:
            return False
        
        if policy == FallbackPolicy.ALWAYS:
            return True
        
        if policy == FallbackPolicy.ON_DEGRADED:
            # Only fallback for degraded status (not critical failures)
            return failure_type in [
                FailureType.TIMEOUT,
                FailureType.DEGRADED,
            ]
        
        # Default FallbackPolicy.ON_FAILURE - fallback on most failures
        return failure_type in [
            FailureType.TIMEOUT,
            FailureType.NETWORK_ERROR,
            FailureType.UNAVAILABLE,
            FailureType.RATE_LIMIT,
            FailureType.INTERNAL_ERROR,
            FailureType.UNKNOWN,
        ]
    
    def get_safe_error_message(
        self,
        failure_type: FailureType,
        original_error: Exception,
    ) -> str:
        """Get sanitized error message safe for client exposure.
        
        Args:
            failure_type: Type of failure
            original_error: Original exception
            
        Returns:
            Sanitized error message
        """
        base_messages = {
            FailureType.TIMEOUT: "Request timed out while communicating with AI provider",
            FailureType.NETWORK_ERROR: "Network error connecting to AI provider",
            FailureType.RATE_LIMIT: "AI provider rate limit reached",
            FailureType.UNAVAILABLE: "AI provider currently unavailable",
            FailureType.AUTHENTICATION: "Authentication failed with AI provider",
            FailureType.AUTHORIZATION: "Authorization failed with AI provider",
            FailureType.BAD_REQUEST: "Invalid request sent to AI provider",
            FailureType.INTERNAL_ERROR: "Internal error from AI provider",
            FailureType.UNKNOWN: "Unexpected error occurred with AI provider",
        }
        
        base_msg = base_messages.get(failure_type, "AI provider error")
        
        # Add context without exposing details
        return f"{base_msg} (error type: {failure_type.value})"
    
    async def handle_failure(
        self,
        execution_id: str,
        tenant_id: int,
        provider_id: str,
        error: Exception,
        fallback_policy: FallbackPolicy = FallbackPolicy.ON_FAILURE,
    ) -> FailureRecoveryResult:
        """Handle provider failure and determine recovery action.
        
        Args:
            execution_id: Current execution identifier
            tenant_id: Tenant identifier
            provider_id: Provider that failed
            error: Original exception
            fallback_policy: Fallback policy
            
        Returns:
            FailureRecoveryResult with recovery action
        """
        failure_type = self.classify_failure(error)
        current_failure_count = self._failure_counts.get(execution_id, 0)
        
        # Log failure for audit
        self._persistence.log_provider_failure(
            execution_id=execution_id,
            tenant_id=tenant_id,
            provider_id=provider_id,
            error_message=str(error),
        )
        
        # Increment failure count
        self._failure_counts[execution_id] = current_failure_count + 1
        
        # Check circuit breaker
        if self._circuit_breaker.is_circuit_open():
            logger.warning(f"Circuit breaker open, cannot attempt fallback for {execution_id}")
            return FailureRecoveryResult(
                should_fallback=False,
                error_safe=True,
                error_message="Service currently unavailable (circuit breaker open)",
                audit_metadata={"circuit_breaker": "open"},
            )
        
        # Check fallback eligibility
        should_fallback = self.should_attempt_fallback(
            failure_type=failure_type,
            fallback_count=current_failure_count,
            policy=fallback_policy,
        )
        
        if not should_fallback:
            logger.info(f"Fallback not eligible for execution {execution_id}, failure type: {failure_type}")
            return FailureRecoveryResult(
                should_fallback=False,
                error_safe=True,
                error_message=self.get_safe_error_message(failure_type, error),
                audit_metadata={"failure_type": failure_type.value},
            )
        
        # Increment circuit breaker failure count
        self._circuit_breaker.record_failure()
        
        # For Phase W2-A04, fallback to secondary provider (mock implementation)
        next_provider = None  # Would resolve secondary provider in real implementation
        
        logger.info(
            f"Fallback decision for execution {execution_id}: should_fallback={should_fallback}, "
            f"failure_count={current_failure_count + 1}, next_provider={next_provider}"
        )
        
        return FailureRecoveryResult(
            should_fallback=True,
            fallback_count=current_failure_count + 1,
            next_provider=next_provider,
            error_safe=True,
            error_message=None,  # No error if fallback will be attempted
            audit_metadata={
                "failure_type": failure_type.value,
                "from_provider": provider_id,
                "to_provider": next_provider,
            },
        )
    
    def wrap_execution(
        self,
        execution_id: str,
        tenant_id: int,
        provider_id: str,
        fallback_policy: FallbackPolicy = FallbackPolicy.ON_FAILURE,
    ) -> Callable:
        """Decorator to wrap provider execution with failure recovery.
        
        Args:
            execution_id: Execution identifier
            tenant_id: Tenant identifier
            provider_id: Provider identifier
            fallback_policy: Fallback policy
            
        Returns:
            Decorated function with failure recovery
        """
        def decorator(func: Callable) -> Callable:
            @wraps(func)
            async def wrapper(*args, **kwargs):
                try:
                    return await func(*args, **kwargs)
                except Exception as e:
                    # Handle failure and attempt recovery
                    recovery_result = await self.handle_failure(
                        execution_id=execution_id,
                        tenant_id=tenant_id,
                        provider_id=provider_id,
                        error=e,
                        fallback_policy=fallback_policy,
                    )
                    
                    if recovery_result.should_fallback:
                        # Would execute fallback in real implementation
                        logger.info(
                            f"Fallback triggered for execution {execution_id}, "
                            f"next provider: {recovery_result.next_provider}"
                        )
                        
                        # Log fallback usage
                        self._persistence.log_fallback_used(
                            execution_id=execution_id,
                            tenant_id=tenant_id,
                            from_provider=provider_id,
                            to_provider=recovery_result.next_provider,
                        )
                    
                    # Re-raise with safe error if no fallback or fallback failed
                    if recovery_result.error_message:
                        raise AIExecutionError(recovery_result.error_message) from e
                    
                    # If fallback will be attempted, return placeholder or continue
                    # Actual fallback execution would happen in gateway
                    raise
                    
            return wrapper
        return decorator
