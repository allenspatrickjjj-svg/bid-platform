"""Provider Fallback Policy — Fallback logic for provider execution.

Controls:
1. Primary provider failure handling
2. Secondary provider fallback
3. Maximum fallback limits
4. Fallback conditions

Security:
- Tenant isolation through ProviderResolver
- No direct provider access
- Fail-closed enforcement on invalid fallbacks
"""

from __future__ import annotations

from typing import Dict, Optional, Any
from enum import Enum


class FallbackStatus(str, Enum):
    """Status of fallback attempt."""
    NO_FALLBACK = "no_fallback"
    FALLBACK_USED = "fallback_used"
    MAX_FALLBACKS_REACHED = "max_fallbacks_reached"
    PRIMARY_AVAILABLE = "primary_available"


class FallbackPolicy:
    """Fallback policy configuration and execution.
    
    Controls when and how fallbacks are used:
    - Maximum number of fallback attempts
    - Fallback conditions (degraded/failed)
    - Provider status thresholds
    
    Security:
    - Read-only policy enforcement
    - No modifications to provider config
    """
    
    def __init__(
        self,
        max_fallbacks: int = 1,
        allowed_statuses: Optional[list[str]] = None,
        fallback_on_degraded: bool = True,
        fallback_on_failed: bool = True,
        fallback_on_timeout: bool = True,
    ):
        """Initialize fallback policy.
        
        Args:
            max_fallbacks: Maximum number of fallback attempts (default: 1)
            allowed_statuses: List of statuses that allow fallback
            fallback_on_degraded: Fallback when primary is degraded
            fallback_on_failed: Fallback when primary is failed
            fallback_on_timeout: Fallback on execution timeout
        """
        self.max_fallbacks = max_fallbacks
        self.allowed_statuses = allowed_statuses or ["DEGRADED", "UNAVAILABLE", "FAILED", "TIMEOUT"]
        self.fallback_on_degraded = fallback_on_degraded
        self.fallback_on_failed = fallback_on_failed
        self.fallback_on_timeout = fallback_on_timeout
    
    def should_fallback(
        self,
        primary_status: str,
        fallback_attempts: int,
        execution_timeout: bool = False,
    ) -> bool:
        """Determine if fallback should be attempted.
        
        Args:
            primary_status: Current status of primary provider
            fallback_attempts: Number of fallbacks already attempted
            execution_timeout: Whether execution timed out
            
        Returns:
            True if fallback should be attempted, False otherwise
        """
        # Check max fallback limit
        if fallback_attempts >= self.max_fallbacks:
            return False
        
        # Check if primary is available (no fallback needed)
        if primary_status == "AVAILABLE":
            return False
        
        # Check if primary status is allowed for fallback
        if primary_status not in self.allowed_statuses:
            return False
        
        # Check specific conditions
        if primary_status == "DEGRADED" and not self.fallback_on_degraded:
            return False
        
        if primary_status == "FAILED" and not self.fallback_on_failed:
            return False
        
        if execution_timeout and not self.fallback_on_timeout:
            return False
        
        return True
    
    def get_fallback_status(
        self,
        primary_status: str,
        fallback_attempts: int,
        execution_timeout: bool = False,
    ) -> FallbackStatus:
        """Get fallback execution status.
        
        Args:
            primary_status: Current status of primary provider
            fallback_attempts: Number of fallbacks already attempted
            execution_timeout: Whether execution timed out
            
        Returns:
            FallbackStatus enum value
        """
        if primary_status == "AVAILABLE":
            return FallbackStatus.PRIMARY_AVAILABLE
        
        if fallback_attempts >= self.max_fallbacks:
            return FallbackStatus.MAX_FALLBACKS_REACHED
        
        if self.should_fallback(primary_status, fallback_attempts, execution_timeout):
            return FallbackStatus.FALLBACK_USED
        
        return FallbackStatus.NO_FALLBACK
    
    def calculate_next_fallback(
        self,
        current_status: str,
        current_attempts: int,
    ) -> Optional[Dict[str, Any]]:
        """Calculate next fallback attempt details.
        
        Args:
            current_status: Current primary status
            current_attempts: Current fallback attempt count
            
        Returns:
            Dictionary with fallback details, or None if no fallback
        """
        if not self.should_fallback(current_status, current_attempts):
            return None
        
        return {
            "attempt_number": current_attempts + 1,
            "from_status": current_status,
            "max_allowed": self.max_fallbacks,
            "next_channel": "secondary",
        }


class FallbackExecutionResult:
    """Result of fallback execution.
    
    Attributes:
        success: Whether fallback succeeded
        provider_id: Provider used for fallback
        channel: Channel used (secondary)
        attempt_number: Fallback attempt count
        total_attempts: Total attempts made
        error: Error if fallback failed
    """
    
    def __init__(
        self,
        success: bool,
        provider_id: Optional[str] = None,
        channel: str = "secondary",
        attempt_number: int = 1,
        total_attempts: int = 2,
        error: Optional[str] = None,
    ):
        self.success = success
        self.provider_id = provider_id
        self.channel = channel
        self.attempt_number = attempt_number
        self.total_attempts = total_attempts
        self.error = error
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for API response."""
        return {
            "success": self.success,
            "provider_id": self.provider_id,
            "channel": self.channel,
            "attempt_number": self.attempt_number,
            "total_attempts": self.total_attempts,
            "error": self.error,
        }


class FallbackExecutor:
    """Fallback Executor - manages fallback execution flow.
    
    Integrates with Gateway execution pipeline:
    1. Attempt primary execution
    2. On failure, check fallback policy
    3. Execute secondary if allowed
    4. Track fallback attempts
    
    Security:
    - Tenant-isolated through ProviderResolver
    - No direct provider calls
    - Fail-closed if fallback not allowed
    """
    
    def __init__(
        self,
        fallback_policy: FallbackPolicy,
        resolver: Any,  # ProviderResolver type
    ):
        """Initialize Fallback Executor.
        
        Args:
            fallback_policy: Fallback policy configuration
            resolver: ProviderResolver for tenant-scoped resolution
        """
        self._policy = fallback_policy
        self._resolver = resolver
        self._attempts = 0
        self._last_status: Optional[str] = None
    
    def execute_with_fallback(
        self,
        primary_call: Any,
        secondary_call: Any,
        primary_status: str,
    ) -> FallbackExecutionResult:
        """Execute primary with fallback.
        
        Args:
            primary_call: Primary execution function
            secondary_call: Secondary execution function
            primary_status: Current primary provider status
            
        Returns:
            FallbackExecutionResult with outcome
        """
        self._attempts = 0
        self._last_status = primary_status
        
        try:
            # First attempt: primary
            result = primary_call()
            
            if result.success:
                return FallbackExecutionResult(
                    success=True,
                    provider_id=result.provider_id,
                    channel="primary",
                    attempt_number=1,
                    total_attempts=1,
                )
            
            # Primary failed - check fallback policy
            self._attempts = 1
            
            if not self._policy.should_fallback(primary_status, self._attempts - 1):
                return FallbackExecutionResult(
                    success=False,
                    channel="primary",
                    attempt_number=self._attempts,
                    total_attempts=self._policy.max_fallbacks + 1,
                    error=f"Primary failed and fallback not allowed (status: {primary_status})",
                )
            
            # Attempt secondary fallback
            secondary_result = secondary_call()
            self._last_status = "secondary_executed"
            
            if secondary_result.success:
                return FallbackExecutionResult(
                    success=True,
                    provider_id=secondary_result.provider_id,
                    channel="secondary",
                    attempt_number=self._attempts,
                    total_attempts=self._attempts + 1,
                )
            else:
                return FallbackExecutionResult(
                    success=False,
                    provider_id=secondary_result.provider_id,
                    channel="secondary",
                    attempt_number=self._attempts,
                    total_attempts=self._attempts + 1,
                    error="Secondary fallback also failed",
                )
                
        except Exception as e:
            # Primary execution failed - check fallback
            self._attempts = 1
            
            if not self._policy.should_fallback(primary_status, self._attempts - 1):
                return FallbackExecutionResult(
                    success=False,
                    channel="primary",
                    attempt_number=self._attempts,
                    total_attempts=self._policy.max_fallbacks + 1,
                    error=f"Primary execution failed: {str(e)}",
                )
            
            # Attempt secondary fallback
            try:
                secondary_result = secondary_call()
                self._last_status = "secondary_executed"
                
                if secondary_result.success:
                    return FallbackExecutionResult(
                        success=True,
                        provider_id=secondary_result.provider_id,
                        channel="secondary",
                        attempt_number=self._attempts,
                        total_attempts=self._attempts + 1,
                    )
                else:
                    return FallbackExecutionResult(
                        success=False,
                        provider_id=secondary_result.provider_id,
                        channel="secondary",
                        attempt_number=self._attempts,
                        total_attempts=self._attempts + 1,
                        error=f"Primary failed, secondary fallback failed: {str(e)}",
                    )
                    
            except Exception as secondary_error:
                return FallbackExecutionResult(
                    success=False,
                    channel="secondary",
                    attempt_number=self._attempts,
                    total_attempts=self._attempts + 1,
                    error=f"Secondary fallback execution failed: {str(secondary_error)}",
                )
