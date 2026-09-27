"""Dev-only E2E echo AI service — 离线确定性 AI，仅供 E2E 隔离 backend。

触发条件：``BID_AI_E2E_ECHO=1`` 且非生产环境（main.py 注入）。

定位与边界：
- 不进入生产；不改变 execution authority（不建第二套 AIJob / 不伪造 Executor）。
- 真实走 ``AIService → Router → Gateway → Adapter`` 链，**仅**把底层 Transport
  替换为内存 echo（零网络、确定性）。
- 用于浏览器 E2E 验证 PLATFORM_AI 真实执行闭环（建 AIJob → running →
  awaiting_review → 写结果），避免依赖真实 Provider 密钥 / 外部网络。
- 复用 packages/config 的**真实** providers/models/routing 配置，仅：
    * 清空所有 Provider 的 api_key_ref、强制 enabled=True（is_available 不再要求密钥）；
    * 强制所有 Model enabled（示例配置中 glm-4 等默认 disabled）；
    * 将 openai_compat adapter 绑定到 _EchoTransport。
"""
from __future__ import annotations

import json
from typing import Any, Dict

from ai.adapters import (
    EnvSecretResolver,
    OpenAICompatibleAdapter,
    ProviderAdapterRuntime,
)
from ai.adapters.transport import TransportResponse
from ai.config_loader import load_all
from ai.entities import Model, Provider
from ai.service import AIService


class _EchoTransport:
    """内存 echo transport：返回确定性 OpenAI 兼容响应，零网络。

    仅实现 Adapter 所需的 ``post`` 协议（HttpTransport Protocol 子集）；
    Adapter 拿到响应后走与真实网络相同的映射逻辑，AIService.generate 再
    json.loads 出结构化 dict —— 整条执行链与真实路径一致，仅网络被替换。
    """

    def post(
        self,
        url: str,
        headers: Dict[str, str],
        json_payload: Dict[str, Any],
        timeout_seconds: float,
    ) -> TransportResponse:
        content = json.dumps({"e2e_echo": True, "ok": True, "routed": True})
        body: Dict[str, Any] = {
            "choices": [
                {
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 10,
                "total_tokens": 20,
            },
        }
        return TransportResponse(
            status_code=200, text=json.dumps(body), json_body=body
        )


def build_e2e_echo_service() -> AIService:
    """装配离线 echo AIService（真实 config + 真实链 + 内存 echo transport）。"""
    provider_registry, model_registry, routing_config = load_all()

    # 清空 api_key_ref + 强制 enabled（Provider 为 frozen dataclass → 重建后覆盖）。
    for prov in list(provider_registry._providers.values()):
        rebuilt = Provider(
            provider_id=prov.provider_id,
            display_name=prov.display_name,
            adapter=prov.adapter,
            base_url=prov.base_url,
            api_key_ref="",
            enabled=True,
            capabilities=prov.capabilities,
            metadata=prov.metadata,
        )
        provider_registry._providers[prov.provider_id] = rebuilt

    # 强制所有 Model enabled（示例配置中 glm-4 等默认 disabled）。
    for mdl in list(model_registry._models.values()):
        if mdl.enabled:
            continue
        rebuilt = Model(
            model_id=mdl.model_id,
            provider_id=mdl.provider_id,
            display_name=mdl.display_name,
            enabled=True,
            capabilities=mdl.capabilities,
            context_window=mdl.context_window,
            max_output=mdl.max_output,
            cost_tier=mdl.cost_tier,
            quality_tier=mdl.quality_tier,
            latency_tier=mdl.latency_tier,
            input_cost=mdl.input_cost,
            output_cost=mdl.output_cost,
            tags=mdl.tags,
            metadata=mdl.metadata,
        )
        model_registry._models[mdl.model_id] = rebuilt

    runtime = ProviderAdapterRuntime()
    runtime.register(
        "openai_compat",
        OpenAICompatibleAdapter(_EchoTransport(), EnvSecretResolver()),
    )
    return AIService(
        provider_registry,
        model_registry,
        routing_config,
        adapter_runtime=runtime,
        secret_resolver=EnvSecretResolver(),
    )
