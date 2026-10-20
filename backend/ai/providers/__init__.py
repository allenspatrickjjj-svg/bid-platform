"""Provider Adapters - AI Provider runtime adapters for OpenAI-compatible and other providers.

Phase W2-A02: Real Provider Adapter Integration

Implements:
- AIProviderAdapter interface for all providers
- Concrete adapters for OpenAI-compatible, DeepSeek, Volcark, Anthropic
- Secret resolution and HTTP transport
- Streaming execution support

Security:
- All access through Gateway boundary
- No direct Provider calls from outside adapters
- Secret references from environment only
"""

from .base import AIProviderAdapter
from .openai_compat import OpenAICompatibleAdapter
from .deepseek import DeepSeekAdapter
from .volcark import VolcarkAdapter
from .anthropic import AnthropicAdapter

__all__ = [
    "AIProviderAdapter",
    "OpenAICompatibleAdapter",
    "DeepSeekAdapter",
    "VolcarkAdapter",
    "AnthropicAdapter",
]
