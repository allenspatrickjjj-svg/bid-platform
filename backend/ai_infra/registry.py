"""WAVE2 AI Gateway Foundation — Model Registry（Phase 3）。

职责：provider / model 元数据的注册与查询，按能力
（analysis / generation / embedding）检索。**只做登记与查找**，
不做路由决策（属 ModelRouter）、不做调用（属 Gateway/Provider）。

默认登记表仅含 mock 三元组；真实 provider/model 元数据接入属于
后续 Phase（届时可来自 packages/config 或数据库）。
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

from .entities import (
    CAPABILITIES,
    CAPABILITY_ANALYSIS,
    CAPABILITY_EMBEDDING,
    CAPABILITY_GENERATION,
    ModelDescriptor,
    ProviderDescriptor,
)


class RegistryError(ValueError):
    """注册表校验/查找失败。"""

    error_code = "registry_error"


class ProviderNotFoundError(RegistryError):
    error_code = "provider_not_registered"


class ModelNotFoundError(RegistryError):
    error_code = "model_not_registered"


class ModelRegistry:
    """Provider / Model 注册表（内存）。"""

    def __init__(self) -> None:
        self._providers: Dict[str, ProviderDescriptor] = {}
        self._models: Dict[str, ModelDescriptor] = {}

    # ---- 注册 ----

    def register_provider(self, descriptor: ProviderDescriptor) -> None:
        if descriptor.provider_id in self._providers:
            raise RegistryError(f"provider {descriptor.provider_id!r} already registered")
        self._providers[descriptor.provider_id] = descriptor

    def register_model(self, descriptor: ModelDescriptor) -> None:
        if descriptor.model_id in self._models:
            raise RegistryError(f"model {descriptor.model_id!r} already registered")
        if descriptor.provider_id not in self._providers:
            raise ProviderNotFoundError(
                f"model {descriptor.model_id!r} references unregistered "
                f"provider {descriptor.provider_id!r}"
            )
        self._models[descriptor.model_id] = descriptor

    # ---- 查询 ----

    def get_provider(self, provider_id: str) -> ProviderDescriptor:
        try:
            return self._providers[provider_id]
        except KeyError:
            raise ProviderNotFoundError(f"provider {provider_id!r} not registered") from None

    def get_model(self, model_id: str) -> ModelDescriptor:
        try:
            return self._models[model_id]
        except KeyError:
            raise ModelNotFoundError(f"model {model_id!r} not registered") from None

    def has_provider(self, provider_id: str) -> bool:
        return provider_id in self._providers

    def has_model(self, model_id: str) -> bool:
        return model_id in self._models

    def list_providers(self, *, enabled_only: bool = True) -> Tuple[ProviderDescriptor, ...]:
        items = sorted(self._providers.values(), key=lambda p: p.provider_id)
        if enabled_only:
            items = [p for p in items if p.enabled]
        return tuple(items)

    def list_models(
        self,
        *,
        capability: Optional[str] = None,
        provider_id: Optional[str] = None,
        enabled_only: bool = True,
    ) -> Tuple[ModelDescriptor, ...]:
        if capability is not None and capability not in CAPABILITIES:
            raise RegistryError(
                f"unknown capability {capability!r}; expected one of {list(CAPABILITIES)}"
            )
        items = sorted(self._models.values(), key=lambda m: m.model_id)
        if enabled_only:
            items = [m for m in items if m.enabled]
        if capability is not None:
            items = [m for m in items if capability in m.capabilities]
        if provider_id is not None:
            items = [m for m in items if m.provider_id == provider_id]
        return tuple(items)

    def resolve_model(self, provider_id: str, model_id: str) -> ModelDescriptor:
        """解析 (provider, model) 目标：必须已注册、provider 匹配且均 enabled。"""
        provider = self.get_provider(provider_id)
        if not provider.enabled:
            raise ProviderNotFoundError(f"provider {provider_id!r} is disabled")
        model = self.get_model(model_id)
        if model.provider_id != provider_id:
            raise RegistryError(
                f"model {model_id!r} belongs to provider {model.provider_id!r}, "
                f"not {provider_id!r}"
            )
        if not model.enabled:
            raise ModelNotFoundError(f"model {model_id!r} is disabled")
        return model


def build_default_registry() -> ModelRegistry:
    """默认注册表：mock provider + analysis / generation / embedding 三个模型。"""
    registry = ModelRegistry()
    registry.register_provider(
        ProviderDescriptor(
            provider_id="mock",
            display_name="Mock Provider (deterministic, offline)",
            adapter="mock",
            enabled=True,
            metadata={"network": "none", "credentials": "none"},
        )
    )
    registry.register_model(ModelDescriptor(
        model_id="mock-analysis",
        provider_id="mock",
        display_name="Mock Analysis Model",
        capabilities=(CAPABILITY_ANALYSIS,),
        enabled=True,
        input_cost_per_1k=0.001,
        output_cost_per_1k=0.002,
    ))
    registry.register_model(ModelDescriptor(
        model_id="mock-generation",
        provider_id="mock",
        display_name="Mock Generation Model",
        capabilities=(CAPABILITY_GENERATION,),
        enabled=True,
        input_cost_per_1k=0.002,
        output_cost_per_1k=0.004,
    ))
    registry.register_model(ModelDescriptor(
        model_id="mock-embedding",
        provider_id="mock",
        display_name="Mock Embedding Model",
        capabilities=(CAPABILITY_EMBEDDING,),
        enabled=True,
        input_cost_per_1k=0.0005,
        output_cost_per_1k=0.0,
    ))
    return registry
