"""Business AI Service — 业务层统一 AI 门面（TASK-006）。

把「业务模块声明一个能力，调用一次 AI」抽象为能力驱动的门面，
让旧业务 AI 调用点（biddoc.parse / ai.rewrite / ai.strategy）从
legacy `llm.py` 直连切换到完整 AI Platform 执行链：

    capability
        ↓
    AIService.generate()
        ↓
    DefaultModelRouter.route()   （按能力选主模型，只决策）
        ↓
    DefaultAIGateway.generate()  （校验 + 解析 + 执行协调）
        ↓
    ProviderAdapterRuntime       （按 Provider.adapter 分派）
        ↓
    OpenAICompatibleAdapter      （协议适配）
        ↓
    SecretResolver + HttpTransport → External Provider
        ↓
    统一 AIResponse → 业务 dict（强制 JSON）

契约与安全红线：
- 业务只声明能力，不感知具体模型 / Provider / 执行方式（配置驱动切换）；
- 未配置 / 无法路由 / Adapter 缺失 / 密钥缺失 / 上游失败 → 抛
  AIServiceUnavailableError / AIServiceError，业务层回退 simulated
  （与 legacy `is_enabled()` + `except LLMError` 语义完全一致）；
- 不读明文密钥、不记日志 prompt / Secret / Authorization / 完整 payload；
- 不自动 Retry、不 Streaming、不计算成本；
- 不修改 llm.py / models.py / packages/config / 前端。

依赖方向（禁止循环）：
    service → router / gateway / adapters / entities / errors / config_loader
"""
from __future__ import annotations

import inspect
import json
import logging
import uuid
from typing import Optional, Union

from .config_loader import load_all
from .budget_policy import BudgetPolicyError, resolve_request_budget
from .entities import AIRequest, AIMessage, Provider, RequestContext, RoutingRequest
from .errors import (
    AdapterUnavailableError,
    GatewayError,
    RouterError,
    SecretResolutionError,
)
from .gateway import DefaultAIGateway
from .router import DefaultModelRouter

from config import get_settings
from structured_logging import current_request_id, current_trace_id
from .adapters import (
    EnvSecretResolver,
    HttpxTransport,
    OpenAICompatibleAdapter,
    ProviderAdapterRuntime,
    SecretResolver,
)

logger = logging.getLogger("ai.service")

#: 全局唯一 service 实例（懒初始化，进程内单例）
_service: Optional["AIService"] = None


# =====================================================================
# 业务 AI 服务错误
# =====================================================================

class AIServiceError(GatewayError):
    """业务 AI 调用失败（上游错误 / 响应非法等）。业务层应回退 simulated。"""

    error_code = "AI_SERVICE_ERROR"


class AIServiceUnavailableError(AIServiceError):
    """AI 平台当前不可用（未配置 / 无法路由 / Adapter 缺失 / 密钥缺失）。

    业务层应在调用前用 `is_available(capability)` 预判；若仍走到此处，
    捕获后回退 simulated 即可（与 legacy「未启用」语义等价）。
    """

    error_code = "AI_SERVICE_UNAVAILABLE"


# =====================================================================
# AIService
# =====================================================================

class AIService:
    """能力驱动的业务 AI 门面（组合 Router + Gateway + Adapter Runtime）。

    构造后即就绪；`generate()` 是业务唯一入口。
    Stateless、Business Agnostic、不做缓存 / Retry / Streaming。
    """

    def __init__(
        self,
        provider_registry,
        model_registry,
        routing_config: Optional[dict] = None,
        adapter_runtime: Optional[ProviderAdapterRuntime] = None,
        secret_resolver: Optional[SecretResolver] = None,
        default_source: str = "business",
    ) -> None:
        self._providers = provider_registry
        self._models = model_registry
        self._router = DefaultModelRouter(
            provider_registry, model_registry, routing_config
        )
        self._runtime = (
            adapter_runtime if adapter_runtime is not None else ProviderAdapterRuntime()
        )
        self._gateway = DefaultAIGateway(
            provider_registry, model_registry, self._runtime
        )
        self._resolver = secret_resolver if secret_resolver is not None else EnvSecretResolver()
        self._default_source = default_source

    # ---------- 装配 / 注册 ----------

    def register(self, adapter_type: Union[str, object], adapter: object) -> None:
        """注册真实 Adapter（如 OpenAICompatibleAdapter）。"""
        self._runtime.register(adapter_type, adapter)

    @property
    def gateway(self) -> DefaultAIGateway:
        return self._gateway

    @property
    def router(self) -> DefaultModelRouter:
        return self._router

    @property
    def runtime(self) -> ProviderAdapterRuntime:
        return self._runtime

    # ---------- 可用性预判（镜像 legacy is_enabled() 语义） ----------

    def is_available(self, capability: str) -> bool:
        """业务在调用前预判：该能力当前能否走真实 AI（不触发网络）。

        返回 True 需同时满足：
          1. Router 能对该能力给出决策（无 NoRouteAvailableError）；
          2. 主模型所属 Provider enabled；
          3. 该 Provider.adapter 已注册真实 Adapter；
          4. 若 Provider 声明 api_key_ref，Secret 可解析。
        """
        try:
            decision = self._router.route(RoutingRequest(capability=capability))
            provider = self._providers.get(decision.provider_id)
            if not provider.enabled:
                return False
            if not self._runtime.has(provider.adapter):
                return False
            if provider.api_key_ref:
                try:
                    self._resolver.resolve(provider.api_key_ref)
                except SecretResolutionError:
                    return False
            return True
        except Exception:
            return False

    # ---------- 主入口 ----------

    def generate(
        self,
        capability: str,
        system_prompt: str = "",
        user_prompt: str = "",
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        request_id: Optional[str] = None,
        trace_id: Optional[str] = None,
        metadata: Optional[dict] = None,
        execution_metadata: Optional[dict] = None,
    ) -> dict:
        """按能力调用一次 AI，返回强制 JSON 解析后的 dict。

        语义对齐 legacy `chat_json(system, user, max_tokens, temperature)`：
          - 返回 dict（已剥 Markdown 代码块围栏）；
          - 无法路由 / Adapter 缺失 / 密钥缺失 → AIServiceUnavailableError；
          - 上游失败 / 响应非法 → AIServiceError；
          业务层统一捕获后回退 simulated。
        """
        ctx = RequestContext(
            request_id=request_id or current_request_id() or str(uuid.uuid4()),
            trace_id=trace_id or current_trace_id() or None,
            source=self._default_source,
            metadata=dict(metadata or {}),
        )

        # 1) 路由决策（只决策，不执行）
        try:
            decision = self._router.route(
                RoutingRequest(capability=capability), context=ctx
            )
        except (GatewayError, RouterError) as exc:
            raise AIServiceUnavailableError(
                f"no route available for capability {capability!r}",
                request_id=ctx.request_id,
                metadata={"capability": capability},
            ) from exc

        # 2) 本地预算校验先于 Gateway / Secret / Transport。输入字节估算只用于
        #    本地边界，不得写入 execution_metadata 或冒充 Provider usage。
        try:
            budget = resolve_request_budget(
                capability, system_prompt=system_prompt, user_prompt=user_prompt,
                max_tokens=max_tokens, model=self._models.get(decision.model_id),
            )
        except BudgetPolicyError as exc:
            raise AIServiceError(
                "AI request exceeds the configured local token budget",
                request_id=ctx.request_id,
                metadata={
                    "provider_id": decision.provider_id,
                    "model_id": decision.model_id,
                    "requested_output_tokens": max_tokens, **exc.metadata,
                },
            ) from exc

        # 3) 通过 Gateway 执行（Gateway → Runtime → Adapter → Transport）
        #    system_prompt 作为唯一 system 来源（由 Adapter 前置），
        #    messages 仅含 user，避免与 system_prompt 重复产生双 system。
        request = AIRequest(
            provider_id=decision.provider_id,
            model_id=decision.model_id,
            messages=(AIMessage(role="user", content=user_prompt or ""),),
            system_prompt=system_prompt or None,
            temperature=temperature,
            max_tokens=budget.max_output_tokens,
            response_format="json",
            request_id=ctx.request_id,
            trace_id=ctx.trace_id,
            context=ctx,
            metadata={"capability": capability},
        )

        try:
            response = self._gateway.generate(request)
        except AdapterUnavailableError as exc:
            raise AIServiceUnavailableError(
                f"adapter for provider {decision.provider_id!r} is not registered",
                request_id=ctx.request_id,
                metadata={"capability": capability,
                          "provider_id": decision.provider_id},
            ) from exc
        except SecretResolutionError as exc:
            raise AIServiceUnavailableError(
                f"secret for provider {decision.provider_id!r} is not configured",
                request_id=ctx.request_id,
                metadata={"capability": capability,
                          "provider_id": decision.provider_id},
            ) from exc
        except GatewayError as exc:
            raise AIServiceError(
                self._safe_message(str(exc)),
                request_id=ctx.request_id,
                metadata={
                    "capability": capability,
                    "provider_id": decision.provider_id,
                    "model_id": decision.model_id,
                    "cause_error_code": exc.error_code,
                    "http_status": exc.metadata.get("http_status"),
                    "failure_stage": "PROVIDER_EXECUTION",
                },
            ) from exc

        # 3) 保留真实响应元数据，即使后续 JSON 解析失败也不丢失诊断证据。
        if execution_metadata is not None:
            execution_metadata.update({
                "provider_id": decision.provider_id,
                "model": decision.model_id,
                "finish_reason": response.finish_reason,
                "input_tokens": response.usage.input_tokens if response.usage else None,
                "output_tokens": response.usage.output_tokens if response.usage else None,
                "total_tokens": response.usage.total_tokens if response.usage else None,
            })

        # 4) Provider 明确拒绝时，即使 content 恰好是合法 JSON 也不得进入业务成功路径。
        if response.finish_reason == "content_filter":
            raise AIServiceError(
                "model refused to generate content",
                request_id=ctx.request_id,
                metadata={
                    "capability": capability,
                    "provider_id": decision.provider_id,
                    "model_id": decision.model_id,
                    "failure_stage": "PROVIDER_REFUSAL",
                },
            )

        # 5) 长度结束意味着业务 JSON 不完整；即使恰好可解析，也不得进入 Review。
        if response.finish_reason == "length":
            raise AIServiceError(
                "model response ended because of the output length limit",
                request_id=ctx.request_id,
                metadata={
                    "capability": capability,
                    "provider_id": decision.provider_id,
                    "model_id": decision.model_id,
                    "failure_stage": "RESPONSE_TRUNCATED",
                },
            )

        # 6) 强制 JSON 解析
        try:
            parsed = json.loads(self._strip_fences(response.content))
        except Exception as exc:
            raise AIServiceError(
                "model did not return valid JSON",
                request_id=ctx.request_id,
                metadata={
                    "capability": capability,
                    "provider_id": decision.provider_id,
                    "model_id": decision.model_id,
                    "failure_stage": "RESPONSE_JSON_PARSE",
                },
            ) from exc
        return parsed

    # ---------- 兼容桥（平台优先 → legacy 其次 → simulated 兜底） ----------

    def generate_with_fallback(
        self,
        capability: str,
        *,
        system_prompt: str = "",
        user_prompt: str = "",
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        legacy_chat_json: Optional[object] = None,
        request_id: Optional[str] = None,
        trace_id: Optional[str] = None,
        execution_metadata: Optional[dict] = None,
    ) -> dict:
        """业务统一 AI 入口：平台优先、legacy 其次、不可用则抛错。

        解析顺序：
          1. AI Platform 可用（is_available）→ 平台执行，返回 dict；
          2. 仅当平台在执行前不可用，且提供了 `legacy_chat_json`
             （通常为 `llm.chat_json`）→ 走 legacy 通道；
          3. 已尝试的平台执行失败时不得发起第二次 Provider 请求；
          4. 均不可用 → 抛 AIServiceUnavailableError，业务层回退 simulated。

        `legacy_chat_json` 的语义与 `llm.chat_json(system, user, max_tokens, temperature)`
        一致；legacy 通道失败视为不可用（不向上抛 legacy 异常原文）。
        """
        ctx_request_id = request_id or current_request_id() or str(uuid.uuid4())
        ctx_trace_id = trace_id or current_trace_id() or None
        # 1) 平台优先
        failure_stage = None
        failure_metadata = {}
        platform_attempted = self.is_available(capability)
        if platform_attempted:
            try:
                return self.generate(
                    capability,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    request_id=ctx_request_id,
                    trace_id=ctx_trace_id,
                    execution_metadata=execution_metadata,
                )
            except AIServiceError as exc:
                # 保留安全诊断字段；失败阶段的非空值同时封闭 legacy 回退。
                failure_stage = exc.metadata.get("failure_stage")
                failure_metadata = dict(exc.metadata)
                # 不透传异常原文，避免上游响应、prompt 或凭据泄漏。
                cause = exc.__cause__
                cause_error_code = exc.metadata.get("cause_error_code")
                http_status = exc.metadata.get("http_status")
                if isinstance(cause, GatewayError):
                    cause_error_code = cause_error_code or cause.error_code
                    http_status = http_status or cause.metadata.get("http_status")
                logger.warning(
                    "ai_platform_execution_failed request_id=%s capability=%s "
                    "provider=%s model=%s error_code=%s cause_error_code=%s "
                    "http_status=%s failure_stage=%s",
                    ctx_request_id, capability,
                    exc.metadata.get("provider_id"), exc.metadata.get("model_id"),
                    exc.error_code, cause_error_code or "UNKNOWN", http_status,
                    exc.metadata.get("failure_stage") or "UNKNOWN",
                )

        # 2) legacy 其次（由调用方注入，通常是 llm.chat_json）。
        # 只有尚未进入平台执行链时才可选择兼容通道；请求后的任何失败都终止。
        if legacy_chat_json is not None and not platform_attempted:
            try:
                legacy_kwargs = {}
                parameters = inspect.signature(legacy_chat_json).parameters
                if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
                    legacy_kwargs = {
                        "capability": capability, "execution_metadata": execution_metadata,
                    }
                else:
                    legacy_kwargs = {
                        key: value for key, value in (
                            ("capability", capability),
                            ("execution_metadata", execution_metadata),
                        ) if key in parameters
                    }
                result = legacy_chat_json(
                    system_prompt, user_prompt, max_tokens, temperature, **legacy_kwargs,
                )
                if execution_metadata is not None:
                    from llm import load_config

                    config = load_config()
                    execution_metadata.update({
                        "provider_id": str(config.get("provider") or "legacy"),
                        "model": str(config.get("model") or "legacy"),
                    })
                return result
            except Exception as exc:
                # 不透传上游原文；仅保留封闭失败阶段供持久化审计。
                failure_stage = getattr(exc, "failure_stage", None)

        # 3) 不可用
        raise AIServiceUnavailableError(
            f"AI unavailable for capability {capability!r} (platform+legacy both "
            "unavailable)",
            request_id=ctx_request_id,
            metadata={
                "capability": capability,
                "failure_stage": failure_stage,
                **failure_metadata,
            },
        )

    # ---------- 工具 ----------

    @staticmethod
    def _strip_fences(text: str) -> str:
        """剥掉 ```json ... ``` 围栏，返回可 json.loads 的文本。"""
        t = (text or "").strip()
        if t.startswith("```") and t.endswith("```"):
            first_nl = t.find("\n")
            if first_nl != -1:
                t = t[first_nl + 1:-3]
        return t.strip()

    @staticmethod
    def _safe_message(raw: str) -> str:
        """错误消息白名单化：只保留安全片段，避免透传上游回显的敏感内容。

        业务层会把异常消息写进 note；这里绝不包含 API Key / Authorization /
        prompt / 完整 payload。取原始消息前 160 个可打印字符。
        """
        cleaned = "".join(ch for ch in raw if ch.isprintable())[:160]
        return cleaned or "AI call failed"


# =====================================================================
# 装配工厂
# =====================================================================

def build_default_service(
    config_dir: Optional[object] = None,
    register_openai_adapter: bool = True,
    providers_file: Optional[str] = None,
    models_file: Optional[str] = None,
    routing_file: Optional[str] = None,
) -> AIService:
    """从 packages/config 装配默认 AIService。

    - 加载 Provider/Model Registry + routing（离线）；
    - 注册 OpenAI-Compatible Adapter（EnvSecretResolver + HttpxTransport）；
    - 返回就绪的 AIService 单例。

    V1.0-03-A：真实 Provider 配置通过环境变量驱动启用（默认仍用 example，
    不改变既有行为）：
        AI_PROVIDERS_FILE / AI_MODELS_FILE / AI_ROUTING_FILE
    指向 packages/config 下的真实配置文件（如 providers.json，含
    api_key_ref=env:... 的密钥引用，明文密钥禁止入库）。缺省回退 example。
    """
    settings = get_settings()
    providers_file = providers_file or settings.ai_providers_file
    models_file = models_file or settings.ai_models_file
    routing_file = routing_file or settings.ai_routing_file

    providers, models, routing = load_all(
        config_dir=config_dir,
        providers_file=providers_file,
        models_file=models_file,
        routing_file=routing_file,
    )
    resolver = EnvSecretResolver()
    runtime = ProviderAdapterRuntime()
    if register_openai_adapter:
        runtime.register(
            "openai_compat",
            OpenAICompatibleAdapter(HttpxTransport(), resolver),
        )
    return AIService(
        providers, models, routing, adapter_runtime=runtime, secret_resolver=resolver
    )


def get_service() -> AIService:
    """进程内懒单例（业务路由 import 后直接调用）。"""
    global _service
    if _service is None:
        _service = build_default_service()
    return _service


def reset_service() -> None:
    """重置单例（测试用）。"""
    global _service
    _service = None
