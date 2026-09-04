"""AI Platform 基础设施层 — Provider Registry / Model Registry / Config Loader。

TASK-002 交付：AI Platform 的注册与配置基础（内存型，无数据库）。
后续（未实现）：AI Gateway / Model Router / Provider Adapter Runtime。

用法：
    from ai import load_all
    providers, models, routing = load_all()
"""
from .config_loader import (
    load_all,
    load_models,
    load_providers,
    load_routing,
    register_models,
    register_providers,
)
from .entities import AdapterType, Model, Provider, validate_secret_ref
from .errors import (
    InvalidConfigurationError,
    InvalidProviderReferenceError,
    InvalidSecretReferenceError,
    ModelAlreadyExistsError,
    ModelNotFoundError,
    ProviderAlreadyExistsError,
    ProviderHasModelsError,
    ProviderNotFoundError,
    RegistryError,
)
from .model_registry import ModelRegistry
from .provider_registry import ProviderRegistry

__all__ = [
    # entities
    "AdapterType", "Model", "Provider", "validate_secret_ref",
    # errors
    "RegistryError",
    "ProviderNotFoundError", "ProviderAlreadyExistsError", "ProviderHasModelsError",
    "ModelNotFoundError", "ModelAlreadyExistsError",
    "InvalidProviderReferenceError", "InvalidConfigurationError",
    "InvalidSecretReferenceError",
    # registries
    "ProviderRegistry", "ModelRegistry",
    # config loader
    "load_providers", "load_models", "load_routing", "load_all",
    "register_providers", "register_models",
]
