"""MockProvider — 确定性、零网络的 AI Provider 实现（WAVE2-A 唯一实现）。

设计约束：
- **零网络**：不发起任何 HTTP/TCP 连接（测试可在离线环境运行）；
- **确定性**：同一 (request, context, model) 永远产生同一内容与同一
  token 计数（内容含输入摘要的 sha1 前缀，不含原文）；
- **禁泄露**：响应内容只含任务类型 / 模型 / 摘要前缀 / 长度统计，
  **绝不复读 prompt 原文**（日志与响应双重安全）；
- **mock 计价**：静态价格表按 model_id 给出每 1K token 单价（CNY），
  estimated_cost 由此确定性计算。
"""
from __future__ import annotations

import hashlib
from typing import Iterator, Mapping, Tuple

from ..context import AIExecutionContext
from ..entities import (
    AIInfraRequest,
    AIInfraResponse,
    ModelDescriptor,
)
from ..protocols import ProviderHealth
from .base import AIProviderBase

# 静态 mock 价格表：model_id -> (input_cost_per_1k, output_cost_per_1k)，单位 CNY。
# 与 entities.ModelDescriptor 的计价字段保持一致口径（1K tokens）。
MOCK_PRICING: Mapping[str, Tuple[float, float]] = {
    "mock-analysis": (0.001, 0.002),
    "mock-generation": (0.002, 0.004),
    "mock-embedding": (0.0005, 0.0),
}

_STREAM_CHUNK = 24  # stream() 分段长度（字符）


class MockProvider(AIProviderBase):
    """确定性 Mock Provider：provider_id = "mock"。"""

    provider_id = "mock"

    # ---- AIProvider 边界 ----

    def generate(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> AIInfraResponse:
        content = self._render(request, context, model)
        usage = self._usage(request, context, model, content)
        return AIInfraResponse(
            content=content,
            provider_id=self.provider_id,
            model_id=model.model_id,
            finish_reason="stop",
            usage=usage,
        )

    def stream(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> Iterator[str]:
        content = self._render(request, context, model)
        for start in range(0, len(content), _STREAM_CHUNK):
            yield content[start:start + _STREAM_CHUNK]

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            provider_id=self.provider_id,
            healthy=True,
            detail="deterministic mock provider; no network, no credentials",
        )

    # ---- 内部：确定性渲染 / 记账 ----

    def _render(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> str:
        digest = hashlib.sha1(request.input_text.encode("utf-8")).hexdigest()[:12]
        return (
            f"[mock:{model.model_id}] task={request.task_type} "
            f"tenant={context.tenant_id} digest={digest} "
            f"input_chars={len(request.input_text)}"
        )

    def _usage(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
        content: str,
    ):
        from ..accounting import TokenUsage

        input_text = (request.system_prompt or "") + request.input_text
        input_tokens = self.estimate_tokens(input_text)
        output_tokens = self.estimate_tokens(content)
        in_price, out_price = MOCK_PRICING.get(model.model_id, (0.0, 0.0))
        estimated_cost = round(
            input_tokens / 1000.0 * in_price + output_tokens / 1000.0 * out_price, 6
        )
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            provider_id=self.provider_id,
            model_id=model.model_id,
            execution_id=context.request_id,
            estimated_cost=estimated_cost,
            tenant_id=context.tenant_id,
        )
