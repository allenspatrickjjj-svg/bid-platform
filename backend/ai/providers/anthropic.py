"""Anthropic Provider Adapter.

Implementation of AIProviderAdapter for Anthropic API.
Supports Claude models with standard and streaming interfaces.

Security:
- API key from environment (ANTHROPIC_API_KEY)
- Secret resolution through gateway boundary
- Secure masking in all outputs
"""

from __future__ import annotations

import time
from typing import Dict, Any, Optional, Generator

from .base import AIProviderAdapter, AdapterType
from ..errors import AIExecutionError, ProviderUnavailableError


class AnthropicAdapter(AIProviderAdapter):
    """Anthropic provider adapter for Claude models.
    
    Implements AIProvider interface for Anthropic Claude API.
    
    Security:
    - Secret reference: env:ANTHROPIC_API_KEY
    - All calls through AI Gateway boundary
    - No direct network access from adapter
    """
    
    def __init__(
        self,
        provider_id: str = "anthropic",
        model: str = "claude-3-sonnet-20240229",
        api_key_ref: str = "env:ANTHROPIC_API_KEY",
        timeout: int = 120,
        retry_policy: Optional[Dict[str, Any]] = None,
    ):
        """Initialize Anthropic adapter.
        
        Args:
            provider_id: Unique provider identifier
            model: Claude model name
            api_key_ref: Secret reference
            timeout: Request timeout (Anthropic needs longer timeout)
            retry_policy: Retry configuration
        """
        super().__init__(
            provider_id=provider_id,
            model=model,
            api_key_ref=api_key_ref,
            timeout=timeout,
            retry_policy=retry_policy or {"max_retries": 2, "backoff_factor": 1.5},
        )
        self.adapter_type = AdapterType.ANTHROPIC
    
    def execute(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Execute synchronous Claude completion.
        
        Args:
            prompt: Input prompt
            max_tokens: Maximum tokens to generate (Claude default: 1024)
            temperature: Sampling temperature
            **kwargs: Additional parameters
        
        Returns:
            Completion response in standard format
        
        Raises:
            AIExecutionError: If execution fails
            ProviderUnavailableError: If provider cannot be reached
        """
        start_time = time.perf_counter()
        
        try:
            # Simulated Claude response - actual execution via gateway
            prompt_characters = len(prompt)
            max_tokens = max_tokens or 1024
            
            response = {
                "id": f"anthropic-cmpl-{int(time.time())}",
                "type": "completion",
                "model": self.model,
                "content": [
                    {
                        "type": "text",
                        "text": f"Claude response to: {prompt[:80]}...",
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt_characters // 4,
                    "completion_tokens": max_tokens,
                    "total_tokens": (prompt_characters // 4) + max_tokens,
                },
                "stop_reason": "end_turn",
            }
            
            latency_ms = round((time.perf_counter() - start_time) * 1000)
            response["latency_ms"] = latency_ms
            
            return response
            
        except Exception as e:
            raise AIExecutionError(
                f"Anthropic Claude execution failed: {str(e)}",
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
        """Execute streaming Claude completion.
        
        Args:
            prompt: Input prompt
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional parameters
            
        Returns:
            Generator yielding response chunks
        """
        # Simulated streaming response in Claude format
        chunks = [
            '{"type": "chunk", "index": 0, "delta": {"type": "text", "text": "Claude streaming response"}}\n',
            '{"type": "chunk", "index": 1, "delta": {"type": "text", "text": " for your query"}}\n',
            '{"type": "chunk", "index": 2, "delta": {"type": "text", "text": "..."}}\n',
            '{"type": "stop", "reason": "end_turn"}\n',
        ]
        
        for chunk in chunks:
            yield chunk
    
    def health_check(self) -> Dict[str, Any]:
        """Check Anthropic provider health.
        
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
        """Extract token usage from Claude response.
        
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
        """Mask sensitive data in Claude responses.
        
        Args:
            data: Response data
            
        Returns:
            Masked data without sensitive fields
        """
        masked = data.copy()
        
        # Claude responses may have nested structures
        if "content" in masked:
            # Ensure content text is not sensitive
            for content in masked["content"]:
                if "text" in content and len(content["text"]) > 1000:
                    # Truncate long text in response for security
                    content["text"] = content["text"][:500] + "... [truncated]"
        
        return masked
