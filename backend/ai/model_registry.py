"""Model Registry — 内存型注册中心。

只管理 Model（具体模型）实体；Provider 由 ProviderRegistry 独立管理。
不使用任何数据库 / Redis / 外部存储。

注册约束：
- Model ID 全局唯一（重复注册抛 ModelAlreadyExistsError）；
- 注册前校验 Model.provider_id 对应 Provider 已存在
  （未链接 ProviderRegistry 时不做引用校验，孤儿 Model 仍被禁止于 link 场景）。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from .entities import Model
from .errors import (
    InvalidProviderReferenceError,
    ModelAlreadyExistsError,
    ModelNotFoundError,
)
from .provider_registry import ProviderRegistry


class ModelRegistry:
    """Model 内存注册中心。"""

    def __init__(self, provider_registry: Optional[ProviderRegistry] = None) -> None:
        self._models: Dict[str, Model] = {}
        self._provider_registry: Optional[ProviderRegistry] = provider_registry
        if provider_registry is not None:
            self._link()

    # ---------- 协作 ----------

    def link(self, provider_registry: ProviderRegistry) -> None:
        """绑定 ProviderRegistry：注册 Model 时校验 Provider 引用。"""
        self._provider_registry = provider_registry
        self._link()

    def _link(self) -> None:
        assert self._provider_registry is not None
        self._provider_registry._link_model_registry(self)

    # ---------- 增 / 查 / 删 ----------

    def register(self, model: Model) -> Model:
        """注册 Model。

        - ID 重复 → ModelAlreadyExistsError（禁止静默覆盖）
        - provider_id 不存在 → InvalidProviderReferenceError（禁止孤儿 Model）
        """
        if model.model_id in self._models:
            raise ModelAlreadyExistsError(model.model_id)
        if self._provider_registry is not None:
            if model.provider_id not in self._provider_registry:
                raise InvalidProviderReferenceError(model.provider_id, model.model_id)
        self._models[model.model_id] = model
        return model

    def get(self, model_id: str) -> Model:
        """按 ID 获取 Model；不存在时抛 ModelNotFoundError。"""
        try:
            return self._models[model_id]
        except KeyError:
            raise ModelNotFoundError(model_id) from None

    def list(self) -> List[Model]:
        """列出全部 Model（含 disabled），按注册顺序。"""
        return list(self._models.values())

    def remove(self, model_id: str) -> Model:
        """按 ID 移除 Model；不存在时抛 ModelNotFoundError。"""
        model = self.get(model_id)  # raises ModelNotFoundError
        del self._models[model_id]
        return model

    # ---------- 条件查询 ----------

    def find_enabled(self) -> List[Model]:
        """返回全部 enabled=true 的 Model。"""
        return [m for m in self._models.values() if m.enabled]

    def find_by_provider(self, provider_id: str) -> List[Model]:
        """返回挂载于指定 Provider 的全部 Model。"""
        return [m for m in self._models.values() if m.provider_id == provider_id]

    def find_by_capability(self, capability: str) -> List[Model]:
        """按能力标签查询 Model（仅存储 + 查询，不执行 capability）。"""
        return [m for m in self._models.values() if capability in m.capabilities]

    def __contains__(self, model_id: object) -> bool:
        return model_id in self._models

    def __len__(self) -> int:
        return len(self._models)
