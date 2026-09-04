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

from .errors import InvalidConfigurationError, InvalidSecretReferenceError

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
