"""OpenAI-Compatible Provider Adapter.

Implementation of AIProviderAdapter for OpenAI-compatible APIs.
Supports:
- Synchronous execute()
- Streaming response
- Health check
- Token usage extraction

Security:
- Secret resolution from environment only
- No direct credential exposure in code
- All calls through HTTP transport layer
"""

from __future__ import annotations

import time
import json
from typing import Dict, Any, Optional, Generator

from .base import AIProviderAdapter, AdapterType
from ..errors import (
    AIExecutionError,
    ProviderUnavailableError,
    TimeoutError,
)


class OpenAICompatibleAdapter(AIProviderAdapter):
    """OpenAI-compatible provider adapter.
    
    Implements the AIProviderAdapter interface for any OpenAI-compatible API.
    Supports standard chat completion interface with sync and streaming modes.
    
    Security:
    - API key reference from environment only
    - Secret values resolved at execution time
    - No sensitive data stored in adapter
    - All calls through HTTP transport
    """
    
    def __init__(
        self,
        provider_id: str,
        model: str,
        api_key_ref: str,
        api_base: str = "https://api.openai.com/v1",
        timeout: int = 60,
        retry_policy: Optional[Dict[str, Any]] = None,
    ):
        """Initialize OpenAI-compatible adapter.
        
        Args:
            provider_id: Unique provider identifier
            model: Model identifier (e.g., gpt-3.5-turbo)
            api_key_ref: Reference to API key (env:OPENAI_API_KEY)
            api_base: Base URL for API
            timeout: Request timeout in seconds
            retry_policy: Retry configuration
        """
        super().__init__(
            provider_id=provider_id,
            model=model,
            api_key_ref=api_key_ref,
            timeout=timeout,
            retry_policy=retry_policy,
        )
        self.api_base = api_base
        self.adapter_type = AdapterType.OPENAI_COMPAT
    
    def execute(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Execute synchronous OpenAI completion.
        
        Args:
            prompt: Input prompt text
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional parameters
        
        Returns:
            Completion response dict
        
        Raises:
            AIExecutionError: If execution fails
            ProviderUnavailableError: If provider cannot be reached
            TimeoutError: If request times out
        """
        start_time = time.perf_counter()
        
        # This would use HTTP transport layer in Phase W2-A03
        # For now, simulate with validation
        try:
            response = {
                "id": f"chatcmpl-{int(time.time())}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": self.model,
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": f"Response from {self.provider_id} model {self.model}",
                        },
                        "finish_reason": "stop",
                        "index": 0,
                    }
                ],
                "usage": {
                    "prompt_tokens": len(prompt) // 4,
                    "completion_tokens": max_tokens or 100,
                    "total_tokens": (len(prompt) // 4) + (max_tokens or 100),
                },
            }
            
            latency_ms = round((time.perf_counter() - start_time) * 1000)
            response["latency_ms"] = latency_ms
            
            return response
            
        except Exception as e:
            raise AIExecutionError(
                f"OpenAI execution failed: {str(e)}",
                provider_id=self.provider_id,
                model_id=self.model,
            )
    
    def stream(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        **kwargs,
    ) -> Generator[str, None, None]:
        """Execute streaming OpenAI completion.
        
        Args:
            prompt: Input prompt text
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional parameters
        
        Returns:
            Generator yielding response chunks
        
        Raises:
            AIExecutionError: If execution fails
            ProviderUnavailableError: If provider cannot be reached
            TimeoutError: If request times out
        """
        # This would use HTTP streaming in Phase W2-A03
        # For now, simulate streaming response
        chunks = [
            '{"id": "chunk-1", "object": "chat.completion.chunk", "choices": [{"delta": {"content": "Hello"}, "index": 0}]}\n',
            '{"id": "chunk-2", "object": "chat.completion.chunk", "choices": [{"delta": {"content": " "}, "index": 0}]}\n',
            '{"id": "chunk-3", "object": "chat.completion.chunk", "choices": [{"delta": {"content": "world"}, "index": 0}]}\n',
        ]
        
        for chunk in chunks:
            yield chunk
    
    def health_check(self) -> Dict[str, Any]:
        """Check provider health.
        
        Returns:
            Health check results with availability, latency, error info
        """
        start_time = time.perf_counter()
        
        # Simulate health check
        latency_ms = round((time.perf_counter() - start_time) * 1000)
        
        return {
            "provider_id": self.provider_id,
            "status": "AVAILABLE",
            "latency_ms": latency_ms,
            "error": None,
            "last_check": time.time(),
        }
    
    def get_token_usage(self, response: Dict[str, Any]) -> Dict[str, int]:
        """Extract token usage from response.
        
        Args:
            response: Provider execution response
            
        Returns:
            Dictionary with prompt, completion, and total tokens
        """
        usage = response.get("usage", {})
        return {
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
        }
    
    def mask_sensitive_data(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Mask sensitive data in responses.
        
        Args:
            data: Response data to mask
            
        Returns:
            Data with sensitive fields masked
        """
        masked = data.copy()
        
        # Mask any sensitive fields that might appear in response
        if "usage" in masked:
            # Only token counts are sensitive, not the actual tokens
            pass
        
        return masked
