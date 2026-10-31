"""WAVE2 AI Gateway Foundation — Model Router（Phase 4 + C-5.5 链式路由）。

**静态路由**：task_type → (provider_id, model_id) 固定映射表，
不实现打分/权重/熔断等复杂算法（任务明确要求）。路由表可注入，
为后续「配置驱动路由」预留扩展点；未知 task_type **fail-closed**
（抛 RoutingError，绝不存在静默降级到某个默认模型的行为）。

**C-5.5 Fallback Chain（D-13 scope ①②）**：可注入 ``RoutingProfile``
（task_type → 有序候选链，primary 在前）。链存在时按序验证候选
（已注册 / enabled / 能力匹配，无效者逐个剔除），首个有效候选为
路由决策、其余为回退序列；链全无效 → RoutingError（fail-closed）。
无链的 task_type 维持静态单目标（**向后兼容**：``DEFAULT_ROUTES``
行为与既有断言不变）。
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Dict, List, Mapping, Optional, Tuple

from .entities import (
    CAPABILITY_ANALYSIS,
    CAPABILITY_GENERATION,
)
from .registry import ModelRegistry, RegistryError
from .routing_profile import Candidate, RoutingProfile

# task_type → 所需能力（路由时校验目标模型必须具备该能力）。
TASK_CAPABILITY: Mapping[str, str] = {
    "bid_analysis": CAPABILITY_ANALYSIS,
    "solution_generation": CAPABILITY_GENERATION,
    "document_summary": CAPABILITY_ANALYSIS,
}

# 路由策略标识（RouteDecision.strategy）：静态表 / 链式候选。
STRATEGY_STATIC = "static"
STRATEGY_FALLBACK_CHAIN = "fallback_chain"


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
    strategy: str = STRATEGY_STATIC


class ModelRouter:
    """Model Router：静态表 + 可选链式候选（C-5.5, D-13）。

    默认路由表（mock 目标，随默认注册表交付）::

        bid_analysis         -> mock / mock-analysis    (analysis)
        solution_generation  -> mock / mock-generation  (generation)
        document_summary     -> mock / mock-analysis    (analysis)

    ``routes`` 可注入（测试或未来配置源），键为 task_type，
    值为 ``(provider_id, model_id)``。``routing_profile`` 可注入
    ``RoutingProfile``：声明了链的 task_type 走链式决策（含回退
    候选序列），未声明的回退静态表。
    """

    DEFAULT_ROUTES: Mapping[str, Tuple[str, str]] = {
        "bid_analysis": ("mock", "mock-analysis"),
        "solution_generation": ("mock", "mock-generation"),
        "document_summary": ("mock", "mock-analysis"),
    }

    def __init__(
        self,
        routes: Optional[Mapping[str, Tuple[str, str]]] = None,
        routing_profile: Optional[RoutingProfile] = None,
    ) -> None:
        self._routes: Dict[str, Tuple[str, str]] = dict(routes or self.DEFAULT_ROUTES)
        for task_type, target in self._routes.items():
            if not task_type or not isinstance(target, tuple) or len(target) != 2:
                raise RoutingError(f"invalid route entry {task_type!r} -> {target!r}")
        self._routing_profile: Optional[RoutingProfile] = routing_profile

    @property
    def routing_profile(self) -> Optional[RoutingProfile]:
        """当前链式配置（无则 None）。"""
        return self._routing_profile

    @property
    def static_routes(self) -> Mapping[str, Tuple[str, str]]:
        """静态路由表只读视图（供 /api/ai/routing 只读端点观测）。"""
        return MappingProxyType(dict(self._routes))

    def supported_task_types(self) -> Tuple[str, ...]:
        """可路由 task_type（静态表 ∪ 链声明，排序去重）。"""
        types = set(self._routes)
        if self._routing_profile is not None:
            types.update(self._routing_profile.supported_task_types())
        return tuple(sorted(types))

    def route(self, task_type: str, registry: ModelRegistry) -> RouteDecision:
        """路由决策：task_type → 已注册且能力匹配的 (provider, model)。

        链模式（profile 声明了该 task_type）= 首个**有效**候选
        （primary 失效时顺移到链上下一个）；静态模式 = 固定目标。
        """
        return self.candidates(task_type, registry)[0]

    def candidates(
        self,
        task_type: str,
        registry: ModelRegistry,
    ) -> Tuple[RouteDecision, ...]:
        """有序有效候选序列（C-5.5 failover 循环的决策输入）。

        - 链模式：profile 链按序验证，无效候选（未注册 / 停用 /
          能力不匹配）剔除；**全无效 → RoutingError**（fail-closed）；
        - 静态模式：单元素元组（原 ``route()`` 语义，无效目标直接
          抛 RoutingError，消息与 Phase 4 一致）。

        返回非空元组；Gateway 依次尝试，全链耗尽由 Gateway 报错。
        """
        if not task_type or not task_type.strip():
            raise RoutingError("task_type must not be empty")

        chain: Optional[Tuple[Candidate, ...]] = None
        if self._routing_profile is not None:
            chain = self._routing_profile.chain_for(task_type)

        if chain is not None:
            decisions: List[RouteDecision] = []
            dropped: List[Candidate] = []
            for provider_id, model_id in chain:
                decision = self._decide(
                    task_type, provider_id, model_id, registry,
                    strategy=STRATEGY_FALLBACK_CHAIN, drop_invalid=True,
                )
                if decision is None:
                    dropped.append((provider_id, model_id))
                    continue
                decisions.append(decision)
            if not decisions:
                raise RoutingError(
                    f"no usable candidate in routing profile chain for task "
                    f"{task_type!r}; dropped: {dropped}"
                )
            return tuple(decisions)

        # 静态单目标（向后兼容：Phase 4 语义逐字保持）
        try:
            provider_id, model_id = self._routes[task_type]
        except KeyError:
            raise RoutingError(
                f"unknown task_type {task_type!r}; "
                f"supported: {sorted(self._routes)}"
            ) from None
        decision = self._decide(
            task_type, provider_id, model_id, registry,
            strategy=STRATEGY_STATIC, drop_invalid=False,
        )
        return (decision,)

    # ---- 内部 ----

    def _decide(
        self,
        task_type: str,
        provider_id: str,
        model_id: str,
        registry: ModelRegistry,
        *,
        strategy: str,
        drop_invalid: bool,
    ) -> Optional[RouteDecision]:
        """验证并构造单个候选决策。

        ``drop_invalid=True``（链模式）：无效候选返回 None（调用方
        剔除后继续链）；``False``（静态模式）：直接抛 RoutingError
        （Phase 4 消息逐字保持）。
        """
        try:
            model = registry.resolve_model(provider_id, model_id)
        except RegistryError as exc:
            if drop_invalid:
                return None
            raise RoutingError(
                f"routing target ({provider_id!r}, {model_id!r}) unusable: {exc}"
            ) from exc
        capability = TASK_CAPABILITY.get(task_type)
        if capability is not None and capability not in model.capabilities:
            if drop_invalid:
                return None
            raise RoutingError(
                f"model {model_id!r} lacks capability {capability!r} "
                f"required by task {task_type!r}"
            )
        return RouteDecision(
            task_type=task_type,
            capability=capability or "",
            provider_id=provider_id,
            model_id=model_id,
            strategy=strategy,
        )
