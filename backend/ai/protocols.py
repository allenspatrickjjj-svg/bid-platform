"""Runtime 协议层 — AIGateway 与 ProviderAdapter 边界（TASK-003）。

只定义接口（Protocol），不实现任何真实 Provider Adapter。
上层（未来 Service / Agent / CLI / Worker）只依赖 AIGateway 接口，
不依赖具体 Provider 实现。

依赖方向（禁止循环）：
    entities ← registries ← gateway → protocols → entities
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from .entities import AIRequest, AIResponse, Model, Provider, RequestContext


@runtime_checkable
class ProviderAdapter(Protocol):
    """Provider Adapter 统一边界（仅接口，TASK-003 不实现真实 Adapter）。

    实现方接收 Gateway 已解析的 provider / model 实体与请求上下文，
    返回统一 AIResponse。真实实现（openai_compat / anthropic / ...）
    属于后续 TASK；测试可注册 Fake Adapter 验证链路。
    """

    def generate(
        self,
        request: AIRequest,
        context: RequestContext,
        provider: Provider,
        model: Model,
    ) -> AIResponse:
        ...  # pragma: no cover


@runtime_checkable
class AIGateway(Protocol):
    """AI Gateway 统一入口接口。

    职责：校验 → 解析 → 边界控制 → 统一响应。
    不做模型选择（属 Model Router）、不含业务逻辑（Business Agnostic）。
    """

    def generate(self, request: AIRequest) -> AIResponse:
        ...  # pragma: no cover
