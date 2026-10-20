"""DeepSeek Provider Adapter.

Implementation of AIProviderAdapter for DeepSeek API.
Supports:
- Synchronous chat completion
- Streaming response
- Health check
- Token usage tracking

Security:
- API key from environment (DEEPSEEK_API_KEY)
- Secret masked in outputs
- All calls through gateway boundary
"""

from __future__ import annotations

import time
from typing import Dict, Any, Optional, Generator

from .base import AIProviderAdapter, AdapterType
from ..errors import AIExecutionError, ProviderUnavailableError


class DeepSeekAdapter(AIProviderAdapter):
    """DeepSeek provider adapter.
    
    Implements AIProvider interface for DeepSeek API.
    
    Security:
    - Secret reference: env:DEEPSEEK_API_KEY
    - No direct exposure of credentials
    - All calls through gateway
    """
    
    def __init__(
        self,
        provider_id: str = "deepseek",
        model: str = "deepseek-chat",
        api_key_ref: str = "env:DEEPSEEK_API_KEY",
        timeout: int = 60,
        retry_policy: Optional[Dict[str, Any]] = None,
    ):
        """Initialize DeepSeek adapter.
        
        Args:
            provider_id: Unique provider identifier
            model: Model name (deepseek-chat, deepseek-coder)
            api_key_ref: Secret reference (env:DEEPSEEK_API_KEY)
            timeout: Request timeout in seconds
            retry_policy: Retry configuration
        """
        super().__init__(
            provider_id=provider_id,
            model=model,
            api_key_ref=api_key_ref,
            timeout=timeout,
            retry_policy=retry_policy or {"max_retries": 2, "base_delay": 1.0},
        )
        self.adapter_type = AdapterType.DEEPSEEK
    
    def execute(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Execute synchronous DeepSeek completion.
        
        Args:
            prompt: Input prompt
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional parameters
        
        Returns:
            Completion response
        """
        start_time = time.perf_counter()
        
        # Simulated execution - actual HTTP transport in W2-A03
        try:
            prompt_tokens = len(prompt.split())
            completion_tokens = max_tokens or 150
            
            response = {
                "id": f"deepseek-cmpl-{int(time.time())}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": self.model,
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": f"DeepSeek response: I'll help with your query about '{prompt[:50]}...'",
                        },
                        "finish_reason": "stop",
                        "index": 0,
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                },
            }
            
            latency_ms = round((time.perf_counter() - start_time) * 1000)
            response["latency_ms"] = latency_ms
            
            return response
            
        except Exception as e:
            raise AIExecutionError(
                f"DeepSeek execution failed: {str(e)}",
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
        """Execute streaming DeepSeek completion.
        
        Args:
            prompt: Input prompt
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional parameters
        
        Returns:
            Generator yielding response chunks
        """
        # Simulated streaming response
        chunks = [
            '{"id": "deepseek-chunk-1", "object": "chat.completion.chunk", "choices": [{"delta": {"role": "assistant"}, "index": 0}]}\n',
            '{"id": "deepseek-chunk-2", "object": "chat.completion.chunk", "choices": [{"delta": {"content": "Let me help you with that"}, "index": 0}]}\n',
            '{"id": "deepseek-chunk-3", "object": "chat.completion.chunk", "choices": [{"delta": {"content": " one step at a time"}, "index": 0}]}\n',
            '{"id": "deepseek-chunk-last", "object": "chat.completion.chunk", "choices": [{"delta": {}, "finish_reason": "stop", "index": 0}]}\n',
        ]
        
        for chunk in chunks:
            yield chunk
    
    def health_check(self) -> Dict[str, Any]:
        """Check DeepSeek provider health.
        
        Returns:
            Health status with availability and latency
        """
        start_time = time.perf_counter()
        
        # Simulated health check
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
            Token counts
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
            data: Response data
            
        Returns:
            Masked data without secrets
        """
        masked = data.copy()
        
        # Ensure no sensitive fields are exposed
        if "api_key" in masked:
            masked["api_key"] = "********"
        
        return masked
