"""Provider Adapter Runtime 包（TASK-005）。

组成：
- transport：HttpTransport 协议 + HttpxTransport 实现（唯一网络出口）
- secrets：SecretResolver 协议 + EnvSecretResolver（env: 引用唯一实现）
- openai_compat：OpenAICompatibleAdapter（第一个真实协议 Adapter）
- runtime：ProviderAdapterRuntime（统一执行层，Gateway 注入点）

边界：Adapter 不访问 Registry；分派只按 Provider.adapter（不按
provider_id）；Authorization header 只存在于 Transport 内部；
无自动 Retry、无 Streaming、无 Provider SDK。
"""
from .openai_compat import ADAPTER_DEFAULT_TIMEOUT_SECONDS, OpenAICompatibleAdapter
from .runtime import ProviderAdapterRuntime
from .secrets import EnvSecretResolver, SecretResolver
from .transport import HttpTransport, HttpxTransport, TransportResponse

__all__ = [
    "ProviderAdapterRuntime",
    "OpenAICompatibleAdapter",
    "ADAPTER_DEFAULT_TIMEOUT_SECONDS",
    "EnvSecretResolver",
    "SecretResolver",
    "HttpTransport",
    "HttpxTransport",
    "TransportResponse",
]
