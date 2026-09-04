"""Entity 定义 — Provider / Model / AdapterType。

字段契约来源：packages/config/schema/（provider.schema.json / model.schema.json）。
本文件不重新发明字段体系，仅做 Schema 的 Python 运行时映射。

安全规则：
- Provider 只保存 api_key_ref（Secret Reference），禁止明文密钥进入实体。
- 实体构造时做基础校验（ID 规则、adapter 枚举、secret 引用格式）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional, Tuple

from .errors import (
    InvalidAIRequestError,
    InvalidConfigurationError,
    InvalidSecretReferenceError,
)

# ---------- 契约常量（与 JSON Schema 保持一致） ----------

#: Provider ID：小写字母/数字开头，允许 a-z 0-9 - _
PROVIDER_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

#: Model ID：字母/数字开头，允许字母数字 - _ .
MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: Secret Reference：env:<VAR> / vault:<path> / file:<path>
SECRET_REF_PATTERN = re.compile(r"^(env|vault|file):.+$")


class AdapterType(str, Enum):
    """Provider 协议适配器类型（仅类型描述，无 Runtime）。

    枚举值与 provider.schema.json 的 adapter.enum 逐项一致：
    openai_compat / anthropic / gemini / doubao / lingxi / relay / custom
    """

    OPENAI_COMPAT = "openai_compat"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    DOUBAO = "doubao"
    LINGXI = "lingxi"
    RELAY = "relay"
    CUSTOM = "custom"

    @classmethod
    def from_str(cls, value: str) -> "AdapterType":
        try:
            return cls(value)
        except ValueError:
            valid = ", ".join(m.value for m in cls)
            raise InvalidConfigurationError(
                f"unknown adapter {value!r}; valid: {valid}"
            ) from None


def validate_secret_ref(value: str) -> str:
    """校验 api_key_ref 格式；非空时必须是 env:/vault:/file: 引用。

    只做格式校验（Secret Reference），
    不读取环境变量 / Vault / 文件（Secret Resolution 属未来安全层）。
    """
    if value and not SECRET_REF_PATTERN.match(value):
        raise InvalidSecretReferenceError(value)
    return value


@dataclass(frozen=True)
class Provider:
    """AI Provider（模型服务方）实体。

    对应 provider.schema.json 的 provider 定义。
    auth / limits / pricing / health 等扩展字段收纳于 metadata。
    """

    provider_id: str
    display_name: str
    adapter: AdapterType
    base_url: str = ""
    api_key_ref: str = ""
    enabled: bool = False
    capabilities: Tuple[str, ...] = ()
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.provider_id or not PROVIDER_ID_PATTERN.match(self.provider_id):
            raise InvalidConfigurationError(
                f"invalid provider_id {self.provider_id!r}; "
                "expected pattern: ^[a-z0-9][a-z0-9_-]*$"
            )
        if not self.display_name:
            raise InvalidConfigurationError(
                f"provider {self.provider_id!r}: display_name is required"
            )
        if not isinstance(self.adapter, AdapterType):
            raise InvalidConfigurationError(
                f"provider {self.provider_id!r}: adapter must be an AdapterType"
            )
        validate_secret_ref(self.api_key_ref)


@dataclass(frozen=True)
class Model:
    """AI Model（具体模型）实体。

    对应 model.schema.json 的 model 定义。
    input_cost / output_cost 为按 1K token 计费的单价（可选，覆盖 Provider 级 pricing）。
    """

    model_id: str
    provider_id: str
    display_name: str
    enabled: bool = True
    capabilities: Tuple[str, ...] = ()
    context_window: Optional[int] = None
    max_output: Optional[int] = None
    cost_tier: Optional[str] = None
    quality_tier: Optional[str] = None
    latency_tier: Optional[str] = None
    input_cost: Optional[float] = None
    output_cost: Optional[float] = None
    tags: Tuple[str, ...] = ()
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.model_id or not MODEL_ID_PATTERN.match(self.model_id):
            raise InvalidConfigurationError(
                f"invalid model_id {self.model_id!r}; "
                "expected pattern: ^[A-Za-z0-9][A-Za-z0-9._-]*$"
            )
        if not PROVIDER_ID_PATTERN.match(self.provider_id):
            raise InvalidConfigurationError(
                f"model {self.model_id!r}: invalid provider_id {self.provider_id!r}"
            )
        if not self.display_name:
            raise InvalidConfigurationError(
                f"model {self.model_id!r}: display_name is required"
            )

    @property
    def full_id(self) -> str:
        """全局引用格式：provider_id/model_id（与配置路由引用一致）。"""
        return f"{self.provider_id}/{self.model_id}"


# =====================================================================
# Gateway Runtime 实体（TASK-003）
# =====================================================================

#: 消息角色（tool 仅协议兼容，本阶段不实现 Tool Runtime）
MESSAGE_ROLES = ("system", "user", "assistant", "tool")

#: response_format 协议预留值
RESPONSE_FORMATS = ("text", "json")


@dataclass(frozen=True)
class AIMessage:
    """模型输入消息（role + content 最小协议）。"""

    role: str
    content: str

    def __post_init__(self) -> None:
        if self.role not in MESSAGE_ROLES:
            raise InvalidAIRequestError(
                f"invalid message role {self.role!r}; valid: {', '.join(MESSAGE_ROLES)}"
            )
        if not isinstance(self.content, str):
            raise InvalidAIRequestError(
                f"message content must be a string (role={self.role!r})"
            )


@dataclass(frozen=True)
class Usage:
    """Token 用量（允许为空：不同 Provider 的 usage 上报能力不同）。

    生产 Gateway 不得伪造真实 usage；值只能来自 Provider 返回。
    """

    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


@dataclass(frozen=True)
class RequestContext:
    """请求上下文（request_id / trace_id / source / 扩展 metadata）。

    timeout_seconds 由 Gateway 解析后回填（生效值 = 请求值或默认值），
    仅作为执行边界接口，不触发任何网络调用。
    """

    request_id: str
    trace_id: Optional[str] = None
    source: str = "business"  # business / agent / system / test（仅 metadata）
    timeout_seconds: Optional[int] = None
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.request_id:
            raise InvalidConfigurationError("RequestContext.request_id must not be empty")


@dataclass(frozen=True)
class AIRequest:
    """统一 AI 请求。

    最小必填：provider_id / model_id / messages（明确目标，Gateway 不做模型选择）。
    request_id / trace_id 未提供时由 Gateway 生成。
    """

    provider_id: str
    model_id: str
    messages: Tuple[AIMessage, ...]
    capability: Optional[str] = None
    system_prompt: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    response_format: Optional[str] = None
    timeout_seconds: Optional[int] = None
    request_id: Optional[str] = None
    trace_id: Optional[str] = None
    context: Optional[RequestContext] = None
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.provider_id:
            raise InvalidAIRequestError("AIRequest.provider_id must not be empty")
        if not self.model_id:
            raise InvalidAIRequestError("AIRequest.model_id must not be empty")
        if not self.messages:
            raise InvalidAIRequestError("AIRequest.messages must not be empty")
        if not all(isinstance(m, AIMessage) for m in self.messages):
            raise InvalidAIRequestError(
                "AIRequest.messages must all be AIMessage instances"
            )
        if self.capability is not None and not self.capability:
            raise InvalidAIRequestError("AIRequest.capability must be non-empty if set")
        if self.temperature is not None and self.temperature < 0:
            raise InvalidAIRequestError(
                f"AIRequest.temperature must be >= 0 (got {self.temperature})"
            )
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise InvalidAIRequestError(
                f"AIRequest.max_tokens must be > 0 (got {self.max_tokens})"
            )
        if self.timeout_seconds is not None and self.timeout_seconds <= 0:
            raise InvalidAIRequestError(
                f"AIRequest.timeout_seconds must be > 0 (got {self.timeout_seconds})"
            )
        if self.response_format is not None and self.response_format not in RESPONSE_FORMATS:
            raise InvalidAIRequestError(
                f"AIRequest.response_format must be one of {RESPONSE_FORMATS} "
                f"(got {self.response_format!r})"
            )


@dataclass(frozen=True)
class AIResponse:
    """统一 AI 响应。

    request_id / provider_id / model_id 允许 Adapter 留空，
    由 Gateway 在返回前统一回填（响应规范化）。
    estimated_cost / currency 只定义字段，不实现计费系统。
    """

    content: str = ""
    request_id: Optional[str] = None
    provider_id: Optional[str] = None
    model_id: Optional[str] = None
    finish_reason: Optional[str] = None
    usage: Optional[Usage] = None
    estimated_cost: Optional[float] = None
    currency: Optional[str] = None
    trace_id: Optional[str] = None
    metadata: dict = field(default_factory=dict)
