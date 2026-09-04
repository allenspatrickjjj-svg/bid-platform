"""Provider Adapter Runtime — 统一 Adapter 执行层（TASK-005）。

调用链（Gateway 注入后）：
    AIRequest → Gateway（校验+解析）→ resolved Provider/Model
    → ProviderAdapterRuntime.execute()
    → AdapterRegistry（按 Provider.adapter 分派，绝不按 provider_id）
    → ProviderAdapter（协议转换）→ Transport → External Provider

Runtime 职责：
    1. 根据 Provider.adapter 找到 Adapter；
    2. 验证 Adapter 是否可用（未注册 → AdapterUnavailableError）；
    3. 将统一 AIRequest + 已解析 Provider/Model 转给 Adapter；
    4. 捕获 Adapter 异常并统一映射为 AI Runtime 结构化错误；
    5. 返回标准 AIResponse。

Runtime 不负责：routing（属 Router）、业务逻辑、prompt 构造、
自动 Retry（属后续可靠性层）、Streaming。

边界规则：
- Runtime → Registry（构造时注入 AdapterRegistry）、Runtime → Adapter；
- Adapter 不允许访问 Registry（只处理传入对象）；
- Router 永远不能调用 Runtime（Router 只返回 RoutingDecision）；
- 日志只记录 request_id / trace_id / provider_id / model_id /
  adapter_type / duration / 成败，不记录 prompt 与 Secret。
"""
from __future__ import annotations

import logging
import time
from typing import List, Optional, Union

from ..entities import (
    AdapterType,
    AIRequest,
    AIResponse,
    Model,
    Provider,
    RequestContext,
)
from ..errors import (
    AdapterUnavailableError,
    AIExecutionError,
    GatewayError,
)
from ..gateway import AdapterRegistry

logger = logging.getLogger("ai.adapter_runtime")


class ProviderAdapterRuntime:
    """统一 Provider Adapter Runtime。

    组合 AdapterRegistry（内存型、确定性、重复注册即失败），
    对 Gateway 暴露 execute() 注入点；对装配代码暴露注册接口。
    Stateless、Business Agnostic、不做网络调用决策（网络只发生在
    Transport，由真实 Adapter 触发）。
    """

    def __init__(self, adapter_registry: Optional[AdapterRegistry] = None) -> None:
        self._registry = adapter_registry if adapter_registry is not None else AdapterRegistry()

    # ---------- Registry 委托接口（register / get / has / list / remove） ----------

    def register(
        self, adapter_type: Union[AdapterType, str], adapter: object
    ) -> None:
        """注册 Adapter（重复注册抛 InvalidConfigurationError，禁止静默覆盖）。"""
        self._registry.register(adapter_type, adapter)

    def get(self, adapter_type: Union[AdapterType, str]) -> object:
        """按 adapter 类型获取 Adapter；未注册抛 AdapterUnavailableError。"""
        return self._registry.get(adapter_type)

    def has(self, adapter_type: Union[AdapterType, str]) -> bool:
        return self._registry.has(adapter_type)

    def list(self) -> List[str]:
        """列出已注册 adapter 类型（注册顺序，确定性）。"""
        return self._registry.registered_types()

    def remove(self, adapter_type: Union[AdapterType, str]) -> None:
        """移除 Adapter；未注册抛 AdapterUnavailableError。"""
        self._registry.remove(adapter_type)

    # ---------- 主入口 ----------

    def execute(
        self,
        request: AIRequest,
        context: RequestContext,
        provider: Provider,
        model: Model,
    ) -> AIResponse:
        """按 Provider.adapter 分派并执行（只处理已解析的 Provider/Model）。"""
        started = time.perf_counter()
        adapter_type = provider.adapter
        try:
            adapter = self._registry.get(adapter_type)
        except AdapterUnavailableError as e:
            e.request_id = context.request_id
            self._log(context, provider, model, started, success=False,
                      error_code=e.error_code)
            raise

        try:
            response = adapter.generate(request, context, provider, model)
        except GatewayError as e:
            # 结构化错误：补齐 request_id / 安全 metadata 后上抛
            if e.request_id is None:
                e.request_id = context.request_id
            if not e.metadata.get("provider_id"):
                e.metadata.update({
                    "provider_id": provider.provider_id,
                    "model_id": model.model_id,
                    "adapter_type": adapter_type.value,
                })
            self._log(context, provider, model, started, success=False,
                      error_code=e.error_code)
            raise
        except Exception as exc:
            # 非结构化异常 → AIExecutionError（不携带异常原文，可能含敏感内容）
            self._log(context, provider, model, started, success=False,
                      error_code=AIExecutionError.error_code)
            raise AIExecutionError(
                f"adapter execution failed: {type(exc).__name__}",
                request_id=context.request_id,
                metadata={
                    "provider_id": provider.provider_id,
                    "model_id": model.model_id,
                    "adapter_type": adapter_type.value,
                },
            ) from exc

        self._log(context, provider, model, started, success=True)
        return response

    # ---------- 日志（仅元信息） ----------

    @staticmethod
    def _log(context: RequestContext, provider: Provider, model: Model,
             started: float, success: bool, error_code: Optional[str] = None) -> None:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        # 绝不记录 messages 内容、Secret、metadata 全文
        logger.info(
            "ai_adapter_runtime request_id=%s trace_id=%s provider=%s model=%s "
            "adapter_type=%s duration_ms=%s success=%s%s",
            context.request_id, context.trace_id, provider.provider_id,
            model.model_id, provider.adapter.value, duration_ms, success,
            "" if error_code is None else f" error_code={error_code}",
        )
