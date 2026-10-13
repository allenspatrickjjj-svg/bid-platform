"""AI Provider 抽象基类（ABC）— 协议层的可继承形态。

``AIProviderBase`` 与 ``protocols.AIProvider``（Protocol）语义一致：
ABC 便于实现方继承并获得编译期约束；Protocol 便于鸭子类型测试。
两者都只定义边界，不含任何网络/凭证逻辑。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterator

from ..context import AIExecutionContext
from ..entities import AIInfraRequest, AIInfraResponse, ModelDescriptor
from ..protocols import ProviderHealth


class ProviderError(RuntimeError):
    """Provider 执行失败（不泄露 prompt / 凭证）。"""

    error_code = "provider_error"


class AIProviderBase(ABC):
    """AI Provider 抽象基类：generate / stream / health_check。"""

    provider_id: str = ""

    @abstractmethod
    def generate(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> AIInfraResponse:
        """生成完整响应（非流式）。"""

    @abstractmethod
    def stream(
        self,
        request: AIInfraRequest,
        context: AIExecutionContext,
        model: ModelDescriptor,
    ) -> Iterator[str]:
        """流式生成：逐段 yield 内容片段。"""

    @abstractmethod
    def health_check(self) -> ProviderHealth:
        """健康检查：禁止触发真实网络调用（骨架约束）。"""

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """确定性 token 估算（mock 口径）：4 字符 ≈ 1 token。

        **不是真实 tokenizer**，仅用于 MockProvider 的稳定记账演示；
        真实 Provider 必须返回其自身的精确 usage。
        """
        if not text:
            return 0
        return max(1, (len(text) + 3) // 4)
