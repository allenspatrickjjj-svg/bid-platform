"""Provider Health Monitor — Provider availability and performance tracking.

Features:
1. Health check monitoring for providers
2. Availability tracking over time
3. Latency measurement and statistics
4. Error rate calculation
5. Read-only monitoring interface

Security:
- Read-only access only
- No modifications to provider configuration
- No secret exposure in health data
- Tenant-isolated health metrics
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
from enum import Enum
import time
import logging

logger = logging.getLogger("ai.provider.health")


class ProviderHealthStatus(str, Enum):
    """Provider health status values."""
    UNKNOWN = "UNKNOWN"
    AVAILABLE = "AVAILABLE"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"
    FAILED = "FAILED"


class HealthCheckResult:
    """Result of a single provider health check.
    
    Attributes:
        provider_id: Provider identifier
        timestamp: When check was performed
        status: Health status
        latency_ms: Request latency in milliseconds
        error: Error message if failed
        is_simulated: Whether this is a simulated check
    """
    
    def __init__(
        self,
        provider_id: str,
        timestamp: datetime,
        status: ProviderHealthStatus,
        latency_ms: float,
        error: Optional[str] = None,
        is_simulated: bool = False,
    ):
        self.provider_id = provider_id
        self.timestamp = timestamp
        self.status = status
        self.latency_ms = latency_ms
        self.error = error
        self.is_simulated = is_simulated
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for API response."""
        return {
            "provider_id": self.provider_id,
            "timestamp": self.timestamp.isoformat(),
            "status": self.status,
            "latency_ms": self.latency_ms,
            "error": self.error,
            "is_simulated": self.is_simulated,
        }


class ProviderHealthMetrics:
    """Aggregated health metrics for a provider.
    
    Attributes:
        provider_id: Provider identifier
        total_checks: Total number of health checks
        available_checks: Number of available results
        degraded_checks: Number of degraded results
        unavailable_checks: Number of unavailable results
        failed_checks: Number of failed results
        avg_latency_ms: Average latency across checks
        min_latency_ms: Minimum latency
        max_latency_ms: Maximum latency
        error_rate: Percentage of checks resulting in error
        last_check: Most recent health check
        last_available: Last time provider was available
    """
    
    def __init__(self, provider_id: str):
        self.provider_id = provider_id
        self.total_checks = 0
        self.available_checks = 0
        self.degraded_checks = 0
        self.unavailable_checks = 0
        self.failed_checks = 0
        self.latency_sum = 0.0
        self.latency_min: Optional[float] = None
        self.latency_max: Optional[float] = None
        self.last_check: Optional[datetime] = None
        self.last_available: Optional[datetime] = None
    
    @property
    def avg_latency_ms(self) -> float:
        """Calculate average latency."""
        if self.total_checks == 0:
            return 0.0
        return self.latency_sum / self.total_checks
    
    @property
    def error_rate(self) -> float:
        """Calculate error rate (failed + unavailable)."""
        if self.total_checks == 0:
            return 0.0
        return (self.failed_checks + self.unavailable_checks) / self.total_checks
    
    @property
    def current_status(self) -> ProviderHealthStatus:
        """Calculate current health status based on metrics."""
        if self.total_checks == 0:
            return ProviderHealthStatus.UNKNOWN
        
        # If recent checks show failure, return FAILED
        if self.failed_checks > 0:
            return ProviderHealthStatus.FAILED
        
        # If many degraded, return DEGRADED
        if self.degraded_checks > self.total_checks * 0.2:
            return ProviderHealthStatus.DEGRADED
        
        # If any unavailable, return UNAVAILABLE
        if self.unavailable_checks > 0:
            return ProviderHealthStatus.UNAVAILABLE
        
        # If most recent check is available, return AVAILABLE
        if self.available_checks > 0:
            return ProviderHealthStatus.AVAILABLE
        
        return ProviderHealthStatus.UNKNOWN
    
    def record_check(self, result: HealthCheckResult) -> None:
        """Record a new health check result.
        
        Args:
            result: HealthCheckResult to record
        """
        self.total_checks += 1
        self.last_check = result.timestamp
        
        if result.status == ProviderHealthStatus.AVAILABLE:
            self.available_checks += 1
            self.last_available = result.timestamp
        elif result.status == ProviderHealthStatus.DEGRADED:
            self.degraded_checks += 1
        elif result.status == ProviderHealthStatus.UNAVAILABLE:
            self.unavailable_checks += 1
        elif result.status == ProviderHealthStatus.FAILED:
            self.failed_checks += 1
        
        # Update latency statistics
        if result.latency_ms > 0:
            self.latency_sum += result.latency_ms
            
            if self.latency_min is None or result.latency_ms < self.latency_min:
                self.latency_min = result.latency_ms
            
            if self.latency_max is None or result.latency_ms > self.latency_max:
                self.latency_max = result.latency_ms
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert aggregated metrics to dict."""
        return {
            "provider_id": self.provider_id,
            "total_checks": self.total_checks,
            "status": self.current_status,
            "latency": {
                "avg_ms": round(self.avg_latency_ms, 2),
                "min_ms": round(self.latency_min, 2) if self.latency_min is not None else None,
                "max_ms": round(self.latency_max, 2) if self.latency_max is not None else None,
            },
            "availability": {
                "available": self.available_checks,
                "degraded": self.degraded_checks,
                "unavailable": self.unavailable_checks,
                "failed": self.failed_checks,
                "error_rate": round(self.error_rate * 100, 2),
            },
            "last_check": self.last_check.isoformat() if self.last_check else None,
            "last_available": self.last_available.isoformat() if self.last_available else None,
        }


class ProviderHealthMonitor:
    """Provider Health Monitor - tracks provider availability and performance.
    
    Features:
    - Record and store health check results
    - Aggregate metrics over time
    - Current status calculation
    - Time-series analysis
    
    Security:
    - Read-only operations only
    - No modifications to provider configuration
    - No secret exposure in health data
    - Tenant-isolated monitoring (tracked by provider_id, not tenant)
    """
    
    def __init__(self):
        """Initialize Provider Health Monitor."""
        self._checks: Dict[str, List[HealthCheckResult]] = {}
        self._metrics: Dict[str, ProviderHealthMetrics] = {}
        self._window = timedelta(hours=24)  # Keep 24 hours of history
    
    def record_health_check(self, result: HealthCheckResult) -> None:
        """Record a new health check result.
        
        Args:
            result: HealthCheckResult to record
        """
        provider_id = result.provider_id
        
        # Initialize provider tracking if needed
        if provider_id not in self._checks:
            self._checks[provider_id] = []
            self._metrics[provider_id] = ProviderHealthMetrics(provider_id)
        
        # Add to history
        self._checks[provider_id].append(result)
        
        # Update aggregated metrics
        self._metrics[provider_id].record_check(result)
        
        # Clean up old entries
        self._cleanup_old_checks(provider_id)
        
        logger.info(
            "health_check_recorded provider=%s status=%s latency_ms=%.2f success=%s",
            provider_id,
            result.status,
            result.latency_ms,
            result.status == ProviderHealthStatus.AVAILABLE,
        )
    
    def _cleanup_old_checks(self, provider_id: str) -> None:
        """Remove checks older than the retention window.
        
        Args:
            provider_id: Provider to cleanup
        """
        if provider_id not in self._checks:
            return
        
        now = datetime.now()
        cutoff = now - self._window
        
        # Filter out old checks
        self._checks[provider_id] = [
            check for check in self._checks[provider_id]
            if check.timestamp >= cutoff
        ]
    
    def get_health_history(
        self,
        provider_id: str,
        limit: int = 100,
    ) -> List[HealthCheckResult]:
        """Get recent health check history for a provider.
        
        Args:
            provider_id: Provider to query
            limit: Maximum number of results to return
            
        Returns:
            List of HealthCheckResult, most recent first
        """
        if provider_id not in self._checks:
            return []
        
        # Return most recent checks first, limited by count
        return sorted(
            self._checks[provider_id],
            key=lambda x: x.timestamp,
            reverse=True,
        )[:limit]
    
    def get_metrics(self, provider_id: str) -> Optional[ProviderHealthMetrics]:
        """Get aggregated metrics for a provider.
        
        Args:
            provider_id: Provider to query
            
        Returns:
            ProviderHealthMetrics if available, None otherwise
        """
        return self._metrics.get(provider_id)
    
    def get_all_metrics(self) -> Dict[str, ProviderHealthMetrics]:
        """Get aggregated metrics for all providers.
        
        Returns:
            Dictionary of provider_id -> metrics
        """
        return self._metrics.copy()
    
    def get_current_status(self, provider_id: str) -> ProviderHealthStatus:
        """Get current operational status for a provider.
        
        Args:
            provider_id: Provider to check
            
        Returns:
            Current ProviderHealthStatus
        """
        metrics = self.get_metrics(provider_id)
        if not metrics:
            return ProviderHealthStatus.UNKNOWN
        
        return metrics.current_status
    
    def check_provider_health(
        self,
        provider_id: str,
        adapter: Any,
    ) -> HealthCheckResult:
        """Perform a health check on a provider.
        
        Args:
            provider_id: Provider to check
            adapter: Provider adapter for actual health check
            
        Returns:
            HealthCheckResult with check details
        """
        start_time = time.perf_counter()
        timestamp = datetime.now()
        
        try:
            # Check if adapter supports health check
            if hasattr(adapter, "health_check"):
                health_response = adapter.health_check()
                
                latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
                
                status = ProviderHealthStatus(health_response.get("status", "UNKNOWN"))
                error = health_response.get("error")
                
                return HealthCheckResult(
                    provider_id=provider_id,
                    timestamp=timestamp,
                    status=status,
                    latency_ms=latency_ms,
                    error=error,
                )
            else:
                # Simulated health check for this phase
                latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
                
                # Default to simulated available for W2-A02
                return HealthCheckResult(
                    provider_id=provider_id,
                    timestamp=timestamp,
                    status=ProviderHealthStatus.AVAILABLE,
                    latency_ms=latency_ms,
                    is_simulated=True,
                )
                
        except Exception as e:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            
            return HealthCheckResult(
                provider_id=provider_id,
                timestamp=timestamp,
                status=ProviderHealthStatus.FAILED,
                latency_ms=latency_ms,
                error=str(e),
            )
    
    def refresh_provider_health(
        self,
        provider_id: str,
        adapter: Any,
    ) -> HealthCheckResult:
        """Refresh and record health check for a provider.
        
        Args:
            provider_id: Provider to refresh
            adapter: Provider adapter
            
        Returns:
            Updated HealthCheckResult
        """
        result = self.check_provider_health(provider_id, adapter)
        self.record_health_check(result)
        return result
