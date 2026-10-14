"""Retry Policy (Phase C5-2) - exponential backoff with max retry limits.

Enforces:
- Max retry count (configurable, default 3)
- Exponential backoff delay between retries
- Prevent infinite retry loops
- Retry reason tracking

Security Constraints:
- No direct data modification
- All retry state tracked in execution records
"""
from __future__ import annotations

from typing import Dict, Optional
import time
from datetime import datetime


class RetryPolicy:
    """Retry policy with exponential backoff.

    Features:
    - Max retry limit configuration
    - Exponential backoff calculation
    - Retry attempt tracking
    - No infinite retries enforcement
    """

    def __init__(
        self,
        max_retry: int = 3,
        base_delay_seconds: float = 1.0,
        max_delay_seconds: float = 60.0,
    ):
        """Initialize retry policy.

        Args:
            max_retry: Maximum number of retry attempts (default: 3)
            base_delay_seconds: Initial delay for backoff (default: 1.0s)
            max_delay_seconds: Maximum delay between retries (default: 60s)
        """
        self.max_retry = max_retry
        self.base_delay = base_delay_seconds
        self.max_delay = max_delay_seconds
        # W2-B03 P0 修复：test_retry_tracking / test_retry_policy_basic 期望
        # RetryPolicy 直接暴露 record_attempt / get_attempt_count（委托给内部 RetryTracker）。
        self._tracker = RetryTracker(self)

    def record_attempt(self, node_id: str, reason: str) -> Dict[str, Any]:
        """Record a retry attempt for a node (delegates to internal tracker)."""
        return self._tracker.record_attempt(node_id, reason)

    def get_attempt_count(self, node_id: str) -> int:
        """Get current retry count for node (delegates to internal tracker)."""
        return self._tracker.get_attempt_count(node_id)

    def calculate_delay(self, attempt: int) -> float:
        """Calculate exponential backoff delay for given attempt.

        Formula: base_delay * 2^attempt (capped at max_delay)

        Args:
            attempt: Current retry attempt number (0-based)

        Returns:
            Delay in seconds
        """
        delay = self.base_delay * (2 ** attempt)
        return min(delay, self.max_delay)

    def can_retry(self, attempt: int) -> bool:
        """Check if another retry is allowed.

        Args:
            attempt: Current retry attempt number

        Returns:
            True if retry is allowed, False if max retries exceeded
        """
        return attempt < self.max_retry

    def get_next_attempt(self, current_attempt: int) -> Optional[int]:
        """Get next attempt number, if retry allowed.

        Returns:
            Next attempt number, or None if max retries exceeded
        """
        if self.can_retry(current_attempt):
            return current_attempt + 1
        return None

    def format_retry_log(self, node_id: str, attempt: int, reason: str) -> Dict[str, Any]:
        """Format retry log entry.

        Args:
            node_id: Node being retried
            attempt: Attempt number
            reason: Failure reason

        Returns:
            Formatted retry log entry
        """
        return {
            "node_id": node_id,
            "attempt": attempt,
            "reason": reason,
            "delay_seconds": self.calculate_delay(attempt),
            "timestamp": datetime.utcnow().isoformat(),
            "max_retry_exceeded": not self.can_retry(attempt),
        }

    @staticmethod
    def from_config(config: Dict[str, Any]) -> "RetryPolicy":
        """Create RetryPolicy from configuration dict.

        Args:
            config: Dictionary with max_retry, base_delay, max_delay

        Returns:
            Configured RetryPolicy instance
        """
        return RetryPolicy(
            max_retry=config.get("max_retry", 3),
            base_delay_seconds=config.get("base_delay", 1.0),
            max_delay_seconds=config.get("max_delay", 60.0),
        )


class RetryTracker:
    """Track retry attempts for individual nodes."""

    def __init__(self, policy: RetryPolicy):
        self._policy = policy
        self._attempts: Dict[str, int] = {}
        self._retry_history: Dict[str, List[Dict]] = {}

    def record_attempt(self, node_id: str, reason: str) -> Dict[str, Any]:
        """Record a retry attempt for a node.

        Args:
            node_id: Node being retried
            reason: Failure reason

        Returns:
            Retry attempt details

        Raises:
            ValueError: If max retries exceeded
        """
        current = self._attempts.get(node_id, 0)

        if not self._policy.can_retry(current):
            raise ValueError(f"Max retry attempts ({self._policy.max_retry}) exceeded for node {node_id}")

        # Increment attempt count
        next_attempt = current + 1
        self._attempts[node_id] = next_attempt

        # Record history
        entry = self._policy.format_retry_log(node_id, next_attempt, reason)
        if node_id not in self._retry_history:
            self._retry_history[node_id] = []
        self._retry_history[node_id].append(entry)

        return entry

    def get_attempt_count(self, node_id: str) -> int:
        """Get current retry count for node."""
        return self._attempts.get(node_id, 0)

    def get_retry_history(self, node_id: str) -> List[Dict]:
        """Get full retry history for node."""
        return self._retry_history.get(node_id, [])

    def reset(self, node_id: str) -> None:
        """Reset retry count for node (e.g., on successful execution)."""
        if node_id in self._attempts:
            del self._attempts[node_id]
        if node_id in self._retry_history:
            del self._retry_history[node_id]
