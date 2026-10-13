"""WAVE2 AI Gateway Foundation — Model Router（Phase 4）。

**静态路由**：task_type → (provider_id, model_id) 固定映射表，
不实现打分/权重/熔断等复杂算法（任务明确要求）。路由表可注入，
为后续「配置驱动路由」预留扩展点；未知 task_type **fail-closed**
（抛 RoutingError，绝不存在静默降级到某个默认模型的行为）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Tuple

from .entities import (
    CAPABILITY_ANALYSIS,
    CAPABILITY_GENERATION,
)
from .registry import ModelRegistry, RegistryError

# task_type → 所需能力（路由时校验目标模型必须具备该能力）。
TASK_CAPABILITY: Mapping[str, str] = {
    "bid_analysis": CAPABILITY_ANALYSIS,
    "solution_generation": CAPABILITY_GENERATION,
    "document_summary": CAPABILITY_ANALYSIS,
}


class RoutingError(ValueError):
    """路由失败（未知任务 / 目标缺失 / 能力不匹配）。fail-closed。"""

    error_code = "routing_error"


@dataclass(frozen=True)
class RouteDecision:
    """一次路由决策的结果（仅决策记录，不执行调用）。"""

    task_type: str
    capability: str
    provider_id: str
    model_id: str
    strategy: str = "static"


class ModelRouter:
    """静态 Model Router。

    默认路由表（mock 目标，随默认注册表交付）：:

        bid_analysis         -> mock / mock-analysis    (analysis)
        solution_generation  -> mock / mock-generation  (generation)
        document_summary     -> mock / mock-analysis    (analysis)

    ``routes`` 可注入（测试或未来配置源），键为 task_type，
    值为 ``(provider_id, model_id)``。
    """

    DEFAULT_ROUTES: Mapping[str, Tuple[str, str]] = {
        "bid_analysis": ("mock", "mock-analysis"),
        "solution_generation": ("mock", "mock-generation"),
        "document_summary": ("mock", "mock-analysis"),
    }

    def __init__(self, routes: Optional[Mapping[str, Tuple[str, str]]] = None) -> None:
        self._routes: Dict[str, Tuple[str, str]] = dict(routes or self.DEFAULT_ROUTES)
        for task_type, target in self._routes.items():
            if not task_type or not isinstance(target, tuple) or len(target) != 2:
                raise RoutingError(f"invalid route entry {task_type!r} -> {target!r}")

    def supported_task_types(self) -> Tuple[str, ...]:
        return tuple(sorted(self._routes))

    def route(self, task_type: str, registry: ModelRegistry) -> RouteDecision:
        """静态路由：task_type → 已注册且能力匹配的 (provider, model)。"""
        if not task_type or not task_type.strip():
            raise RoutingError("task_type must not be empty")
        try:
            provider_id, model_id = self._routes[task_type]
        except KeyError:
            raise RoutingError(
                f"unknown task_type {task_type!r}; "
                f"supported: {sorted(self._routes)}"
            ) from None
        try:
            model = registry.resolve_model(provider_id, model_id)
        except RegistryError as exc:
            raise RoutingError(
                f"routing target ({provider_id!r}, {model_id!r}) unusable: {exc}"
            ) from exc
        capability = TASK_CAPABILITY.get(task_type)
        if capability is not None and capability not in model.capabilities:
            raise RoutingError(
                f"model {model_id!r} lacks capability {capability!r} "
                f"required by task {task_type!r}"
            )
        return RouteDecision(
            task_type=task_type,
            capability=capability or "",
            provider_id=provider_id,
            model_id=model_id,
            strategy="static",
        )
