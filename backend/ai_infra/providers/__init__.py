"""ai_infra.providers — AI Provider 实现集合。

Phase 1 Provider 适配器：
- MockProvider：零网络确定性实现（Phase A）；
- OpenAIProvider / DeepSeekProvider / VolcProvider / AnthropicProvider：骨架实现，
  无真实网络调用，仅返回配置错误，真实 API 接入属于后续 Phase。

Provider 扩展约定：
- 所有 Provider 必须继承 ``AIProviderBase`` 基类；
- provider_id 全局唯一，与 entities.ProviderDescriptor 对应；
- **真实 API 接入时必须使用 api_key_ref 引用环境变量，严禁存储明文密钥**；
- Gateway / Router / Registry 无需修改即可自动加载新 Provider。
"""
from .base import AIProviderBase, ProviderError
from .mock import MOCK_PRICING, MockProvider
from .openai import OpenAIProvider
from .deepseek import DeepSeekProvider
from .volc import VolcProvider
from .anthropic import AnthropicProvider

__all__ = [
    "AIProviderBase",
    "ProviderError",
    "MockProvider",
    "OpenAIProvider",
    "DeepSeekProvider",
    "VolcProvider",
    "AnthropicProvider",
    "MOCK_PRICING",
]
