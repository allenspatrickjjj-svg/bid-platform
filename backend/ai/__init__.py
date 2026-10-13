"""AI Platform 基础设施层 — Registry / Config Loader / Gateway / Router / Adapter Runtime。

TASK-002：Provider Registry / Model Registry / Config Loader（内存型）。
TASK-003：AI Gateway 统一 AI 调用入口 Runtime（协议 + 边界 + 错误体系）。
TASK-004：Model Router（只决策不执行：过滤 → 确定性排序 → 决策 + fallback 链）。
TASK-005：Provider Adapter Runtime（SecretResolver + HttpTransport +
OpenAI-Compatible Adapter + Runtime 执行层）。

未实现：其余协议 Adapter（anthropic/gemini/...）/ Agent / MCP /
External AI Execution / 真实业务 AI 迁移 / fallback 执行 / Retry / Streaming。

用法：
    from ai import load_all, DefaultAIGateway, DefaultModelRouter
    from ai.adapters import ProviderAdapterRuntime, OpenAICompatibleAdapter
    from ai import AIRequest, AIMessage, RoutingRequest

    providers, models, routing = load_all()
    runtime = ProviderAdapterRuntime()
    runtime.register("openai_compat", OpenAICompatibleAdapter(
        HttpxTransport(), EnvSecretResolver()))
    gateway = DefaultAIGateway(providers, models, runtime)
    router = DefaultModelRouter(providers, models, routing)
"""
from .config_loader import (
    load_all,
    load_models,
    load_providers,
    load_routing,
    register_models,
    register_providers,
)
from .entities import (
    COST_TIERS,
    DEGRADED_STRATEGIES,
    EXECUTION_MODES,
    LATENCY_TIERS,
    MESSAGE_ROLES,
    QUALITY_TIERS,
    RESPONSE_FORMATS,
    ROUTING_STRATEGIES,
    UNRANKED_POLICY_RANK,
    AIRequest,
    AIResponse,
    AIMessage,
    AdapterType,
    FallbackTarget,
    Model,
    Provider,
    RequestContext,
    RoutingCandidate,
    RoutingDecision,
    RoutingPolicy,
    RoutingRequest,
    Usage,
    parse_model_ref,
    validate_secret_ref,
)
from .errors import (
    AdapterAuthenticationError,
    AdapterConfigurationError,
    AdapterRequestError,
    AdapterRuntimeError,
    AdapterUnavailableError,
    AIExecutionError,
    AIRequestTimeoutError,
    CapabilityNotSupportedError,
    GatewayError,
    InvalidAIRequestError,
    InvalidConfigurationError,
    InvalidProviderReferenceError,
    InvalidRoutingRequestError,
    InvalidSecretReferenceError,
    ModelAlreadyExistsError,
    ModelDisabledError,
    ModelNotFoundError,
    ModelResolutionError,
    NoRouteAvailableError,
    ProviderAlreadyExistsError,
    ProviderDisabledError,
    ProviderHasModelsError,
    ProviderModelMismatchError,
    ProviderNotFoundError,
    ProviderResolutionError,
    ProviderResponseError,
    ProviderUnavailableError,
    RateLimitError,
    RegistryError,
    RouterError,
    RoutingConfigurationError,
    SecretResolutionError,
    TransportError,
)
from .gateway import DEFAULT_TIMEOUT_SECONDS, AdapterRegistry, DefaultAIGateway
from .model_registry import ModelRegistry
from .protocols import AIGateway, ModelRouter, ProviderAdapter
from .provider_registry import ProviderRegistry
from .provider_resolver import ProviderResolver, ResolvedProvider, ResolverChannel, ProviderFallbackPolicy
from .gateway_executor import GatewayProviderExecutor, ExecutionResult, ExecutionMode
from .provider_fallback import FallbackPolicy, FallbackExecutor, FallbackStatus, FallbackExecutionResult
from .provider_health import (
    ProviderHealthMonitor,
    HealthCheckResult,
    ProviderHealthStatus,
    ProviderHealthMetrics,
)
from .provider_usage import (
    ProviderUsageTracker,
    ProviderUsageRecord,
    ProviderUsageSummary,
    UsageEventType,
)
from .router import DefaultModelRouter
from .adapters import (
    ADAPTER_DEFAULT_TIMEOUT_SECONDS,
    EnvSecretResolver,
    HttpTransport,
    HttpxTransport,
    OpenAICompatibleAdapter,
    ProviderAdapterRuntime,
    SecretResolver,
    TransportResponse,
)
from .service import (
    AIService,
    AIServiceError,
    AIServiceUnavailableError,
    build_default_service,
    get_service,
    reset_service,
)
from .agent import (
    AgentCapability,
    AgentDefinition,
    AgentExecutionContext,
    AgentRegistry,
    AgentRuntime,
    AgentAlreadyExistsError,
    AgentNotFoundError,
    AgentCapabilityNotSupportedError,
    AgentRuntimeError,
    AgentToolDefinition,
    AgentToolExecutionContext,
    AgentToolRegistry,
    AgentToolRisk,
    AgentToolError,
    AgentToolDefinitionError,
    AgentToolAlreadyExistsError,
    AgentToolNotFoundError,
    AgentToolNotAllowedError,
    AgentToolAuthenticationError,
    AgentToolAuthorizationError,
    AgentToolScopeError,
    AgentToolConfirmationRequiredError,
    AgentToolInputValidationError,
    AgentToolExecutionError,
)
from .context import (
    ContextPackage,
    TenantContext,
    ProjectContext,
    TenderContext,
    ScoreContext,
    StrategyContext,
    ProductContext,
    KnowledgeContext,
    ContextRuntime,
    ContextMissingError,
    ContextRuntimeError,
)

__all__ = [
    # entities
    "MESSAGE_ROLES", "RESPONSE_FORMATS",
    "AIMessage", "AIRequest", "AIResponse", "RequestContext", "Usage",
    "AdapterType", "Model", "Provider", "validate_secret_ref",
    "RoutingRequest", "RoutingDecision", "RoutingCandidate", "RoutingPolicy",
    "FallbackTarget", "parse_model_ref",
    "QUALITY_TIERS", "LATENCY_TIERS", "COST_TIERS",
    "EXECUTION_MODES", "DEGRADED_STRATEGIES", "ROUTING_STRATEGIES",
    "UNRANKED_POLICY_RANK",
    # errors
    "RegistryError",
    "ProviderNotFoundError", "ProviderAlreadyExistsError", "ProviderHasModelsError",
    "ModelNotFoundError", "ModelAlreadyExistsError",
    "InvalidProviderReferenceError", "InvalidConfigurationError",
    "InvalidSecretReferenceError",
    "GatewayError", "InvalidAIRequestError",
    "ProviderResolutionError", "ModelResolutionError",
    "ProviderModelMismatchError", "ProviderDisabledError", "ModelDisabledError",
    "CapabilityNotSupportedError", "AdapterUnavailableError",
    "AIExecutionError", "AIRequestTimeoutError",
    "RouterError", "InvalidRoutingRequestError", "NoRouteAvailableError",
    "RoutingConfigurationError",
    "AdapterRuntimeError", "SecretResolutionError", "AdapterConfigurationError",
    "TransportError", "AdapterRequestError", "AdapterAuthenticationError",
    "RateLimitError", "ProviderUnavailableError", "ProviderResponseError",
    # registries
    "ProviderRegistry", "ModelRegistry",
    # config loader
    "load_providers", "load_models", "load_routing", "load_all",
    "register_providers", "register_models",
    # gateway (TASK-003)
    "DefaultAIGateway", "AdapterRegistry", "DEFAULT_TIMEOUT_SECONDS",
    "AIGateway", "ProviderAdapter",
    # router (TASK-004)
    "DefaultModelRouter", "ModelRouter",
    # adapter runtime (TASK-005)
    "ProviderAdapterRuntime", "OpenAICompatibleAdapter",
    "ADAPTER_DEFAULT_TIMEOUT_SECONDS",
    "EnvSecretResolver", "SecretResolver",
    "HttpTransport", "HttpxTransport", "TransportResponse",
    # business ai service (TASK-006)
    "AIService", "AIServiceError", "AIServiceUnavailableError",
    "build_default_service", "get_service", "reset_service",
    # agent runtime (TASK-009)
    "AgentCapability", "AgentDefinition", "AgentExecutionContext",
    "AgentRegistry", "AgentRuntime",
    "AgentAlreadyExistsError", "AgentNotFoundError",
    "AgentCapabilityNotSupportedError", "AgentRuntimeError",
    "AgentToolDefinition", "AgentToolExecutionContext", "AgentToolRegistry",
    "AgentToolRisk", "AgentToolError", "AgentToolDefinitionError",
    "AgentToolAlreadyExistsError", "AgentToolNotFoundError",
    "AgentToolNotAllowedError", "AgentToolAuthenticationError",
    "AgentToolAuthorizationError", "AgentToolScopeError",
    "AgentToolConfirmationRequiredError", "AgentToolInputValidationError",
    "AgentToolExecutionError",
    # context runtime (TASK-010)
    "ContextPackage", "TenantContext", "ProjectContext", "TenderContext",
    "ScoreContext", "StrategyContext", "ProductContext", "KnowledgeContext",
    "ContextRuntime", "ContextMissingError", "ContextRuntimeError",
    # W2-A02: Gateway Provider Integration (新增 W2-A02 组件)
    "ProviderResolver", "ResolvedProvider", "ResolverChannel", "ProviderFallbackPolicy",
    "GatewayProviderExecutor", "ExecutionResult", "ExecutionMode",
    "FallbackPolicy", "FallbackExecutor", "FallbackStatus", "FallbackExecutionResult",
    "ProviderHealthMonitor", "HealthCheckResult", "ProviderHealthStatus", "ProviderHealthMetrics",
    "ProviderUsageTracker", "ProviderUsageRecord", "ProviderUsageSummary", "UsageEventType",
]
