"""Provider Usage Tracking — AI Execution persistence and token/cost integration.

Responsible for:
1. Recording execution metrics (tokens, cost, time)
2. Integrating with AI Execution Persistence
3. Providing usage statistics for auditing and billing
4. No prompt/content storage (security constraint)

Security:
- No full prompt/content storage
- Only metadata and token usage
- No sensitive data persisted
- Tenant-isolated records
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from datetime import datetime
from enum import Enum
import logging

logger = logging.getLogger("ai.provider.usage")


class UsageEventType(str, Enum):
    """Type of usage event."""
    EXECUTION = "execution"
    FALLBACK = "fallback"
    RETRY = "retry"
    HEALTH_CHECK = "health_check"


class ProviderUsageRecord:
    """Single provider usage record.
    
    Attributes:
        execution_id: Unique execution identifier
        provider_id: Provider used
        model: Model used
        tenant_id: Tenant (for isolation)
        timestamp: When execution occurred
        tokens_prompt: Prompt token count
        tokens_completion: Completion token count
        tokens_total: Total tokens used
        estimated_cost: Estimated cost for this execution
        currency: Cost currency (default: CNY)
        execution_duration_ms: Total execution time
        fallback_count: Number of fallbacks used
        retry_count: Number of retries used
        success: Whether execution succeeded
        error_type: Error if failed
    """
    
    def __init__(
        self,
        execution_id: str,
        provider_id: str,
        model: str,
        tenant_id: int,
        timestamp: datetime,
        tokens_prompt: int,
        tokens_completion: int,
        estimated_cost: float,
        currency: str = "CNY",
        execution_duration_ms: int = 0,
        fallback_count: int = 0,
        retry_count: int = 0,
        success: bool = True,
        error_type: Optional[str] = None,
    ):
        self.execution_id = execution_id
        self.provider_id = provider_id
        self.model = model
        self.tenant_id = tenant_id
        self.timestamp = timestamp
        self.tokens_prompt = tokens_prompt
        self.tokens_completion = tokens_completion
        self.tokens_total = tokens_prompt + tokens_completion
        self.estimated_cost = estimated_cost
        self.currency = currency
        self.execution_duration_ms = execution_duration_ms
        self.fallback_count = fallback_count
        self.retry_count = retry_count
        self.success = success
        self.error_type = error_type
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for external system consumption."""
        return {
            "execution_id": self.execution_id,
            "provider_id": self.provider_id,
            "model": self.model,
            "tenant_id": self.tenant_id,
            "timestamp": self.timestamp.isoformat(),
            "tokens": {
                "prompt": self.tokens_prompt,
                "completion": self.tokens_completion,
                "total": self.tokens_total,
            },
            "estimated_cost": self.estimated_cost,
            "currency": self.currency,
            "execution_duration_ms": self.execution_duration_ms,
            "fallback_count": self.fallback_count,
            "retry_count": self.retry_count,
            "success": self.success,
            "error_type": self.error_type,
        }


class ProviderUsageSummary:
    """Aggregated usage summary for a provider.
    
    Attributes:
        provider_id: Provider identifier
        tenant_id: Tenant ID
        period_start: Start of summary period
        period_end: End of summary period
        total_executions: Total number of executions
        successful_executions: Number of successful executions
        failed_executions: Number of failed executions
        total_tokens: Total tokens used
        total_cost: Total estimated cost
        avg_duration_ms: Average execution duration
        success_rate: Execution success rate
    """
    
    def __init__(
        self,
        provider_id: str,
        tenant_id: int,
        period_start: datetime,
        period_end: datetime,
    ):
        self.provider_id = provider_id
        self.tenant_id = tenant_id
        self.period_start = period_start
        self.period_end = period_end
        self.total_executions = 0
        self.successful_executions = 0
        self.failed_executions = 0
        self.total_tokens = 0
        self.total_cost = 0.0
        self.total_duration_ms = 0
        self.fallback_count = 0
        self.retry_count = 0
    
    @property
    def success_rate(self) -> float:
        """Calculate success rate percentage."""
        if self.total_executions == 0:
            return 100.0
        return (self.successful_executions / self.total_executions) * 100
    
    @property
    def avg_duration_ms(self) -> float:
        """Calculate average duration."""
        if self.total_executions == 0:
            return 0.0
        return self.total_duration_ms / self.total_executions
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert summary to dict."""
        return {
            "provider_id": self.provider_id,
            "tenant_id": self.tenant_id,
            "period": {
                "start": self.period_start.isoformat(),
                "end": self.period_end.isoformat(),
            },
            "execution_stats": {
                "total": self.total_executions,
                "successful": self.successful_executions,
                "failed": self.failed_executions,
                "success_rate": round(self.success_rate, 2),
            },
            "token_usage": {
                "total": self.total_tokens,
            },
            "cost": {
                "total": round(self.total_cost, 4),
            },
            "performance": {
                "avg_duration_ms": round(self.avg_duration_ms, 2),
                "total_duration_ms": self.total_duration_ms,
            },
            "retries": {
                "total": self.retry_count,
            },
            "fallbacks": {
                "total": self.fallback_count,
            },
        }


class ProviderUsageTracker:
    """Provider Usage Tracker - records and queries provider execution metrics.
    
    Integrates with AI Execution Persistence:
    - Records token usage per execution
    - Tracks cost and performance metrics
    - Supports tenant-isolated queries
    - No prompt/content storage (security constraint)
    
    Security:
    - No full content storage - only metadata
    - Tenant-isolated query support
    - No sensitive data exposure
    - Read-only aggregation queries
    """
    
    def __init__(self):
        """Initialize Usage Tracker."""
        self._records: Dict[str, ProviderUsageRecord] = {}
        self._summaries: Dict[str, ProviderUsageSummary] = {}
    
    def record_execution(
        self,
        execution_id: str,
        provider_id: str,
        model: str,
        tenant_id: int,
        tokens_prompt: int,
        tokens_completion: int,
        estimated_cost: float,
        execution_duration_ms: int,
        fallback_count: int = 0,
        retry_count: int = 0,
        success: bool = True,
        error_type: Optional[str] = None,
    ) -> ProviderUsageRecord:
        """Record a single provider execution.
        
        Args:
            execution_id: Unique execution identifier
            provider_id: Provider used
            model: Model used
            tenant_id: Tenant for isolation
            tokens_prompt: Prompt token count
            tokens_completion: Completion token count
            estimated_cost: Estimated cost for this execution
            execution_duration_ms: Total execution time
            fallback_count: Number of fallbacks used
            retry_count: Number of retries used
            success: Whether execution succeeded
            error_type: Error if failed
            
        Returns:
            Created ProviderUsageRecord
        """
        record = ProviderUsageRecord(
            execution_id=execution_id,
            provider_id=provider_id,
            model=model,
            tenant_id=tenant_id,
            timestamp=datetime.now(),
            tokens_prompt=tokens_prompt,
            tokens_completion=tokens_completion,
            estimated_cost=estimated_cost,
            execution_duration_ms=execution_duration_ms,
            fallback_count=fallback_count,
            retry_count=retry_count,
            success=success,
            error_type=error_type,
        )
        
        self._records[execution_id] = record
        
        logger.info(
            "usage_recorded execution_id=%s provider=%s model=%s tokens=%d cost=%.4f success=%s",
            execution_id,
            provider_id,
            model,
            record.tokens_total,
            estimated_cost,
            success,
        )
        
        return record
    
    def get_record(self, execution_id: str) -> Optional[ProviderUsageRecord]:
        """Get a specific usage record by execution ID.
        
        Args:
            execution_id: Unique execution identifier
            
        Returns:
            ProviderUsageRecord if found, None otherwise
        """
        return self._records.get(execution_id)
    
    def get_provider_records(
        self,
        provider_id: str,
        tenant_id: Optional[int] = None,
        limit: int = 100,
    ) -> List[ProviderUsageRecord]:
        """Get usage records for a provider.
        
        Args:
            provider_id: Provider identifier
            tenant_id: Optional tenant for isolation
            limit: Maximum number of records to return
            
        Returns:
            List of ProviderUsageRecord
        """
        records = list(self._records.values())
        
        # Filter by provider and tenant
        filtered = [
            r for r in records
            if r.provider_id == provider_id
            and (tenant_id is None or r.tenant_id == tenant_id)
        ]
        
        # Return most recent first, limited
        return sorted(filtered, key=lambda x: x.timestamp, reverse=True)[:limit]
    
    def calculate_summary(
        self,
        provider_id: str,
        tenant_id: int,
        period_start: datetime,
        period_end: datetime,
    ) -> ProviderUsageSummary:
        """Calculate usage summary for a provider and period.
        
        Args:
            provider_id: Provider identifier
            tenant_id: Tenant ID
            period_start: Start of summary period
            period_end: End of summary period
            
        Returns:
            ProviderUsageSummary with aggregated metrics
        """
        summary = ProviderUsageSummary(
            provider_id=provider_id,
            tenant_id=tenant_id,
            period_start=period_start,
            period_end=period_end,
        )
        
        # Get records in time range
        records = [
            r for r in self._records.values()
            if r.provider_id == provider_id
            and r.tenant_id == tenant_id
            and period_start <= r.timestamp <= period_end
        ]
        
        for record in records:
            summary.total_executions += 1
            summary.total_tokens += record.tokens_total
            summary.total_cost += record.estimated_cost
            summary.total_duration_ms += record.execution_duration_ms
            summary.fallback_count += record.fallback_count
            summary.retry_count += record.retry_count
            
            if record.success:
                summary.successful_executions += 1
            else:
                summary.failed_executions += 1
        
        return summary
    
    def get_tenant_usage(
        self,
        tenant_id: int,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
    ) -> Dict[str, ProviderUsageSummary]:
        """Get usage summaries for all providers for a tenant.
        
        Args:
            tenant_id: Tenant ID
            period_start: Optional start of period
            period_end: Optional end of period
            
        Returns:
            Dictionary of provider_id -> ProviderUsageSummary
        """
        if period_start is None:
            period_start = datetime.now() - timedelta(days=30)
        if period_end is None:
            period_end = datetime.now()
        
        providers = set(
            r.provider_id
            for r in self._records.values()
            if r.tenant_id == tenant_id
        )
        
        summaries = {}
        for provider_id in providers:
            summaries[provider_id] = self.calculate_summary(
                provider_id=provider_id,
                tenant_id=tenant_id,
                period_start=period_start,
                period_end=period_end,
            )
        
        return summaries
    
    def get_total_cost_for_tenant(
        self,
        tenant_id: int,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
    ) -> float:
        """Calculate total estimated cost for a tenant.
        
        Args:
            tenant_id: Tenant ID
            period_start: Optional start of period
            period_end: Optional end of period
            
        Returns:
            Total estimated cost (sum of all providers)
        """
        summaries = self.get_tenant_usage(tenant_id, period_start, period_end)
        return sum(s.total_cost for s in summaries.values())
    
    def get_total_tokens_for_tenant(
        self,
        tenant_id: int,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
    ) -> int:
        """Calculate total tokens used for a tenant.
        
        Args:
            tenant_id: Tenant ID
            period_start: Optional start of period
            period_end: Optional end of period
            
        Returns:
            Total tokens across all providers
        """
        summaries = self.get_tenant_usage(tenant_id, period_start, period_end)
        return sum(s.total_tokens for s in summaries.values())
    
    def delete_old_records(self, days: int = 30) -> int:
        """Delete records older than specified days (cleanup).
        
        Args:
            days: Number of days to keep records
            
        Returns:
            Number of records deleted
        """
        cutoff = datetime.now() - timedelta(days=days)
        initial_count = len(self._records)
        
        self._records = {
            k: v for k, v in self._records.items()
            if v.timestamp >= cutoff
        }
        
        deleted = initial_count - len(self._records)
        
        logger.info(
            "usage_records_cleaned deleted=%d remaining=%d",
            deleted,
            len(self._records),
        )
        
        return deleted
