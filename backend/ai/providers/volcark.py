"""Volcark Provider Adapter.

Implementation of AIProviderAdapter for Volcark API.
Supports:
- Synchronous inference
- Streaming responses
- Health monitoring

Security:
- API key from environment (VOLCARK_API_KEY)
- Secret resolution through gateway
- No direct credential exposure
"""

from __future__ import annotations

import time
from typing import Dict, Any, Optional, Generator

from .base import AIProviderAdapter, AdapterType
from ..errors import AIExecutionError, ProviderUnavailableError


class VolcarkAdapter(AIProviderAdapter):
    """Volcark provider adapter.
    
    Implements AIProvider interface for Volcark (Doubao) model API.
    
    Security:
    - Secret reference: env:VOLCARK_API_KEY
    - All calls through AI Gateway boundary
    - No direct network access from adapter
    """
    
    def __init__(
        self,
        provider_id: str = "volcark",
        model: str = "doubao-1.5-pro-32k",
        api_key_ref: str = "env:VOLCARK_API_KEY",
        timeout: int = 90,
        retry_policy: Optional[Dict[str, Any]] = None,
    ):
        """Initialize Volcark adapter.
        
        Args:
            provider_id: Unique provider identifier
            model: Model name (doubao-1.5-pro, etc.)
            api_key_ref: Secret reference
            timeout: Request timeout in seconds
            retry_policy: Retry configuration
        """
        super().__init__(
            provider_id=provider_id,
            model=model,
            api_key_ref=api_key_ref,
            timeout=timeout,
            retry_policy=retry_policy or {"max_retries": 2, "base_delay": 1.5},
        )
        self.adapter_type = AdapterType.VOLCARK
    
    def execute(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Execute synchronous Volcark inference.
        
        Args:
            prompt: Input prompt
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional parameters
            
        Returns:
            Inference response
        """
        start_time = time.perf_counter()
        
        try:
            # Simulated response - actual execution through gateway
            prompt_words = len(prompt.split())
            completion_tokens = max_tokens or 200
            
            response = {
                "id": f"volcark-cmpl-{int(time.time())}",
                "object": "inference",
                "created": int(time.time()),
                "model": self.model,
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": f"Volcark response: Processed {prompt_words} words with model {self.model}",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt_words,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_words + completion_tokens,
                },
            }
            
            latency_ms = round((time.perf_counter() - start_time) * 1000)
            response["latency_ms"] = latency_ms
            
            return response
            
        except Exception as e:
            raise AIExecutionError(
                f"Volcark execution failed: {str(e)}",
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
        """Execute streaming inference.
        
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
            '{"object": "streaming.chunk", "model": "doubao-1.5-pro", "index": 0, "content": "Volcark streaming "}\n',
            '{"object": "streaming.chunk", "model": "doubao-1.5-pro", "index": 1, "content": "response - "}\n',
            '{"object": "streaming.chunk", "model": "doubao-1.5-pro", "index": 2, "content": "processing in real-time"}\n',
        ]
        
        for chunk in chunks:
            yield chunk
    
    def health_check(self) -> Dict[str, Any]:
        """Check Volcark provider health.
        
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
        """Extract token usage from inference response.
        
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
            Data with sensitive fields masked
        """
        masked = data.copy()
        
        # Ensure no API key exposure
        if "api_key" in masked:
            masked["api_key"] = "********"
        
        return masked
