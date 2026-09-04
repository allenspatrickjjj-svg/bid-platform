"""TASK-005 Layer 1 / 5 / 6 测试 — Adapter Registry + Runtime + Security + Gateway 集成。

零真实网络：所有 Provider 调用经 FakeHttpTransport 或 Fake Adapter。
"""
from __future__ import annotations

import logging

import pytest

from helpers import AdapterFixture, FakeHttpTransport, GatewayFixture, openai_body
from ai.adapters.runtime import ProviderAdapterRuntime
from ai.adapters.transport import TransportResponse
from ai.config_loader import load_all
from ai.entities import AdapterType, AIMessage, AIResponse, Usage
from ai.errors import (
    AdapterUnavailableError,
    AIExecutionError,
    GatewayError,
    InvalidConfigurationError,
    InvalidSecretReferenceError,
)
from ai.gateway import DefaultAIGateway


def _json_resp(body: dict, status: int = 200) -> TransportResponse:
    import json as _json
    return TransportResponse(status_code=status, text=_json.dumps(body), json_body=body)


class TestAdapterRegistryLayer:
    """Layer 1：Runtime 组合的 Adapter Registry（内存 / 确定性 / 无覆盖）。"""

    def test_register_and_get(self):
        runtime = ProviderAdapterRuntime()
        sentinel = object()
        runtime.register(AdapterType.OPENAI_COMPAT, sentinel)
        assert runtime.get(AdapterType.OPENAI_COMPAT) is sentinel
        assert runtime.get("openai_compat") is sentinel  # str 同样可查

    def test_duplicate_registration_fails(self):
        runtime = ProviderAdapterRuntime()
        runtime.register("openai_compat", object())
        with pytest.raises(InvalidConfigurationError):
            runtime.register("openai_compat", object())

    def test_missing_adapter_raises(self):
        runtime = ProviderAdapterRuntime()
        with pytest.raises(AdapterUnavailableError):
            runtime.get("anthropic")

    def test_remove_then_get_raises(self):
        runtime = ProviderAdapterRuntime()
        runtime.register("anthropic", object())
        runtime.remove("anthropic")
        assert not runtime.has("anthropic")
        with pytest.raises(AdapterUnavailableError):
            runtime.get("anthropic")

    def test_remove_missing_raises(self):
        runtime = ProviderAdapterRuntime()
        with pytest.raises(AdapterUnavailableError):
            runtime.remove("gemini")

    def test_list_registered_types(self):
        runtime = ProviderAdapterRuntime()
        assert runtime.list() == []
        runtime.register("openai_compat", object())
        runtime.register("custom", object())
        assert runtime.list() == ["openai_compat", "custom"]  # 注册顺序，确定性


class TestRuntimeLayer:
    """Layer 5：ProviderAdapterRuntime 执行与传播。"""

    @pytest.fixture()
    def fx(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-runtime-key")
        return AdapterFixture()

    def test_adapter_resolution_by_adapter_type(self, fx):
        # 分派依据是 Provider.adapter（openai_compat），不是 provider_id
        response = fx.runtime.execute(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        assert response.provider_id == "testprov"
        assert response.model_id == "test-model"
        assert len(fx.transport.calls) == 1

    def test_missing_adapter_type(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-runtime-key")
        fx = AdapterFixture(with_adapter=False)
        with pytest.raises(AdapterUnavailableError) as excinfo:
            fx.runtime.execute(fx.request(), fx.context(), fx.provider, fx.model)
        assert excinfo.value.request_id == "req-test"

    def test_request_id_propagation_to_errors(self, fx):
        fx.transport.fail_with = GatewayError("structured boom")
        with pytest.raises(GatewayError) as excinfo:
            fx.runtime.execute(fx.request(), fx.context(), fx.provider, fx.model)
        # Runtime 补齐 request_id / 安全 metadata
        assert excinfo.value.request_id == "req-test"
        assert excinfo.value.metadata["provider_id"] == "testprov"
        assert excinfo.value.metadata["model_id"] == "test-model"
        assert excinfo.value.metadata["adapter_type"] == "openai_compat"

    def test_unexpected_exception_wrapped_as_execution_error(self, fx):
        fx.transport.fail_with = RuntimeError("BOOM http://internal-url sk-key")
        with pytest.raises(AIExecutionError) as excinfo:
            fx.runtime.execute(fx.request(), fx.context(), fx.provider, fx.model)
        # 不携带异常原文（可能含 URL / 密钥 / payload）
        assert "BOOM" not in str(excinfo.value)
        assert "internal-url" not in str(excinfo.value)
        assert excinfo.value.metadata["adapter_type"] == "openai_compat"

    def test_request_and_trace_id_propagation_to_response(self, fx):
        response = fx.runtime.execute(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        assert response.request_id == "req-test"
        assert response.trace_id == "trace-test"

    def test_resolved_provider_model_passed_to_adapter(self, fx):
        class ProbeAdapter:
            def __init__(self):
                self.seen = None

            def generate(self, request, context, provider, model):
                self.seen = (provider, model)
                return AIResponse(content="ok")

        runtime = ProviderAdapterRuntime()
        runtime.register("openai_compat", ProbeAdapter())
        runtime.execute(fx.request(), fx.context(), fx.provider, fx.model)
        assert runtime.get("openai_compat").seen == (fx.provider, fx.model)

    def test_timeout_propagation_through_runtime(self, fx):
        fx.runtime.execute(
            fx.request(), fx.context(timeout_seconds=66), fx.provider, fx.model
        )
        assert fx.transport.calls[0]["timeout_seconds"] == 66.0

    def test_gateway_runtime_integration(self, monkeypatch):
        """Gateway（TASK-003）→ Runtime（TASK-005）→ Adapter → Fake Transport 全链路。"""
        # GatewayFixture 的 provider（make_provider 默认）引用 env:TEST_API_KEY
        monkeypatch.setenv("TEST_API_KEY", "sk-gw-integration")
        fx = AdapterFixture()
        gw_fx = GatewayFixture()
        gateway = DefaultAIGateway(
            gw_fx.providers, gw_fx.models, fx.runtime
        )
        response = gateway.generate(gw_fx.request())
        assert response.content == "hello from provider"
        assert response.provider_id == "testprov"
        assert response.model_id == "test-model"
        assert response.usage == Usage(input_tokens=10, output_tokens=20,
                                       total_tokens=30)
        assert response.request_id  # Gateway 回填


@pytest.fixture(scope="module")
def assembled_example_config():
    """example 配置 → (providers, models)（只加载一次，不发起真实请求）。"""
    providers, models, _routing = load_all()
    return providers, models


class TestExampleConfigMapping:
    """example 配置 → Adapter Type 映射验证（不发起真实请求）。"""

    def test_openai_compat_providers_resolve_to_same_adapter_type(
            self, assembled_example_config):
        providers, _ = assembled_example_config
        runtime = ProviderAdapterRuntime()
        runtime.register("openai_compat", object())
        # openai / deepseek / qwen / zhipu / kimi 全部映射到同一 Adapter
        for provider_id in ("openai", "deepseek", "qwen", "zhipu", "kimi"):
            provider = providers.get(provider_id)
            assert provider.adapter is AdapterType.OPENAI_COMPAT
            assert runtime.has(provider.adapter)

    def test_other_adapter_types_not_registered(self, assembled_example_config):
        providers, _ = assembled_example_config
        runtime = ProviderAdapterRuntime()  # 生产默认空
        for provider_id in ("anthropic", "gemini", "doubao", "lingxi", "relay",
                            "private"):
            provider = providers.get(provider_id)
            assert not runtime.has(provider.adapter)  # 未实现的真实 Adapter

    def test_example_api_key_refs_are_references_not_plaintext(
            self, assembled_example_config):
        providers, _ = assembled_example_config
        for provider in providers.list():
            # 全部是 env: 引用，绝不可能是明文（实体层也强制校验）
            assert provider.api_key_ref == "" or \
                provider.api_key_ref.startswith("env:")


class TestSecurityLayer:
    """Layer 6：安全边界（Secret / prompt / Authorization 不泄露）。"""

    def test_secret_never_in_logs(self, monkeypatch, caplog):
        monkeypatch.setenv("TEST_API_KEY", "sk-super-secret-9999")
        fx = AdapterFixture()
        gw_fx = GatewayFixture()
        gateway = DefaultAIGateway(gw_fx.providers, gw_fx.models, fx.runtime)
        with caplog.at_level(logging.INFO, logger="ai.gateway"):
            with caplog.at_level(logging.INFO, logger="ai.adapter_runtime"):
                gateway.generate(gw_fx.request())
        full_log = caplog.text
        assert "sk-super-secret-9999" not in full_log
        # 日志确实产生了（证明断言有效）
        assert "ai_gateway" in full_log or "ai_adapter_runtime" in full_log

    def test_prompt_never_in_errors_or_logs(self, monkeypatch, caplog):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-secret")
        fx = AdapterFixture(transport=FakeHttpTransport(
            response=_json_resp({"error": {"type": "x"}}, status=500)))
        secret_prompt = "机密投标策略XYZ"
        request = fx.request(messages=(AIMessage(role="user", content=secret_prompt),))
        with caplog.at_level(logging.INFO, logger="ai.adapter_runtime"):
            with pytest.raises(GatewayError):
                fx.runtime.execute(request, fx.context(), fx.provider, fx.model)
        assert secret_prompt not in caplog.text

    def test_authorization_header_never_in_errors(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-secret-in-header")
        # 传输层异常：消息不含 headers
        import httpx
        from ai.adapters.transport import HttpxTransport
        from ai.errors import TransportError

        def handler(request):
            raise httpx.ConnectError("boom headers={'Authorization': 'Bearer sk-x'}")

        original_client = httpx.Client

        def patched(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return original_client(*args, **kwargs)

        httpx.Client = patched
        try:
            with pytest.raises(TransportError) as excinfo:
                HttpxTransport().post("https://x.example/v1/y", {}, {}, 1.0)
        finally:
            httpx.Client = original_client
        assert "sk-secret-in-header" not in str(excinfo.value)
        assert "Authorization" not in str(excinfo.value)

    def test_plaintext_api_key_rejected_at_entity_level(self):
        from ai.entities import Provider
        with pytest.raises(InvalidSecretReferenceError):
            Provider(
                provider_id="bad",
                display_name="Bad",
                adapter=AdapterType.OPENAI_COMPAT,
                api_key_ref="sk-plaintext-abc123",
            )

    def test_adapter_does_not_access_registry(self):
        """架构边界：Adapter 模块不 import Registry（静态检查）。"""
        import inspect
        from ai.adapters import openai_compat
        source = inspect.getsource(openai_compat)
        assert "from ..provider_registry" not in source
        assert "from ..model_registry" not in source
        assert "import ..provider_registry" not in source

    def test_no_real_network_in_adapter_tests(self):
        """FakeHttpTransport 不产生任何 httpx 调用（calls 记录即为全部行为）。"""
        transport = FakeHttpTransport()
        transport.post("https://never-called.example/x", {}, {}, 1.0)
        assert len(transport.calls) == 1  # 行为完全在内存内
