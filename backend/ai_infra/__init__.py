"""ai_infra — WAVE2 AI Gateway Foundation（Phase A 骨架 + C-5.4 预算）。

统一 AI 调用抽象：Provider 可扩展（generate / stream / health_check）+
静态 Model Router + 强制 ExecutionContext（Tenant Isolation）+
Token 记账。当前唯一 Provider 实现为 MockProvider（确定性、零网络）。

C-5.4（D-12）新增 ``budget``：租户月度 Token 预算（配置 + 日历月
窗口用量派生 + Gateway 执行前预算闸，fail closed）。

C-5.5（D-13）新增 ``routing_profile``：task_type → 有序候选链
（RoutingProfile，结构校验 fail-closed）+ ModelRouter 链式决策
（``candidates()`` 有序有效候选；无效候选剔除；全无效 fail-closed）
+ ProviderError 显式 retryable 分类（Gateway 回退判定唯一依据）。
链式回退循环在 Gateway（分片二）。

与 WAVE1 封版栈 ``backend/ai`` 平行存在、互不依赖、互不修改；
业务端点接线仅有 ``routers/ai_infra.py`` 两个只读基础设施端点
（GET /api/ai/health、GET /api/ai/models），不开放业务 AI 执行入口。
"""
from .accounting import TokenAccounting, TokenUsage
from .budget import (
    BudgetCheckError,
    BudgetError,
    BudgetExceededError,
    BudgetInputError,
    TenantBudgetService,
    month_window,
)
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
from .routing_profile import RoutingProfile, RoutingProfileError
from .providers import AIProviderBase, MockProvider, ProviderError

__all__ = [
    # entities
    "CAPABILITIES", "CAPABILITY_ANALYSIS", "CAPABILITY_GENERATION", "CAPABILITY_EMBEDDING",
    "AIInfraRequest", "AIInfraResponse", "ModelDescriptor", "ProviderDescriptor",
    # context
    "AIExecutionContext", "ExecutionContextError",
    # accounting
    "TokenUsage", "TokenAccounting",
    # budget（C-5.4, D-12）
    "BudgetError", "BudgetInputError", "BudgetExceededError", "BudgetCheckError",
    "TenantBudgetService", "month_window",
    # protocols / providers
    "AIProvider", "ProviderHealth", "AIProviderBase", "ProviderError", "MockProvider",
    # registry / router / gateway
    "ModelRegistry", "RegistryError", "ProviderNotFoundError", "ModelNotFoundError",
    "build_default_registry",
    "ModelRouter", "RouteDecision", "RoutingError",
    # routing profile（C-5.5, D-13）
    "RoutingProfile", "RoutingProfileError",
    "AIGateway", "GatewayError", "build_default_gateway",
]
