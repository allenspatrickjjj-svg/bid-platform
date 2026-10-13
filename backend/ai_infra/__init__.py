"""ai_infra — WAVE2 AI Gateway Foundation（Phase A 骨架）。

统一 AI 调用抽象：Provider 可扩展（generate / stream / health_check）+
静态 Model Router + 强制 ExecutionContext（Tenant Isolation）+
Token 记账。当前唯一 Provider 实现为 MockProvider（确定性、零网络）。

与 WAVE1 封版栈 ``backend/ai`` 平行存在、互不依赖、互不修改；
业务端点接线仅有 ``routers/ai_infra.py`` 两个只读基础设施端点
（GET /api/ai/health、GET /api/ai/models），不开放业务 AI 执行入口。
"""
from .accounting import TokenAccounting, TokenUsage
from .context import AIExecutionContext, ExecutionContextError
from .entities import (
    CAPABILITIES,
    CAPABILITY_ANALYSIS,
    CAPABILITY_EMBEDDING,
    CAPABILITY_GENERATION,
    AIInfraRequest,
    AIInfraResponse,
    ModelDescriptor,
    ProviderDescriptor,
)
from .gateway import AIGateway, GatewayError, build_default_gateway
from .protocols import AIProvider, ProviderHealth
from .registry import (
    ModelNotFoundError,
    ModelRegistry,
    ProviderNotFoundError,
    RegistryError,
    build_default_registry,
)
from .router import ModelRouter, RouteDecision, RoutingError
from .providers import AIProviderBase, MockProvider, ProviderError

__all__ = [
    # entities
    "CAPABILITIES", "CAPABILITY_ANALYSIS", "CAPABILITY_GENERATION", "CAPABILITY_EMBEDDING",
    "AIInfraRequest", "AIInfraResponse", "ModelDescriptor", "ProviderDescriptor",
    # context
    "AIExecutionContext", "ExecutionContextError",
    # accounting
    "TokenUsage", "TokenAccounting",
    # protocols / providers
    "AIProvider", "ProviderHealth", "AIProviderBase", "ProviderError", "MockProvider",
    # registry / router / gateway
    "ModelRegistry", "RegistryError", "ProviderNotFoundError", "ModelNotFoundError",
    "build_default_registry",
    "ModelRouter", "RouteDecision", "RoutingError",
    "AIGateway", "GatewayError", "build_default_gateway",
]
