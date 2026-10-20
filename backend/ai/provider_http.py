"""Provider HTTP Transport Layer - HTTP client for provider calls.

Implements:
- HTTP/HTTPS transport for provider API calls
- Timeout configuration
- Retry policy with exponential backoff
- Circuit breaker for fault tolerance
- Fail-closed error handling

Security:
- No direct provider access from adapters
- All calls through transport layer
- Timeout enforcement to prevent hanging requests
- Retry limits with backoff to prevent overload
"""

from __future__ import annotations

import time
import random
from typing import Dict, Optional, Any, Tuple
from enum import Enum
import logging

import requests
from requests.adapters import HTTPAdapter as RequestsHTTPAdapter
from urllib3.util.retry import Retry
from urllib3.connectionpool import HTTPConnectionPool

from ..errors import ProviderUnavailableError, TimeoutError, AIExecutionError

logger = logging.getLogger("ai.provider.transport")


class TransportStatus(str, Enum):
    """Transport operational status."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"


class CircuitBreaker:
    """Circuit breaker for provider HTTP transport.
    
    Prevents cascading failures by stopping calls when provider is unhealthy.
    States:
    - CLOSED: Normal operation, allow calls
    - OPEN: Circuit is open, reject calls
    - HALF_OPEN: Testing if provider recovered
    """
    
    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        half_open_max_calls: int = 3,
    ):
        """Initialize circuit breaker.
        
        Args:
            failure_threshold: Number of failures before opening circuit
            recovery_timeout: Time in seconds before attempting recovery
            half_open_max_calls: Max calls allowed in half-open state
        """
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.half_open_max_calls = half_open_max_calls
        
        self.failure_count = 0
        self.success_count = 0
        self.state = "CLOSED"
        self.last_failure_time: Optional[float] = None
        self.half_open_calls = 0
    
    def is_circuit_open(self) -> bool:
        """Check if circuit is open and should reject calls.
        
        Returns:
            True if circuit is open, False otherwise
        """
        if self.state == "OPEN":
            # Check if recovery timeout has elapsed
            if time.time() - self.last_failure_time >= self.recovery_timeout:
                self.state = "HALF_OPEN"
                self.half_open_calls = 0
                return False
            return True
        
        if self.state == "HALF_OPEN":
            return self.half_open_calls >= self.half_open_max_calls
        
        return False
    
    def record_success(self) -> None:
        """Record successful call."""
        self.failure_count = 0
        self.success_count += 1
        
        if self.state == "HALF_OPEN":
            # Successful recovery - close circuit
            self.state = "CLOSED"
            self.half_open_calls = 0
    
    def record_failure(self) -> None:
        """Record failed call."""
        self.failure_count += 1
        self.success_count = 0
        
        if self.state == "CLOSED" and self.failure_count >= self.failure_threshold:
            self.state = "OPEN"
            self.last_failure_time = time.time()
            logger.warning(f"Circuit breaker OPENED after {self.failure_count} failures")
        
        elif self.state == "HALF_OPEN":
            # Failure in half-open - back to open
            self.state = "OPEN"
            self.last_failure_time = time.time()
            self.half_open_calls = 0
            logger.warning("Circuit breaker re-opened after failure in half-open state")
    
    def get_status(self) -> str:
        """Get current circuit breaker status."""
        if self.state == "CLOSED":
            return TransportStatus.HEALTHY
        elif self.state == "HALF_OPEN":
            return TransportStatus.DEGRADED
        else:  # OPEN
            return TransportStatus.UNHEALTHY


class ProviderHTTPClient:
    """HTTP Client for provider API calls.
    
    Features:
    - Configurable timeouts
    - Retry with exponential backoff
    - Circuit breaker for fault tolerance
    - Fail-safe execution
    - Connection pooling
    
    Security:
    - Timeout enforcement prevents hanging requests
    - Retry limits prevent overload
    - Circuit breaker prevents cascading failures
    - Fail-closed error handling
    """
    
    def __init__(
        self,
        base_url: str,
        timeout: int = 60,
        max_retries: int = 3,
        backoff_factor: float = 1.0,
        circuit_breaker: Optional[CircuitBreaker] = None,
    ):
        """Initialize HTTP client.
        
        Args:
            base_url: Base URL for provider API
            timeout: Request timeout in seconds
            max_retries: Maximum number of retry attempts
            backoff_factor: Exponential backoff multiplier
            circuit_breaker: Optional circuit breaker for fault tolerance
        """
        self.base_url = base_url
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.circuit_breaker = circuit_breaker or CircuitBreaker()
        
        # Create session with retry configuration
        self.session = self._create_session()
    
    def _create_session(self) -> requests.Session:
        """Create and configure HTTP session with retry and circuit breaker.
        
        Returns:
            Configured requests Session
        """
        session = requests.Session()
        
        # Configure retry strategy
        retry_strategy = Retry(
            total=self.max_retries,
            backoff_factor=self.backoff_factor,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["POST", "GET"],
        )
        
        adapter = RequestsHTTPAdapter(max_retries=retry_strategy)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        
        return session
    
    def _calculate_backoff(self, attempt: int) -> float:
        """Calculate exponential backoff delay.
        
        Args:
            attempt: Current attempt number (0-based)
            
        Returns:
            Delay in seconds
        """
        # Exponential backoff: backoff * (2^attempt) + jitter
        delay = self.backoff_factor * (2 ** attempt)
        # Add jitter (0-0.1s) to prevent thundering herd
        delay += random.uniform(0, 0.1)
        return min(delay, 30.0)  # Cap at 30s
    
    def request(
        self,
        method: str,
        endpoint: str,
        headers: Optional[Dict[str, str]] = None,
        json: Optional[Dict[str, Any]] = None,
        stream: bool = False,
    ) -> Tuple[Optional[requests.Response], Dict[str, Any]]:
        """Make HTTP request to provider API.
        
        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint (appended to base_url)
            headers: Optional request headers
            json: Optional JSON payload
            stream: Whether to stream response
            
        Returns:
            Tuple of (Response object or None, metadata dict)
            
        Raises:
            ProviderUnavailableError: If circuit is open or provider unavailable
            TimeoutError: If request times out
            AIExecutionError: For other execution errors
        """
        # Check circuit breaker first
        if self.circuit_breaker.is_circuit_open():
            raise ProviderUnavailableError(
                f"Circuit breaker is open for provider {self.base_url}"
            )
        
        url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}"
        headers = headers or {}
        
        attempt = 0
        last_exception = None
        
        while attempt <= self.max_retries:
            try:
                start_time = time.perf_counter()
                
                response = self.session.request(
                    method=method,
                    url=url,
                    headers=headers,
                    json=json,
                    timeout=self.timeout,
                    stream=stream,
                )
                
                latency_ms = round((time.perf_counter() - start_time) * 1000)
                
                # Record success
                self.circuit_breaker.record_success()
                
                metadata = {
                    "status_code": response.status_code,
                    "latency_ms": latency_ms,
                    "attempt": attempt + 1,
                    "streaming": stream,
                }
                
                return response, metadata
                
            except requests.exceptions.Timeout as e:
                last_exception = e
                logger.warning(f"Request timed out (attempt {attempt + 1}): {url}")
                
                # Check if we should retry
                if attempt < self.max_retries:
                    delay = self._calculate_backoff(attempt)
                    time.sleep(delay)
                
                attempt += 1
                
            except requests.exceptions.ConnectionError as e:
                last_exception = e
                logger.error(f"Connection error (attempt {attempt + 1}): {url}")
                
                # Record failure
                self.circuit_breaker.record_failure()
                
                # No retry for connection errors - immediate failure
                raise ProviderUnavailableError(
                    f"Connection failed to provider {self.base_url}"
                ) from e
                
            except requests.exceptions.RequestException as e:
                last_exception = e
                logger.error(f"Request error (attempt {attempt + 1}): {url}: {str(e)}")
                
                # Record failure
                self.circuit_breaker.record_failure()
                
                # For other request errors, retry if not last attempt
                if attempt < self.max_retries:
                    delay = self._calculate_backoff(attempt)
                    time.sleep(delay)
                
                attempt += 1
        
        # All attempts failed
        self.circuit_breaker.record_failure()
        
        if isinstance(last_exception, requests.exceptions.Timeout):
            raise TimeoutError(
                f"Request timed out after {self.max_retries + 1} attempts"
            ) from last_exception
        
        raise AIExecutionError(
            f"Failed after {self.max_retries + 1} attempts: {str(last_exception)}"
        ) from last_exception
    
    def get(self, endpoint: str, **kwargs) -> Tuple[Optional[requests.Response], Dict[str, Any]]:
        """Make GET request."""
        return self.request("GET", endpoint, **kwargs)
    
    def post(self, endpoint: str, **kwargs) -> Tuple[Optional[requests.Response], Dict[str, Any]]:
        """Make POST request."""
        return self.request("POST", endpoint, **kwargs)
    
    def health_check(self) -> Dict[str, Any]:
        """Perform health check on provider.
        
        Returns:
            Health check results with status, latency, etc.
        """
        start_time = time.perf_counter()
        
        try:
            # Simple health endpoint check
            response, metadata = self.get("/health")
            
            latency_ms = round((time.perf_counter() - start_time) * 1000)
            
            if response and response.status_code == 200:
                self.circuit_breaker.record_success()
                return {
                    "status": "healthy",
                    "latency_ms": latency_ms,
                    "status_code": response.status_code,
                    "circuit_status": self.circuit_breaker.get_status(),
                }
            else:
                self.circuit_breaker.record_failure()
                return {
                    "status": "degraded",
                    "latency_ms": latency_ms,
                    "status_code": response.status_code if response else 0,
                    "circuit_status": self.circuit_breaker.get_status(),
                }
                
        except Exception as e:
            latency_ms = round((time.perf_counter() - start_time) * 1000)
            
            self.circuit_breaker.record_failure()
            
            return {
                "status": "unhealthy",
                "latency_ms": latency_ms,
                "error": str(e),
                "circuit_status": self.circuit_breaker.get_status(),
            }
