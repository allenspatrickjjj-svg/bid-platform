"""Provider Registry — 内存型注册中心。

只管理 Provider（模型服务方）实体；Model 由 ModelRegistry 独立管理。
不使用任何数据库 / Redis / 外部存储。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Union

from .entities import AdapterType, Provider
from .errors import (
    ProviderAlreadyExistsError,
    ProviderHasModelsError,
    ProviderNotFoundError,
)


class ProviderRegistry:
    """Provider 内存注册中心。

    与 ModelRegistry 通过可选的双向引用协作：
    - ModelRegistry.register 校验 Model.provider_id 已在本 Registry 注册；
    - 本 Registry.remove 校验 Provider 未被任何 Model 引用。
    """

    def __init__(self) -> None:
        self._providers: Dict[str, Provider] = {}
        # 删除保护用的反向引用（由 ModelRegistry.link 注入，避免循环构造）
        self._model_registry: Optional["ModelRegistry"] = None  # noqa: F821

    # ---------- 内部协作 ----------

    def _link_model_registry(self, model_registry: "ModelRegistry") -> None:  # noqa: F821
        """由 ModelRegistry.link() 注入，仅用于删除保护查询。"""
        self._model_registry = model_registry

    # ---------- 增 / 查 / 删 ----------

    def register(self, provider: Provider) -> Provider:
        """注册 Provider；ID 重复时抛 ProviderAlreadyExistsError（禁止静默覆盖）。"""
        if provider.provider_id in self._providers:
            raise ProviderAlreadyExistsError(provider.provider_id)
        self._providers[provider.provider_id] = provider
        return provider

    def get(self, provider_id: str) -> Provider:
        """按 ID 获取 Provider；不存在时抛 ProviderNotFoundError。"""
        try:
            return self._providers[provider_id]
        except KeyError:
            raise ProviderNotFoundError(provider_id) from None

    def list(self) -> List[Provider]:
        """列出全部 Provider（含 disabled），按注册顺序。"""
        return list(self._providers.values())

    def remove(self, provider_id: str) -> Provider:
        """移除 Provider。

        - 不存在 → ProviderNotFoundError
        - 仍被 Model 引用 → ProviderHasModelsError（禁止产生孤儿 Model）
        """
        provider = self.get(provider_id)  # raises ProviderNotFoundError
        if self._model_registry is not None:
            referencing = [
                m.model_id
                for m in self._model_registry.find_by_provider(provider_id)
            ]
            if referencing:
                raise ProviderHasModelsError(provider_id, referencing)
        del self._providers[provider_id]
        return provider

    # ---------- 条件查询 ----------

    def get_enabled(self) -> List[Provider]:
        """返回全部 enabled=true 的 Provider。"""
        return [p for p in self._providers.values() if p.enabled]

    def find_by_adapter(self, adapter: Union[AdapterType, str]) -> List[Provider]:
        """按 adapter 类型查询 Provider。"""
        if isinstance(adapter, str):
            adapter = AdapterType.from_str(adapter)
        return [p for p in self._providers.values() if p.adapter is adapter]

    def __contains__(self, provider_id: object) -> bool:
        return provider_id in self._providers

    def __len__(self) -> int:
        return len(self._providers)
