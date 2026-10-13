"""WAVE2 AI Gateway Foundation — 协议层（Phase 2）。

只定义接口，不含任何真实 Provider 实现。上层（Gateway / API / 未来
Service / Agent）只依赖 ``AIProvider`` 协议，不依赖具体 Provider 类。

与 WAVE1 封版 ``backend/ai/protocols.py``（ProviderAdapter /
AIGateway.generate / ModelRouter.route）平行：本骨架的 Provider 边界为
``generate() / stream() / health_check()``，Gateway 入口为 ``execute()``。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Protocol, runtime_checkable

from .context import AIExecutionContext
from .entities import AIInfraRequest, AIInfraResponse, ModelDescriptor


@dataclass(frozen=True)
class ProviderHealth:
    """Provider 健康状态（基础设施端点 /api/ai/health 消费）。"""

    provider_id: str
    healthy: bool
    detail: str = ""


@runtime_checkable
class AIProvider(Protocol):
    """AI Provider 统一边界（Phase 2）。

    实现方接收 Gateway 已解析的模型描述符与执行上下文，返回统一
    ``AIInfraResponse``。真实 Provider（openai_compat / anthropic /
    gemini / deepseek / doubao / workbuddy ...）属于后续 Phase；
    当前唯一实现为 ``providers.mock.MockProvider``（零网络）。

    ``generate`` 与 ``stream`` 必须对同一 (request, context, model)
    产生一致的内容口径（mock 实现即如此），便于测试与审计。
    """

    def generate(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> AIInfraResponse:
        ...  # pragma: no cover

    def stream(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> Iterator[str]:
        ...  # pragma: no cover

    def health_check(self) -> ProviderHealth:
        ...  # pragma: no cover
