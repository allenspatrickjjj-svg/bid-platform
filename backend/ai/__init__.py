"""AI Platform 基础设施层 — Registry / Config Loader / AI Gateway（TASK-002/003）。

TASK-002：Provider Registry / Model Registry / Config Loader（内存型）。
TASK-003：AI Gateway 统一 AI 调用入口 Runtime（协议 + 边界 + 错误体系）。

未实现：Model Router / Provider Adapter Runtime / Agent / MCP /
External AI Execution / 真实模型调用。

用法：
    from ai import load_all, DefaultAIGateway, AIRequest, AIMessage
    providers, models, routing = load_all()
    gateway = DefaultAIGateway(providers, models)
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
    MESSAGE_ROLES,
    RESPONSE_FORMATS,
    AIRequest,
    AIResponse,
    AIMessage,
    AdapterType,
    Model,
    Provider,
    RequestContext,
    Usage,
    validate_secret_ref,
)
from .errors import (
    AIExecutionError,
    AIRequestTimeoutError,
    AdapterUnavailableError,
    CapabilityNotSupportedError,
    GatewayError,
    InvalidAIRequestError,
    InvalidConfigurationError,
    InvalidProviderReferenceError,
    InvalidSecretReferenceError,
    ModelAlreadyExistsError,
    ModelDisabledError,
    ModelNotFoundError,
    ModelResolutionError,
    ProviderAlreadyExistsError,
    ProviderDisabledError,
    ProviderHasModelsError,
    ProviderModelMismatchError,
    ProviderNotFoundError,
    ProviderResolutionError,
    RegistryError,
)
from .gateway import DEFAULT_TIMEOUT_SECONDS, AdapterRegistry, DefaultAIGateway
from .model_registry import ModelRegistry
from .protocols import AIGateway, ProviderAdapter
from .provider_registry import ProviderRegistry

__all__ = [
    # entities
    "MESSAGE_ROLES", "RESPONSE_FORMATS",
    "AIMessage", "AIRequest", "AIResponse", "RequestContext", "Usage",
    "AdapterType", "Model", "Provider", "validate_secret_ref",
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
    # registries
    "ProviderRegistry", "ModelRegistry",
    # config loader
    "load_providers", "load_models", "load_routing", "load_all",
    "register_providers", "register_models",
    # gateway (TASK-003)
    "DefaultAIGateway", "AdapterRegistry", "DEFAULT_TIMEOUT_SECONDS",
    "AIGateway", "ProviderAdapter",
]
