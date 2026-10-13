"""WAVE2 AI Gateway Foundation — 实体定义（ai_infra 骨架）。

本包是 WAVE2-A 的新基础设施骨架，与 WAVE1 封版栈 ``backend/ai``
（entities / protocols / gateway / router / registries ...）**平行存在、互不依赖**：
- WAVE1 栈已 SEALED（HEAD cf7f49f9），本任务禁止修改；
- 本包只提供统一 AI 调用抽象的骨架（Provider 可扩展 + 静态 Router + 记账），
  当前唯一实现是 MockProvider（确定性、零网络）。

命名刻意与 WAVE1 区分（AIInfraRequest / AIInfraResponse 而非 AIRequest /
AIResponse），避免阅读混淆；两者互不 import。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Mapping, Optional, Tuple

if TYPE_CHECKING:  # 避免运行时循环依赖（accounting 不依赖本模块）
    from .accounting import TokenUsage

# 能力分类（Phase 3）：Model Registry 仅按此三类查询。
CAPABILITY_ANALYSIS = "analysis"
CAPABILITY_GENERATION = "generation"
CAPABILITY_EMBEDDING = "embedding"
CAPABILITIES: Tuple[str, ...] = (
    CAPABILITY_ANALYSIS,
    CAPABILITY_GENERATION,
    CAPABILITY_EMBEDDING,
)


@dataclass(frozen=True)
class ProviderDescriptor:
    """Provider（模型服务方）描述符 — 注册表元数据，不含任何凭证。

    与 WAVE1 ``ai.entities.Provider`` 的关键差异：本骨架**不保存**
    api_key / base_url 等连接信息（真实 Provider 接入属于后续 Phase），
    因此不存在明文密钥落盘点。
    """

    provider_id: str
    display_name: str
    adapter: str = "mock"  # 仅作说明性标签，不参与分派
    enabled: bool = True
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.provider_id or not self.provider_id.strip():
            raise ValueError("ProviderDescriptor.provider_id must not be empty")
        if not self.display_name or not self.display_name.strip():
            raise ValueError("ProviderDescriptor.display_name must not be empty")


@dataclass(frozen=True)
class ModelDescriptor:
    """Model（具体模型）描述符 — 注册表元数据 + mock 计价表。

    ``input_cost_per_1k`` / ``output_cost_per_1k`` 为按 1K token 计费的
    单价（CNY），仅用于 MockProvider 的确定性 estimated_cost 演示；
    真实计价以 Provider 账单为准（后续 Phase）。
    """

    model_id: str
    provider_id: str
    display_name: str
    capabilities: Tuple[str, ...] = ()
    enabled: bool = True
    input_cost_per_1k: Optional[float] = None
    output_cost_per_1k: Optional[float] = None
    context_window: Optional[int] = None
    max_output: Optional[int] = None
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.model_id or not self.model_id.strip():
            raise ValueError("ModelDescriptor.model_id must not be empty")
        if not self.provider_id or not self.provider_id.strip():
            raise ValueError("ModelDescriptor.provider_id must not be empty")
        unknown = set(self.capabilities) - set(CAPABILITIES)
        if unknown:
            raise ValueError(
                f"ModelDescriptor.capabilities contains unknown values {sorted(unknown)}; "
                f"expected subset of {list(CAPABILITIES)}"
            )
        for name in ("input_cost_per_1k", "output_cost_per_1k"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"ModelDescriptor.{name} must not be negative")

    def has_capability(self, capability: str) -> bool:
        return capability in self.capabilities


@dataclass(frozen=True)
class AIInfraRequest:
    """统一 AI 请求（骨架版）。

    ``input_text`` 为 prompt 载荷 —— **禁止进入日志**（Phase 10 安全要求），
    仅传递至 Provider 实现；``metadata`` 只允许非敏感键值。
    """

    task_type: str
    input_text: str
    system_prompt: Optional[str] = None
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.task_type or not self.task_type.strip():
            raise ValueError("AIInfraRequest.task_type must not be empty")
        if not self.input_text:
            raise ValueError("AIInfraRequest.input_text must not be empty")
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise ValueError("AIInfraRequest.max_tokens must be positive")


@dataclass(frozen=True)
class AIInfraResponse:
    """统一 AI 响应（骨架版）。

    ``request_id`` / ``trace_id`` 允许 Provider 留空，由 Gateway 在返回前
    依据 ExecutionContext 统一回填（响应规范化）。
    """

    content: str
    provider_id: str
    model_id: str
    finish_reason: str = "stop"
    request_id: Optional[str] = None
    trace_id: Optional[str] = None
    usage: Optional["TokenUsage"] = None
    metadata: Mapping[str, str] = field(default_factory=dict)
