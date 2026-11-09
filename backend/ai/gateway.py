"""DefaultAIGateway — AI Platform 统一 AI 调用入口 Runtime（TASK-003）。

调用链：
    AIRequest → 校验 → Provider Registry → Model Registry
    → Provider/Model 关系与状态校验 → Capability 校验
    → ProviderAdapter 边界 → AIResponse 规范化

明确边界：
- 不做模型选择（provider_id/model_id 必须明确指定，Model Router 属后续 TASK）；
- 不实现真实 Provider Adapter（adapter_registry 默认为空，
  未注册时抛 AdapterUnavailableError）；
- 不读取 Secret / 不做 Secret Resolution / 不发起任何网络调用；
- 不含业务逻辑（Business Agnostic），不保存会话状态（Stateless）；
- 不做自动 Retry / Streaming（仅协议预留 response_format）。

日志：仅记录 request_id / trace_id / provider_id / model_id / duration / 成败，
不记录 prompt 内容与任何 Secret。
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Dict, Optional, Union

from .entities import (
    AdapterType,
    AIRequest,
    AIResponse,
    Model,
    Provider,
    RequestContext,
)
from .errors import (
    AdapterUnavailableError,
    AIExecutionError,
    CapabilityNotSupportedError,
    GatewayError,
    InvalidAIRequestError,
    InvalidConfigurationError,
    ModelDisabledError,
    ModelNotFoundError,
    ModelResolutionError,
    ProviderDisabledError,
    ProviderNotFoundError,
    ProviderResolutionError,
    ProviderModelMismatchError,
)
from .model_registry import ModelRegistry
from .provider_registry import ProviderRegistry

logger = logging.getLogger("ai.gateway")

#: 默认超时（秒）——仅作为边界接口配置，当前无真实网络调用场景
DEFAULT_TIMEOUT_SECONDS = 30


class AdapterRegistry:
    """最小 Adapter 注册表：adapter_type → ProviderAdapter 实例。

    仅维护映射关系；生产环境默认为空（无 fake 默认），
    真实 Adapter 实现属于后续 TASK。
    """

    def __init__(self) -> None:
        self._adapters: Dict[AdapterType, object] = {}

    def register(self, adapter_type: Union[AdapterType, str], adapter: object) -> None:
        if isinstance(adapter_type, str):
            adapter_type = AdapterType.from_str(adapter_type)
        if adapter_type in self._adapters:
            raise InvalidConfigurationError(
                f"adapter already registered for type: {adapter_type.value}"
            )
        self._adapters[adapter_type] = adapter

    def get(self, adapter_type: Union[AdapterType, str]) -> object:
        if isinstance(adapter_type, str):
            adapter_type = AdapterType.from_str(adapter_type)
        try:
            return self._adapters[adapter_type]
        except KeyError:
            raise AdapterUnavailableError(
                f"no adapter registered for type: {adapter_type.value} "
                "(real provider adapters are a future task)"
            ) from None

    def has(self, adapter_type: Union[AdapterType, str]) -> bool:
        if isinstance(adapter_type, str):
            adapter_type = AdapterType.from_str(adapter_type)
        return adapter_type in self._adapters

    def registered_types(self) -> list:
        return [t.value for t in self._adapters]

    def remove(self, adapter_type: Union[AdapterType, str]) -> None:
        """移除 Adapter；未注册抛 AdapterUnavailableError（TASK-005）。"""
        if isinstance(adapter_type, str):
            adapter_type = AdapterType.from_str(adapter_type)
        if adapter_type not in self._adapters:
            raise AdapterUnavailableError(
                f"no adapter registered for type: {adapter_type.value}"
            )
        del self._adapters[adapter_type]


class DefaultAIGateway:
    """AI Gateway 默认实现（Stateless；无可变共享状态，线程安全）。"""

    def __init__(
        self,
        provider_registry: ProviderRegistry,
        model_registry: ModelRegistry,
        adapter_registry: Optional[AdapterRegistry] = None,
        default_timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._providers = provider_registry
        self._models = model_registry
        self._adapters = adapter_registry if adapter_registry is not None else AdapterRegistry()
        self._default_timeout = default_timeout_seconds

    # ---------- 上下文解析 ----------

    def _resolve_context(self, request: AIRequest) -> RequestContext:
        """生成/复用 RequestContext：request_id 必存在，trace_id 可生成。"""
        if request.context is not None:
            ctx = request.context
            if request.request_id and request.request_id != ctx.request_id:
                raise InvalidAIRequestError(
                    f"request_id mismatch: request={request.request_id!r} "
                    f"context={ctx.request_id!r}"
                )
            request_id = ctx.request_id
            source = ctx.source
            ctx_trace = ctx.trace_id
        else:
            request_id = request.request_id or str(uuid.uuid4())
            source = "business"
            ctx_trace = None
        trace_id = ctx_trace or request.trace_id or str(uuid.uuid4())
        # timeout 边界：生效值 = 请求值或默认值（仅接口，不触发网络）
        effective_timeout = request.timeout_seconds or self._default_timeout
        return RequestContext(
            request_id=request_id,
            trace_id=trace_id,
            source=source,
            timeout_seconds=effective_timeout,
            metadata=dict(ctx.metadata) if request.context is not None else {},
        )

    # ---------- 主流程 ----------

    def generate(self, request: AIRequest) -> AIResponse:
        """统一 AI 请求入口：校验 → 解析 → 边界 → Adapter → 规范化响应。"""
        if not isinstance(request, AIRequest):
            raise InvalidAIRequestError(
                f"generate() expects AIRequest, got {type(request).__name__}"
            )

        context = self._resolve_context(request)
        started = time.perf_counter()
        try:
            response = self._execute(request, context)
        except GatewayError as e:
            if e.request_id is None:
                e.request_id = context.request_id
            self._log(context, request, started, success=False, error=e)
            raise
        except Exception as e:  # Adapter 侧非结构化异常 → 统一包装
            wrapped = AIExecutionError(
                f"adapter execution failed: {e}", request_id=context.request_id
            )
            self._log(context, request, started, success=False, error=wrapped)
            raise wrapped from e

        normalized = self._normalize(response, request, context)
        self._log(context, request, started, success=True)
        return normalized

    # ---------- 执行步骤（1-7） ----------

    def _execute(self, request: AIRequest, context: RequestContext) -> AIResponse:
        # 1) Provider 解析
        try:
            provider = self._providers.get(request.provider_id)
        except ProviderNotFoundError as e:
            raise ProviderResolutionError(str(e), request_id=context.request_id) from None

        # 2) Model 解析
        try:
            model = self._models.get(request.model_id)
        except ModelNotFoundError as e:
            raise ModelResolutionError(str(e), request_id=context.request_id) from None

        # 3) Provider / Model 关系校验
        if model.provider_id != request.provider_id:
            raise ProviderModelMismatchError(
                f"model {model.model_id!r} belongs to provider {model.provider_id!r}, "
                f"not {request.provider_id!r}",
                request_id=context.request_id,
            )

        # 4) Provider 启用校验
        if not provider.enabled:
            raise ProviderDisabledError(
                f"provider {provider.provider_id!r} is disabled",
                request_id=context.request_id,
            )

        # 5) Model 启用校验
        if not model.enabled:
            raise ModelDisabledError(
                f"model {model.model_id!r} is disabled",
                request_id=context.request_id,
            )

        # 6) Capability 校验（请求声明能力时）
        if request.capability is not None and request.capability not in model.capabilities:
            raise CapabilityNotSupportedError(
                f"model {model.model_id!r} does not support capability "
                f"{request.capability!r} (has: {', '.join(model.capabilities) or 'none'})",
                request_id=context.request_id,
            )

        # 7) Provider Adapter 边界（TASK-005 起支持两种注入对象）：
        #    - ProviderAdapterRuntime（推荐）：Runtime 负责 Adapter 解析、
        #      执行与统一错误包装（execute 注入点，最小改动）；
        #    - AdapterRegistry（TASK-003 兼容）：直接取 Adapter 执行。
        if hasattr(self._adapters, "execute"):
            return self._adapters.execute(request, context, provider, model)
        adapter = self._adapters.get(provider.adapter)
        return adapter.generate(request, context, provider, model)

    # ---------- 响应规范化 ----------

    def _normalize(self, response: AIResponse, request: AIRequest,
                   context: RequestContext) -> AIResponse:
        """回填统一标识字段，保证响应契约完整（不伪造 usage / cost）。"""
        return AIResponse(
            content=response.content,
            request_id=response.request_id or context.request_id,
            provider_id=response.provider_id or request.provider_id,
            model_id=response.model_id or request.model_id,
            finish_reason=response.finish_reason,
            usage=response.usage,
            estimated_cost=response.estimated_cost,
            currency=response.currency,
            trace_id=response.trace_id or context.trace_id,
            metadata=response.metadata,
            tool_calls=response.tool_calls,
        )

    # ---------- 日志（仅元信息） ----------

    def _log(self, context: RequestContext, request: AIRequest,
             started: float, success: bool, error: Optional[GatewayError] = None) -> None:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        # 绝不记录 messages 内容与 Secret
        logger.info(
            "ai_gateway request_id=%s trace_id=%s provider=%s model=%s "
            "capability=%s duration_ms=%s success=%s%s",
            context.request_id, context.trace_id, request.provider_id,
            request.model_id, request.capability, duration_ms, success,
            "" if error is None else f" error_code={error.error_code}",
        )
