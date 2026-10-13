"""Volc Engine (Doubao) Provider — 骨架实现，无真实API调用（Phase 1）。

设计约束：
- **零真实网络调用**：仅返回 ProviderUnavailable/NotConfigured 错误；
- **不暴露凭证**：api_key_ref 仅存储环境变量引用，本处不读取；
- **可扩展**：符合 AIProviderBase 接口，后续 Phase 接入真实 API。
"""
from __future__ import annotations

from typing import Iterator

from .base import AIProviderBase, ProviderError
from ..context import AIExecutionContext
from ..entities import AIInfraRequest, AIInfraResponse, ModelDescriptor
from ..protocols import ProviderHealth


class VolcProvider(AIProviderBase):
    """Volc Engine (Doubao) Provider 骨架 — provider_id = "volc"。"""

    provider_id = "volc"

    def generate(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> AIInfraResponse:
        """生成响应 — 骨架返回 NotConfigured 错误。"""
        raise ProviderError(
            "Volc Engine provider is not configured for this tenant or environment. "
            "Set VOLC_API_KEY / VOLC_API_BASE in environment variables to enable real API calls."
        ) from None

    def stream(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> Iterator[str]:
        """流式生成 — 骨架返回 NotConfigured 错误。"""
        raise ProviderError(
            "Volc Engine provider is not configured for this tenant or environment. "
            "Set VOLC_API_KEY / VOLC_API_BASE in environment variables to enable real API calls."
        ) from None

    def health_check(self) -> ProviderHealth:
        """健康检查 — 骨架返回 ProviderUnavailable。"""
        return ProviderHealth(
            provider_id=self.provider_id,
            healthy=False,
            detail="Volc Engine provider is not configured (no VOLC_API_KEY in environment).",
        )
