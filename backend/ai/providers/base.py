"""Base Interface for AI Provider Adapters.

Defines the contract that all provider adapters must implement:
- execute(): Synchronous provider calls
- stream(): Streaming provider responses
- health_check(): Provider health monitoring
- get_token_usage(): Token usage tracking

Security:
- All implementations must respect gateway boundary
- No direct access to provider credentials
- Secret resolution handled through gateway
"""

from __future__ import annotations

from typing import Dict, Any, Optional, Generator
from enum import Enum


class AdapterType(str, Enum):
    """Provider adapter types."""
    OPENAI_COMPAT = "openai_compat"
    DEEPSEEK = "deepseek"
    VOLCARK = "volcark"
    ANTHROPIC = "anthropic"


class AIProviderAdapter:
    """Base interface for all AI provider adapters.
    
    All provider adapters must implement this interface to be used through
    the AI Gateway boundary. This ensures consistent execution, streaming,
    and health check patterns across all providers.
    
    Security:
    - All provider configuration references from environment only
    - No direct exposure of secrets in adapter interface
    - Tenant isolation enforced at Gateway level
    """
    
    def __init__(
        self,
        provider_id: str,
        model: str,
        api_key_ref: str,
        timeout: int = 60,
        retry_policy: Optional[Dict[str, Any]] = None,
    ):
        """Initialize provider adapter.
        
        Args:
            provider_id: Unique provider identifier
            model: Model identifier for this provider
            api_key_ref: Reference to API key (env:NAME format)
            timeout: Request timeout in seconds
            retry_policy: Retry configuration (max_retries, backoff, etc.)
        """
        self.provider_id = provider_id
        self.model = model
        self.api_key_ref = api_key_ref
        self.timeout = timeout
        self.retry_policy = retry_policy or {"max_retries": 3, "base_delay": 1.0}
    
    def execute(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Execute synchronous provider call.
        
        Args:
            prompt: Input prompt text
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional provider-specific parameters
            
        Returns:
            Provider response dict with content, usage, etc.
            
        Raises:
            AIExecutionError: If execution fails
            ProviderUnavailableError: If provider is unavailable
            TimeoutError: If request times out
        """
        raise NotImplementedError("Adapter must implement execute()")
    
    def stream(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        **kwargs,
    ) -> Generator[str, None, None]:
        """Execute streaming provider call.
        
        Args:
            prompt: Input prompt text
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional provider-specific parameters
            
        Returns:
            Generator yielding response chunks
            
        Raises:
            AIExecutionError: If execution fails
            ProviderUnavailableError: If provider is unavailable
            TimeoutError: If request times out
        """
        raise NotImplementedError("Adapter must implement stream()")
    
    def health_check(self) -> Dict[str, Any]:
        """Perform health check on provider.
        
        Returns:
            Health check results with availability, latency, error info
            
        Raises:
            ProviderUnavailableError: If provider cannot be reached
        """
        raise NotImplementedError("Adapter must implement health_check()")
    
    def get_token_usage(self, response: Dict[str, Any]) -> Dict[str, int]:
        """Extract token usage from provider response.
        
        Args:
            response: Provider execution response
            
        Returns:
            Dictionary with prompt_tokens, completion_tokens, total_tokens
        """
        # Default implementation - adapters should override for specific provider
        return {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
    
    def mask_sensitive_data(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Mask sensitive data in responses for security.
        
        Args:
            data: Data to mask
            
        Returns:
            Data with sensitive fields masked
        """
        # Default implementation - adapters should override
        return data
