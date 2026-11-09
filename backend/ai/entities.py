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
from typing import Any, Optional, Tuple, Union

from .errors import (
    InvalidAIRequestError,
    InvalidConfigurationError,
    InvalidRoutingRequestError,
    InvalidSecretReferenceError,
    ProviderResponseError,
    RoutingConfigurationError,
)

# ---------- 契约常量（与 JSON Schema 保持一致） ----------

#: Provider ID：小写字母/数字开头，允许 a-z 0-9 - _
PROVIDER_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

#: Model ID：字母/数字开头，允许字母数字 - _ .
MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: Secret Reference：env:<VAR> / vault:<path> / file:<path>
SECRET_REF_PATTERN = re.compile(r"^(env|vault|file):.+$")

#: Tool name contract for explicit OpenAI-compatible function tools.
TOOL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

#: Valid string tool_choice values; forced function uses ToolChoiceFunction.
TOOL_CHOICE_STRINGS = ("auto", "none", "required")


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
class ToolFunction:
    """Typed OpenAI-compatible function tool definition (outbound request only)."""

    name: str
    description: str
    parameters: dict

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not TOOL_NAME_PATTERN.match(self.name):
            raise InvalidAIRequestError(
                f"invalid tool name {self.name!r}; expected "
                "^[A-Za-z0-9_-]{1,64}$"
            )
        if not isinstance(self.description, str) or not self.description.strip():
            raise InvalidAIRequestError(
                f"tool {self.name!r}: description must be a non-empty string"
            )
        if not isinstance(self.parameters, dict):
            raise InvalidAIRequestError(
                f"tool {self.name!r}: parameters must be a JSON schema object"
            )

    def to_payload(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass(frozen=True)
class ToolChoiceFunction:
    """Typed forced tool choice for OpenAI-compatible requests."""

    function_name: str

    def __post_init__(self) -> None:
        if not isinstance(self.function_name, str) or not TOOL_NAME_PATTERN.match(
                self.function_name):
            raise InvalidAIRequestError(
                f"invalid tool_choice function name {self.function_name!r}"
            )

    def to_payload(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.function_name},
        }


@dataclass(frozen=True)
class ToolCall:
    """Structured, validated tool call returned by a Provider."""

    id: str
    name: str
    arguments: dict

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ProviderResponseError(
                "provider returned a tool call without a valid id"
            )
        if not isinstance(self.name, str) or not TOOL_NAME_PATTERN.match(self.name):
            raise ProviderResponseError(
                "provider returned an invalid tool call name"
            )
        if not isinstance(self.arguments, dict):
            raise ProviderResponseError(
                "provider returned malformed tool call arguments"
            )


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
    tools: Tuple[ToolFunction, ...] = ()
    tool_choice: Optional[Union[str, ToolChoiceFunction]] = None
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
        if self.tools and not all(isinstance(t, ToolFunction) for t in self.tools):
            raise InvalidAIRequestError(
                "AIRequest.tools must all be ToolFunction instances"
            )
        if self.tool_choice is not None:
            if isinstance(self.tool_choice, str) and self.tool_choice not in TOOL_CHOICE_STRINGS:
                raise InvalidAIRequestError(
                    f"invalid tool_choice {self.tool_choice!r}; valid strings: "
                    f"{', '.join(TOOL_CHOICE_STRINGS)}"
                )
            if not isinstance(self.tool_choice, (str, ToolChoiceFunction)):
                raise InvalidAIRequestError(
                    "AIRequest.tool_choice must be a valid string or "
                    "ToolChoiceFunction"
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
    tool_calls: Tuple[ToolCall, ...] = ()


# =====================================================================
# Model Router 实体（TASK-004）
# =====================================================================

#: 质量等级（与 model.schema.json quality_tier.enum 一致）
QUALITY_TIERS = ("basic", "standard", "advanced", "frontier")

#: 延迟等级（与 model.schema.json latency_tier.enum 一致）
LATENCY_TIERS = ("fast", "normal", "slow")

#: 成本等级（与 model.schema.json cost_tier / routing max_cost_tier.enum 一致）
COST_TIERS = ("very_low", "low", "medium", "high", "very_high")

#: 执行模式（与 routing.schema.json execution_mode.enum 一致）
EXECUTION_MODES = ("internal_model", "external_ai")

#: 降级策略（与 routing.schema.json degraded.enum 一致）
DEGRADED_STRATEGIES = ("simulated", "error", "cache_only")

#: 路由策略（与 routing.schema.json strategy.enum 一致）
ROUTING_STRATEGIES = ("cost_aware", "latency_first", "quality_first", "balanced")

#: 未进入任何 policy 链 / 全局兜底链的候选项排序等级（排在全部链之后）
UNRANKED_POLICY_RANK = 1_000_000


def parse_model_ref(ref: str) -> Tuple[Optional[str], str]:
    """解析模型引用：'provider_id/model_id' 或裸 'model_id'。

    返回 (provider_id 或 None, model_id)；格式非法抛 InvalidRoutingRequestError。
    """
    if not isinstance(ref, str) or not ref:
        raise InvalidRoutingRequestError(f"invalid model reference {ref!r}")
    provider_id, sep, model_id = ref.partition("/")
    if sep:
        if not provider_id or not model_id:
            raise InvalidRoutingRequestError(f"invalid model reference {ref!r}")
        return provider_id, model_id
    return None, ref


@dataclass(frozen=True)
class RoutingRequest:
    """模型路由请求。

    业务只声明「我要什么能力 + 我的偏好/约束」，不感知具体模型。
    preferred_* 是偏好不是独占（preferred ≠ exclusive）：
    偏好未命中时正常回退到其他候选，并在决策 metadata 记录 preferred_misses。
    """

    capability: str
    preferred_provider_id: Optional[str] = None
    preferred_model_id: Optional[str] = None
    quality_tier: Optional[str] = None
    latency_tier: Optional[str] = None
    required_capabilities: Tuple[str, ...] = ()
    excluded_provider_ids: Tuple[str, ...] = ()
    excluded_model_ids: Tuple[str, ...] = ()
    request_id: Optional[str] = None
    trace_id: Optional[str] = None
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.capability, str) or not self.capability:
            raise InvalidRoutingRequestError(
                "RoutingRequest.capability must be a non-empty string"
            )
        if self.quality_tier is not None and self.quality_tier not in QUALITY_TIERS:
            raise InvalidRoutingRequestError(
                f"RoutingRequest.quality_tier must be one of {QUALITY_TIERS} "
                f"(got {self.quality_tier!r})"
            )
        if self.latency_tier is not None and self.latency_tier not in LATENCY_TIERS:
            raise InvalidRoutingRequestError(
                f"RoutingRequest.latency_tier must be one of {LATENCY_TIERS} "
                f"(got {self.latency_tier!r})"
            )
        if self.preferred_provider_id is not None and not PROVIDER_ID_PATTERN.match(
            self.preferred_provider_id
        ):
            raise InvalidRoutingRequestError(
                f"RoutingRequest.preferred_provider_id invalid: "
                f"{self.preferred_provider_id!r}"
            )
        if self.preferred_model_id is not None and not MODEL_ID_PATTERN.match(
            self.preferred_model_id
        ):
            raise InvalidRoutingRequestError(
                f"RoutingRequest.preferred_model_id invalid: "
                f"{self.preferred_model_id!r}"
            )
        for cap in self.required_capabilities:
            if not isinstance(cap, str) or not cap:
                raise InvalidRoutingRequestError(
                    "RoutingRequest.required_capabilities entries must be non-empty strings"
                )
        for pid in self.excluded_provider_ids:
            if not isinstance(pid, str) or not pid:
                raise InvalidRoutingRequestError(
                    "RoutingRequest.excluded_provider_ids entries must be non-empty strings"
                )
        for mid in self.excluded_model_ids:
            if not isinstance(mid, str) or not mid:
                raise InvalidRoutingRequestError(
                    "RoutingRequest.excluded_model_ids entries must be non-empty strings"
                )


@dataclass(frozen=True)
class RoutingCandidate:
    """路由候选（Router 内部排序对象，不对外暴露）。

    sort_key 实现确定性排序（禁随机）：
    preferred_model 命中 → policy 链等级 → preferred_provider 命中 →
    quality 命中 → latency 命中 → (provider_id, model_id) 字典序。
    """

    provider: Provider
    model: Model
    preferred_model_match: bool = False
    preferred_provider_match: bool = False
    policy_rank: int = UNRANKED_POLICY_RANK
    quality_match: bool = False
    latency_match: bool = False

    @property
    def sort_key(self) -> tuple:
        return (
            0 if self.preferred_model_match else 1,
            self.policy_rank,
            0 if self.preferred_provider_match else 1,
            0 if self.quality_match else 1,
            0 if self.latency_match else 1,
            self.provider.provider_id,
            self.model.model_id,
        )


@dataclass(frozen=True)
class FallbackTarget:
    """fallback 链目标（只生成，不执行；执行属上层调用方）。"""

    provider_id: str
    model_id: str
    reason: str = "ranked_fallback"
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.provider_id or not self.model_id:
            raise InvalidConfigurationError(
                "FallbackTarget requires non-empty provider_id and model_id"
            )


@dataclass(frozen=True)
class RoutingDecision:
    """模型路由决策。

    Router 只负责决策：主模型 + fallback 链 + 执行模式/降级策略记录。
    execution_mode=external_ai 仅是记录，不触发 MCP / External AI Execution。
    """

    request_id: str
    capability: str
    provider_id: str
    model_id: str
    trace_id: Optional[str] = None
    fallbacks: Tuple[FallbackTarget, ...] = ()
    routing_reason: str = ""
    execution_mode: str = "internal_model"
    degraded_strategy: str = "simulated"
    strategy: str = "balanced"
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.request_id:
            raise InvalidConfigurationError("RoutingDecision.request_id must not be empty")
        if not self.capability:
            raise InvalidConfigurationError("RoutingDecision.capability must not be empty")
        if not self.provider_id or not self.model_id:
            raise InvalidConfigurationError(
                "RoutingDecision requires non-empty provider_id and model_id"
            )
        if self.execution_mode not in EXECUTION_MODES:
            raise InvalidConfigurationError(
                f"RoutingDecision.execution_mode invalid: {self.execution_mode!r}"
            )
        if self.degraded_strategy not in DEGRADED_STRATEGIES:
            raise InvalidConfigurationError(
                f"RoutingDecision.degraded_strategy invalid: {self.degraded_strategy!r}"
            )
        if self.strategy not in ROUTING_STRATEGIES:
            raise InvalidConfigurationError(
                f"RoutingDecision.strategy invalid: {self.strategy!r}"
            )
        if not all(isinstance(f, FallbackTarget) for f in self.fallbacks):
            raise InvalidConfigurationError(
                "RoutingDecision.fallbacks must all be FallbackTarget instances"
            )

    @property
    def primary_full_id(self) -> str:
        """主模型全局引用：provider_id/model_id。"""
        return f"{self.provider_id}/{self.model_id}"


@dataclass(frozen=True)
class RoutingPolicy:
    """能力级路由策略（routing config capabilities.<id> 的运行时映射）。

    由 DefaultModelRouter 在构造时解析；strategy / execution_mode /
    degraded 在本层只影响排序与决策记录，不触发任何执行。
    """

    capability: str
    strategy: str = "balanced"
    execution_mode: str = "internal_model"
    primary: Optional[str] = None
    fallback: Tuple[str, ...] = ()
    degraded: str = "simulated"
    required_capabilities: Tuple[str, ...] = ()
    max_cost_tier: Optional[str] = None
    timeout_seconds: Optional[int] = None
    description: str = ""

    def __post_init__(self) -> None:
        if not self.capability:
            raise RoutingConfigurationError("RoutingPolicy.capability must not be empty")
        if self.strategy not in ROUTING_STRATEGIES:
            raise RoutingConfigurationError(
                f"routing policy {self.capability!r}: invalid strategy {self.strategy!r}"
            )
        if self.execution_mode not in EXECUTION_MODES:
            raise RoutingConfigurationError(
                f"routing policy {self.capability!r}: invalid execution_mode "
                f"{self.execution_mode!r}"
            )
        if self.degraded not in DEGRADED_STRATEGIES:
            raise RoutingConfigurationError(
                f"routing policy {self.capability!r}: invalid degraded {self.degraded!r}"
            )
        if self.max_cost_tier is not None and self.max_cost_tier not in COST_TIERS:
            raise RoutingConfigurationError(
                f"routing policy {self.capability!r}: invalid max_cost_tier "
                f"{self.max_cost_tier!r}"
            )
        if self.timeout_seconds is not None and self.timeout_seconds <= 0:
            raise RoutingConfigurationError(
                f"routing policy {self.capability!r}: timeout_seconds must be > 0"
            )
        # primary / fallback 引用格式校验（仅格式，不解析 Registry）
        if self.primary is not None:
            parse_model_ref(self.primary)
        for ref in self.fallback:
            parse_model_ref(ref)

    @classmethod
    def from_config(
        cls,
        capability: str,
        data: dict,
        default_strategy: str = "balanced",
        default_execution_mode: str = "internal_model",
        default_degraded: str = "simulated",
    ) -> "RoutingPolicy":
        """从 routing config 的 capability 条目构造 RoutingPolicy。"""
        if not isinstance(data, dict):
            raise RoutingConfigurationError(
                f"routing policy {capability!r} must be an object"
            )
        try:
            return cls(
                capability=capability,
                strategy=data.get("strategy", default_strategy),
                execution_mode=data.get("execution_mode", default_execution_mode),
                primary=data.get("primary"),
                fallback=tuple(data.get("fallback", [])),
                degraded=data.get("degraded", default_degraded),
                required_capabilities=tuple(data.get("required_capabilities", [])),
                max_cost_tier=data.get("max_cost_tier"),
                timeout_seconds=data.get("timeout_seconds"),
                description=data.get("description", ""),
            )
        except InvalidRoutingRequestError as exc:
            raise RoutingConfigurationError(
                f"routing policy {capability!r}: {exc}"
            ) from None
