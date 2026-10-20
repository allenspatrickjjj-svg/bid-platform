"""统一错误体系 — AI Platform Registry 层。

所有 Registry / Config Loader 错误都继承 RegistryError，
禁止裸 raise Exception。
"""
from __future__ import annotations

import builtins


class RegistryError(Exception):
    """AI Platform Registry 层基础错误。"""


#: 对外暴露的 TimeoutError（桥接内置异常，供 providers 层统一引用）。
TimeoutError = builtins.TimeoutError


# ---------- Provider 相关 ----------

class ProviderNotFoundError(RegistryError):
    """指定的 Provider 不存在。"""

    def __init__(self, provider_id: str):
        self.provider_id = provider_id
        super().__init__(f"Provider not found: {provider_id!r}")


class ProviderAlreadyExistsError(RegistryError):
    """Provider ID 重复注册（禁止静默覆盖）。"""

    def __init__(self, provider_id: str):
        self.provider_id = provider_id
        super().__init__(f"Provider already exists: {provider_id!r}")


class ProviderHasModelsError(RegistryError):
    """Provider 仍被 Model 引用，禁止删除（防止孤儿 Model）。"""

    def __init__(self, provider_id: str, model_ids: list[str]):
        self.provider_id = provider_id
        self.model_ids = model_ids
        super().__init__(
            f"Provider {provider_id!r} still referenced by models: "
            f"{', '.join(model_ids)}; remove models first"
        )


# ---------- Model 相关 ----------

class ModelNotFoundError(RegistryError):
    """指定的 Model 不存在。"""

    def __init__(self, model_id: str):
        self.model_id = model_id
        super().__init__(f"Model not found: {model_id!r}")


class ModelAlreadyExistsError(RegistryError):
    """Model ID 重复注册（禁止静默覆盖）。"""

    def __init__(self, model_id: str):
        self.model_id = model_id
        super().__init__(f"Model already exists: {model_id!r}")


# ---------- 配置 / 引用 / 安全 ----------

class InvalidProviderReferenceError(RegistryError):
    """Model.provider_id 引用了不存在的 Provider（禁止孤儿 Model）。"""

    def __init__(self, provider_id: str, model_id: str):
        self.provider_id = provider_id
        self.model_id = model_id
        super().__init__(
            f"Model {model_id!r} references unknown provider: {provider_id!r}"
        )


class InvalidConfigurationError(RegistryError):
    """配置结构或字段值非法。"""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Invalid configuration: {reason}")


class InvalidSecretReferenceError(InvalidConfigurationError):
    """api_key_ref 不是合法的 Secret Reference（env:/vault:/file:）。

    注意：本错误只做引用格式校验，不做 Secret Resolution
    （读取真实密钥属于未来安全基础设施）。
    """

    def __init__(self, value: str):
        self.value = value
        super().__init__(
            f"Invalid secret reference: {value!r}; "
            "expected 'env:<VAR>' / 'vault:<path>' / 'file:<path>' "
            "(plaintext keys are forbidden)"
        )


# =====================================================================
# Gateway 错误体系（TASK-003）
# =====================================================================

class GatewayError(RegistryError):
    """AI Gateway 层基础错误。

    结构化属性：error_code / request_id / metadata。
    任何 Gateway 错误都不得携带 API Key / Secret / Token。
    """

    error_code: str = "AI_GATEWAY_ERROR"

    def __init__(self, message: str, request_id: str | None = None,
                 metadata: dict | None = None):
        self.request_id = request_id
        self.metadata = metadata or {}
        super().__init__(message)


class InvalidAIRequestError(GatewayError):
    """AIRequest 结构或字段值非法。"""

    error_code = "AI_INVALID_REQUEST"


class ProviderResolutionError(GatewayError):
    """Provider 解析失败（不存在等）。"""

    error_code = "AI_PROVIDER_NOT_FOUND"


class ModelResolutionError(GatewayError):
    """Model 解析失败（不存在等）。"""

    error_code = "AI_MODEL_NOT_FOUND"


class ProviderModelMismatchError(GatewayError):
    """request.provider_id 与 model.provider_id 不一致。"""

    error_code = "AI_PROVIDER_MODEL_MISMATCH"


class ProviderDisabledError(GatewayError):
    """目标 Provider enabled=false，拒绝执行。"""

    error_code = "AI_PROVIDER_DISABLED"


class ModelDisabledError(GatewayError):
    """目标 Model enabled=false，拒绝执行。"""

    error_code = "AI_MODEL_DISABLED"


class CapabilityNotSupportedError(GatewayError):
    """请求的 capability 不在目标 Model 的能力标签内。"""

    error_code = "AI_CAPABILITY_NOT_SUPPORTED"


class AdapterUnavailableError(GatewayError):
    """目标 Provider 的 adapter 类型没有注册实现（真实 Adapter 属后续 TASK）。"""

    error_code = "AI_ADAPTER_UNAVAILABLE"


class AIRequestTimeoutError(GatewayError):
    """请求超时（当前仅建立边界接口，无真实网络调用场景）。"""

    error_code = "AI_REQUEST_TIMEOUT"


class AIExecutionError(GatewayError):
    """Adapter 执行阶段失败（包装底层非 Gateway 异常）。"""

    error_code = "AI_EXECUTION_FAILED"


# =====================================================================
# Human Gate 错误体系（W2-B03 P0 修复）
#
# human_gate.py 自 W2-A05 起 `from .errors import (HumanGateError,
# ApprovalRequiredError, RejectedError)`，但这三个类从未在 errors.py
# 定义（human_gate.py 末尾的重复定义又排在子类之后，且 RejectedError
# 完全缺失）→ `import ai` 链在 human_gate.py:24 直接 ImportError，
# 经 routers/ai.py → main.py 传导致整个后端无法启动。
# 在此补齐 canonical 定义，human_gate.py 删除末尾重复定义。
# 基类保持 Exception（与 human_gate.py 原定义一致），不挂
# GatewayError，避免扩大既有 except GatewayError 捕获面。
# =====================================================================

class HumanGateError(Exception):
    """Human Gate 操作基础错误。"""


class ApprovalRequiredError(HumanGateError):
    """AI 输出需要人工评审但评审不可用或未通过。"""


class RejectedError(HumanGateError):
    """AI 输出被人工拒绝，禁止自动应用。"""


# =====================================================================
# 执行持久化 / 审计 / 流式错误体系（W2-B03 P0 修复）
#
# execution_persistence.py / audit_service.py / streaming_runtime.py
# 均 `from .errors import (...)` 引用下列类，但从未在此定义
# （各文件末尾的重复定义又排在子类之后或缺失）→ import ai 链断裂。
# 在此补齐 canonical 定义，各文件删除末尾重复定义。
# =====================================================================

class ExecutionPersistenceError(Exception):
    """执行持久化层基础错误。"""


class ExecutionNotFoundError(ExecutionPersistenceError):
    """执行记录不存在。"""


class TenantIsolationError(ExecutionPersistenceError):
    """跨租户访问执行记录被拒绝（fail closed）。"""


class AuditIntegrityError(Exception):
    """审计链完整性校验失败（append-only 审计断裂/被篡改）。"""


class StreamError(Exception):
    """流式执行（streaming runtime）基础错误。"""


# =====================================================================
# Model Router 错误体系（TASK-004）
# =====================================================================

class RouterError(RegistryError):
    """Model Router 层基础错误。

    结构化属性与 GatewayError 一致：error_code / request_id / metadata。
    preferred 模型未命中属于路由 metadata 记录，不是错误（preferred ≠ exclusive）。
    任何 Router 错误都不得携带 API Key / Secret / prompt 内容。
    """

    error_code: str = "AI_ROUTER_ERROR"

    def __init__(self, message: str, request_id: str | None = None,
                 metadata: dict | None = None):
        self.request_id = request_id
        self.metadata = metadata or {}
        super().__init__(message)


class InvalidRoutingRequestError(RouterError):
    """RoutingRequest 结构或字段值非法。"""

    error_code = "AI_INVALID_ROUTING_REQUEST"


class NoRouteAvailableError(RouterError):
    """全部候选被过滤，无可路由模型。

    metadata 携带过滤统计报告（filters），便于定位是哪一环筛空的，
    但不携带 prompt / 密钥等敏感内容。
    """

    error_code = "AI_NO_ROUTE_AVAILABLE"

    def __init__(self, capability: str, request_id: str | None = None,
                 metadata: dict | None = None):
        self.capability = capability
        super().__init__(
            f"No route available for capability {capability!r}",
            request_id=request_id,
            metadata=metadata,
        )


class RoutingConfigurationError(RouterError):
    """routing 配置结构或字段值非法（policy 解析失败等）。"""

    error_code = "AI_ROUTING_CONFIG_INVALID"


# =====================================================================
# Provider Adapter Runtime 错误体系（TASK-005）
# =====================================================================

class AdapterRuntimeError(GatewayError):
    """Provider Adapter Runtime 层基础错误。

    结构化属性与 GatewayError 一致：error_code / request_id / metadata。
    错误安全红线：任何消息 / metadata 不得包含 API Key、Authorization
    header、完整 prompt、完整 messages、内部 URL 凭据参数；
    允许包含 provider_id / model_id / adapter_type / HTTP status /
    request_id / trace_id / 安全的 Provider 错误码。
    """

    error_code: str = "AI_ADAPTER_RUNTIME_ERROR"


class SecretResolutionError(AdapterRuntimeError):
    """Secret 引用无法解析（格式非法 / env 缺失 / backend 未实现）。

    错误消息只含引用前缀与变量名，绝不包含解析出的 Secret 值。
    """

    error_code = "AI_SECRET_RESOLUTION_FAILED"


class AdapterConfigurationError(AdapterRuntimeError):
    """Adapter 配置不完整（base_url 缺失等）。"""

    error_code = "AI_ADAPTER_CONFIG_INVALID"


class TransportError(AdapterRuntimeError):
    """HTTP 传输层失败（连接失败等网络异常；不携带 URL / headers / payload）。"""

    error_code = "AI_TRANSPORT_ERROR"


class AdapterRequestError(AdapterRuntimeError):
    """Provider 拒绝请求（400 / 404 / 408 等 4xx 非认证类）。"""

    error_code = "AI_ADAPTER_REQUEST_REJECTED"


class AdapterAuthenticationError(AdapterRuntimeError):
    """Provider 认证 / 授权失败（401 / 403）。"""

    error_code = "AI_ADAPTER_AUTH_FAILED"


class RateLimitError(AdapterRuntimeError):
    """Provider 限流（429）。本阶段不做自动 Retry（属后续可靠性层）。"""

    error_code = "AI_ADAPTER_RATE_LIMITED"


class ProviderUnavailableError(AdapterRuntimeError):
    """Provider 服务端不可用（500 / 502 / 503 等 5xx）。"""

    error_code = "AI_PROVIDER_UNAVAILABLE"


class ProviderResponseError(AdapterRuntimeError):
    """Provider 响应结构非法（无法解析为统一 AIResponse）。"""

    error_code = "AI_PROVIDER_RESPONSE_INVALID"


# ---- failure_recovery 失败分类专用错误（W2-B03 P0 修复）----
# failure_recovery.py 以 isinstance 对 ProviderTimeout/Network/RateLimit
# 做 FailureType 分类，这三个类此前被 import 但从未定义。
# 基类取 AdapterRuntimeError，与 ProviderUnavailableError 同族，
# 保持 adapter 运行时错误的既有捕获语义。

class ProviderRateLimitError(AdapterRuntimeError):
    """Provider 限流（failure_recovery 分类：RATE_LIMIT）。"""

    error_code = "AI_PROVIDER_RATE_LIMITED"


class ProviderTimeoutError(AdapterRuntimeError):
    """Provider 请求超时（failure_recovery 分类：TIMEOUT）。"""

    error_code = "AI_PROVIDER_TIMEOUT"


class ProviderNetworkError(AdapterRuntimeError):
    """Provider 网络层错误（failure_recovery 分类：NETWORK_ERROR）。"""

    error_code = "AI_PROVIDER_NETWORK_ERROR"
