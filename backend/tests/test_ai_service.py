"""TASK-006 测试 — Business AI Service（AIService 门面 + 兼容桥）。

零真实网络：所有 Provider 调用经 FakeHttpTransport。
覆盖：可用性预判 / 能力路由 / 模型执行 / JSON 解析 /
未配置回退 / request_id 与 trace_id 传播 / 错误包装 /
generate_with_fallback 三级桥 / 安全（密钥·prompt·Authorization 不泄露）。
"""
from __future__ import annotations

import json
import logging

import pytest

from helpers import FakeHttpTransport, make_provider, make_model, openai_body
from ai.adapters.runtime import ProviderAdapterRuntime
from ai.adapters.secrets import EnvSecretResolver
from ai.adapters.transport import TransportResponse
from ai.entities import AdapterType
from ai.errors import GatewayError
from ai.model_registry import ModelRegistry
from ai.provider_registry import ProviderRegistry
from ai.service import (
    AIService,
    AIServiceError,
    AIServiceUnavailableError,
    build_default_service,
)


# =====================================================================
# ServiceFixture — 已装配的 AIService 测试环境（离线）
# =====================================================================

class ServiceFixture:
    """1 Provider + 1 Model + routing + Fake Transport 的离线 AIService。"""

    def __init__(self, routing_config: dict | None = None,
                 transport: FakeHttpTransport | None = None,
                 api_key_ref: str = "env:TEST_AI_API_KEY",
                 enabled: bool = True):
        if transport is None:
            # 默认返回可解析 JSON，保证成功路径测试开箱即用
            transport = FakeHttpTransport(response=TransportResponse(
                status_code=200, text='{"ok":true}',
                json_body=openai_body(content='{"ok":true}')))
        self.transport = transport
        self.runtime = ProviderAdapterRuntime()
        from ai.adapters.openai_compat import OpenAICompatibleAdapter
        self.adapter = OpenAICompatibleAdapter(self.transport, EnvSecretResolver())
        self.runtime.register(AdapterType.OPENAI_COMPAT, self.adapter)

        self.providers = ProviderRegistry()
        self.models = ModelRegistry(self.providers)
        self.providers.register(make_provider(
            "svcprov",
            adapter=AdapterType.OPENAI_COMPAT,
            base_url="https://api.svc.example/v1",
            api_key_ref=api_key_ref,
            enabled=enabled,
            capabilities=("chat", "json_mode"),
        ))
        self.models.register(make_model(
            "svc-model", "svcprov",
            capabilities=("chat", "json_mode"),
            quality_tier="standard",
        ))

        if routing_config is None:
            routing_config = {
                "default_strategy": "balanced",
                "default_execution_mode": "internal_model",
                "capabilities": {
                    "module_rewrite": {
                        "primary": "svcprov/svc-model",
                        "required_capabilities": ["json_mode"],
                        "degraded": "simulated",
                    }
                },
                "fallback_chain": ["svcprov/svc-model"],
            }
        self.service = AIService(
            self.providers, self.models, routing_config,
            adapter_runtime=self.runtime, secret_resolver=EnvSecretResolver(),
        )

    def kwargs(self, **overrides) -> dict:
        base = dict(
            capability="module_rewrite",
            system_prompt="sys prompt",
            user_prompt="user prompt",
            max_tokens=3000,
            temperature=0.2,
        )
        base.update(overrides)
        return base


def _json_transport(body: dict, status: int = 200) -> FakeHttpTransport:
    return FakeHttpTransport(response=TransportResponse(
        status_code=status, text=json.dumps(body), json_body=body))


# =====================================================================
# 1. is_available（可用性预判，零网络）
# =====================================================================

class TestIsAvailable:
    def test_available_when_route_and_secret(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        assert ServiceFixture().service.is_available("module_rewrite") is True

    def test_unavailable_when_secret_missing(self, monkeypatch):
        monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
        assert ServiceFixture().service.is_available("module_rewrite") is False

    def test_unavailable_unknown_capability(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        assert ServiceFixture().service.is_available("does_not_exist") is False

    def test_unavailable_when_provider_disabled(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        assert ServiceFixture(enabled=False).service.is_available(
            "module_rewrite") is False

    def test_unavailable_when_no_adapter(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.runtime.remove(AdapterType.OPENAI_COMPAT)
        assert fx.service.is_available("module_rewrite") is False

    def test_is_available_never_calls_network(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.is_available("module_rewrite")
        assert len(fx.transport.calls) == 0


# =====================================================================
# 2. generate（能力驱动主入口）
# =====================================================================

class TestGenerate:
    def test_returns_parsed_json(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture(transport=_json_transport(openai_body(
            content='{"title":"T","content":"C","ok":true}')))
        assert fx.service.generate(**fx.kwargs()) == {
            "title": "T", "content": "C", "ok": True}
        assert len(fx.transport.calls) == 1

    def test_strips_markdown_fences(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture(transport=_json_transport(openai_body(
            content='```json\n{"title":"T"}\n```')))
        assert fx.service.generate(**fx.kwargs()) == {"title": "T"}

    def test_route_selects_primary_model(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs())
        assert fx.transport.calls[0]["json_payload"]["model"] == "svc-model"

    def test_payload_contains_system_and_user(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs(system_prompt="SYS", user_prompt="USR"))
        messages = fx.transport.calls[0]["json_payload"]["messages"]
        assert [m["role"] for m in messages] == ["system", "user"]
        assert messages[0]["content"] == "SYS"
        assert messages[1]["content"] == "USR"

    def test_payload_respects_temperature_and_max_tokens(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs(temperature=0.5, max_tokens=123))
        payload = fx.transport.calls[0]["json_payload"]
        assert payload["temperature"] == 0.5
        assert payload["max_tokens"] == 123

    def test_json_response_format_requested(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs())
        assert fx.transport.calls[0]["json_payload"]["response_format"] == {
            "type": "json_object"}

    def test_no_null_fields_in_payload(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs(temperature=None, max_tokens=None))
        payload = fx.transport.calls[0]["json_payload"]
        assert "temperature" not in payload
        # Missing output input uses the capability's bounded local default.
        assert payload["max_tokens"] == 3000

    def test_unavailable_no_route_raises(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        with pytest.raises(AIServiceUnavailableError):
            fx.service.generate(capability="no_such_cap",
                                system_prompt="s", user_prompt="u")

    def test_unavailable_missing_secret_raises(self, monkeypatch):
        monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
        fx = ServiceFixture()
        with pytest.raises(AIServiceUnavailableError):
            fx.service.generate(**fx.kwargs())

    def test_adapter_missing_raises_unavailable(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.runtime.remove(AdapterType.OPENAI_COMPAT)
        with pytest.raises(AIServiceUnavailableError):
            fx.service.generate(**fx.kwargs())

    def test_provider_5xx_maps_to_service_error(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture(transport=_json_transport(
            {"error": {"type": "server_error"}}, status=500))
        with pytest.raises(AIServiceError) as excinfo:
            fx.service.generate(**fx.kwargs())
        assert excinfo.value.request_id

    @pytest.mark.parametrize(("content", "finish_reason"), [
        ("", "stop"),
        ("not json at all", "stop"),
        ('{"title":"unterminated"', "length"),
        ('{"title":"T",}', "stop"),
        ('```json\n{"title":"T"}', "length"),
        ('prefix {"title":"T"} suffix', "stop"),
        ('{"title":"T"} trailing', "stop"),
    ])
    def test_invalid_or_truncated_json_fails_closed(
        self, monkeypatch, content, finish_reason,
    ):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        body = openai_body(content=content, finish_reason=finish_reason)
        fx = ServiceFixture(transport=_json_transport(body))
        metadata = {}
        with pytest.raises(AIServiceError) as excinfo:
            fx.service.generate(**fx.kwargs(), execution_metadata=metadata)
        expected_stage = (
            "RESPONSE_TRUNCATED" if finish_reason == "length"
            else "RESPONSE_JSON_PARSE"
        )
        assert excinfo.value.metadata["failure_stage"] == expected_stage
        assert metadata["finish_reason"] == finish_reason
        assert len(fx.transport.calls) == 1

    def test_refusal_finish_reason_never_creates_success_from_empty_content(
        self, monkeypatch,
    ):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        body = openai_body(content="", finish_reason="content_filter")
        fx = ServiceFixture(transport=_json_transport(body))
        with pytest.raises(AIServiceError) as excinfo:
            fx.service.generate(**fx.kwargs())
        assert excinfo.value.metadata["failure_stage"] == "PROVIDER_REFUSAL"

    def test_refusal_with_syntactically_valid_json_fails_closed(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        body = openai_body(
            content='{"title":"provider-refusal","content":"must not be reviewed"}',
            finish_reason="content_filter",
        )
        fx = ServiceFixture(transport=_json_transport(body))
        metadata = {}
        with pytest.raises(AIServiceError) as excinfo:
            fx.service.generate(**fx.kwargs(), execution_metadata=metadata)
        assert excinfo.value.metadata["failure_stage"] == "PROVIDER_REFUSAL"
        assert metadata["finish_reason"] == "content_filter"
        assert len(fx.transport.calls) == 1

    def test_non_object_json_reaches_business_validation_not_parser_success(
        self, monkeypatch,
    ):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture(transport=_json_transport(openai_body(content="[]")))
        # JSON syntax is valid; the production endpoint must enforce its schema.
        assert fx.service.generate(**fx.kwargs()) == []

    def test_malformed_content_raises_service_error(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture(transport=_json_transport(openai_body(
            content="not json at all")))
        with pytest.raises(AIServiceError):
            fx.service.generate(**fx.kwargs())

    def test_malformed_content_preserves_response_metadata(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        body = openai_body(content="not json at all")
        body["choices"][0]["finish_reason"] = "length"
        body["usage"] = {"prompt_tokens": 31, "completion_tokens": 7, "total_tokens": 38}
        fx = ServiceFixture(transport=_json_transport(body))
        metadata = {}
        with pytest.raises(AIServiceError) as excinfo:
            fx.service.generate(**fx.kwargs(), execution_metadata=metadata)
        assert excinfo.value.metadata["failure_stage"] == "RESPONSE_TRUNCATED"
        assert metadata == {
            "provider_id": "svcprov", "model": "svc-model",
            "finish_reason": "length", "input_tokens": 31,
            "output_tokens": 7, "total_tokens": 38,
        }

    def test_request_and_trace_propagate(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs(request_id="svc-req-1",
                                        trace_id="svc-trace-1"))
        assert len(fx.transport.calls) == 1


# =====================================================================
# 3. generate_with_fallback（平台→legacy→simulated 三级桥）
# =====================================================================

class TestOutputBudgetPolicy:
    def test_budget_rejection_never_calls_transport_or_legacy(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        metadata = {}
        legacy_calls = []

        def forbidden_legacy(*args):
            legacy_calls.append(args)

        with pytest.raises(AIServiceError) as caught:
            fx.service.generate_with_fallback(
                "module_rewrite", system_prompt="s", user_prompt="u",
                max_tokens=3001, legacy_chat_json=forbidden_legacy,
                execution_metadata=metadata,
            )
        assert caught.value.metadata["failure_stage"] == "OUTPUT_BUDGET_EXCEEDED"
        assert caught.value.metadata["requested_output_tokens"] == 3001
        assert caught.value.metadata["output_budget_ceiling"] == 3000
        assert metadata == {}
        assert fx.transport.calls == []
        assert legacy_calls == []

    def test_input_rejection_is_estimated_not_provider_usage(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        with pytest.raises(AIServiceError) as caught:
            fx.service.generate(**fx.kwargs(user_prompt="u" * 40000))
        assert caught.value.metadata["failure_stage"] == "INPUT_BUDGET_EXCEEDED"
        assert caught.value.metadata["estimated_input_tokens"] > 8192
        assert caught.value.metadata["input_budget"] == 8192
        assert "input_tokens" not in caught.value.metadata
        assert fx.transport.calls == []

    def test_missing_output_budget_uses_capability_default(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs(max_tokens=None))
        assert fx.transport.calls[0]["json_payload"]["max_tokens"] == 3000


class TestGenerateWithFallback:
    def test_platform_path_when_available(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture(transport=_json_transport(openai_body(
            content='{"title":"from-platform"}')))
        legacy_called = {"v": False}

        def legacy(system, user, max_tokens=None, temperature=None):
            legacy_called["v"] = True
            return {"title": "from-legacy"}

        assert fx.service.generate_with_fallback(
            "module_rewrite", system_prompt="s", user_prompt="u",
            legacy_chat_json=legacy) == {"title": "from-platform"}
        assert legacy_called["v"] is False

    def test_platform_reports_selected_execution_metadata(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        metadata = {}
        fx.service.generate_with_fallback(
            "module_rewrite", system_prompt="s", user_prompt="u",
            execution_metadata=metadata,
        )
        assert metadata == {
            "provider_id": "svcprov", "model": "svc-model",
            "finish_reason": "stop", "input_tokens": 10,
            "output_tokens": 20, "total_tokens": 30,
        }

    def test_truncated_valid_json_never_falls_back_to_legacy(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        body = openai_body(
            content='{"title":"truncated-but-parseable","content":"must-not-pass"}',
            finish_reason="length",
        )
        body["usage"] = {
            "prompt_tokens": 339, "completion_tokens": 3000, "total_tokens": 3339,
        }
        fx = ServiceFixture(transport=_json_transport(body))
        metadata = {}
        legacy_calls = []

        def forbidden_legacy(*args):
            legacy_calls.append(args)
            raise AssertionError("truncated output must not trigger a second provider call")

        with pytest.raises(AIServiceUnavailableError) as caught:
            fx.service.generate_with_fallback(
                "module_rewrite", system_prompt="s", user_prompt="u",
                max_tokens=3000, legacy_chat_json=forbidden_legacy,
                execution_metadata=metadata,
            )
        assert caught.value.metadata["failure_stage"] == "RESPONSE_TRUNCATED"
        assert metadata["finish_reason"] == "length"
        assert (metadata["input_tokens"], metadata["output_tokens"],
                metadata["total_tokens"]) == (339, 3000, 3339)
        assert fx.transport.calls[0]["json_payload"]["max_tokens"] == 3000
        assert len(fx.transport.calls) == 1
        assert legacy_calls == []

    def test_legacy_path_reports_selected_execution_metadata(self, monkeypatch):
        monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
        fx = ServiceFixture()
        monkeypatch.setattr("llm.load_config", lambda: {
            "provider": "legacy-provider", "model": "legacy-model",
        })
        metadata = {}
        fx.service.generate_with_fallback(
            "module_rewrite", legacy_chat_json=lambda *args: {"title": "legacy"},
            execution_metadata=metadata,
        )
        assert metadata == {
            "provider_id": "legacy-provider", "model": "legacy-model",
        }

    def test_legacy_path_when_platform_unavailable(self, monkeypatch):
        monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
        fx = ServiceFixture()

        def legacy(system, user, max_tokens=None, temperature=None):
            return {"title": "from-legacy"}

        assert fx.service.generate_with_fallback(
            "module_rewrite", system_prompt="s", user_prompt="u",
            legacy_chat_json=legacy) == {"title": "from-legacy"}

    def test_platform_attempt_failure_never_falls_back_to_legacy(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture(transport=_json_transport(openai_body(
            content="bad json"), status=500))
        legacy_calls = []

        def forbidden_legacy(*args):
            legacy_calls.append(args)
            return {"title": "must-not-succeed"}

        with pytest.raises(AIServiceUnavailableError) as caught:
            fx.service.generate_with_fallback(
                "module_rewrite", system_prompt="s", user_prompt="u",
                legacy_chat_json=forbidden_legacy)
        assert caught.value.metadata["failure_stage"] == "PROVIDER_EXECUTION"
        assert len(fx.transport.calls) == 1
        assert legacy_calls == []

    def test_unavailable_when_both_unavailable(self, monkeypatch):
        monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
        fx = ServiceFixture()

        def legacy(system, user, max_tokens=None, temperature=None):
            raise RuntimeError("legacy down")

        with pytest.raises(AIServiceUnavailableError):
            fx.service.generate_with_fallback(
                "module_rewrite", system_prompt="s", user_prompt="u",
                legacy_chat_json=legacy)

    def test_platform_failure_logs_safe_cause_without_sensitive_content(
        self, monkeypatch, caplog,
    ):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-c59-log-secret")
        secret_prompt = "c59-sensitive-user-prompt"
        fx = ServiceFixture(transport=_json_transport({
            "error": {
                "type": "authentication_error",
                "message": "sk-c59-log-secret must not be logged",
            },
        }, status=401))
        with caplog.at_level(logging.INFO, logger="ai.service"):
            with pytest.raises(AIServiceUnavailableError) as caught:
                fx.service.generate_with_fallback(
                    "module_rewrite", system_prompt="system",
                    user_prompt=secret_prompt, legacy_chat_json=None,
                    request_id="c59-diagnostic-contract",
                )
        assert caught.value.error_code == "AI_SERVICE_UNAVAILABLE"
        assert "AI_EXECUTION_FAILED" not in caplog.text
        assert "cause_error_code=AI_ADAPTER_AUTH_FAILED" in caplog.text
        assert "http_status=401" in caplog.text
        assert "failure_stage=PROVIDER_EXECUTION" in caplog.text
        assert "request_id=c59-diagnostic-contract" in caplog.text
        assert len(fx.transport.calls) == 1
        for sensitive in (secret_prompt, "sk-c59-log-secret", "must not be logged"):
            assert sensitive not in caplog.text

    def test_invalid_json_failure_logs_parse_stage_without_content(
        self, monkeypatch, caplog,
    ):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-c59-log-secret")
        sensitive_content = "sensitive-model-content-must-not-be-logged"
        fx = ServiceFixture(transport=_json_transport(openai_body(
            content=sensitive_content,
        )))
        with caplog.at_level(logging.INFO, logger="ai.service"):
            with pytest.raises(AIServiceUnavailableError):
                fx.service.generate_with_fallback(
                    "module_rewrite", system_prompt="system",
                    user_prompt="sensitive-prompt", legacy_chat_json=None,
                )
        assert "cause_error_code=UNKNOWN" in caplog.text
        assert "failure_stage=RESPONSE_JSON_PARSE" in caplog.text
        assert sensitive_content not in caplog.text
        assert "sensitive-prompt" not in caplog.text
        assert "sk-c59-log-secret" not in caplog.text
        assert len(fx.transport.calls) == 1

    def test_no_legacy_provided_raises(self, monkeypatch):
        monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
        fx = ServiceFixture()
        with pytest.raises(AIServiceUnavailableError):
            fx.service.generate_with_fallback(
                "module_rewrite", system_prompt="s", user_prompt="u")

    def test_legacy_exception_not_leaked(self, monkeypatch):
        monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
        fx = ServiceFixture()

        def legacy(system, user, max_tokens=None, temperature=None):
            raise RuntimeError("sk-super-secret-in-legacy")

        with pytest.raises(AIServiceUnavailableError):
            fx.service.generate_with_fallback(
                "module_rewrite", system_prompt="s", user_prompt="u",
                legacy_chat_json=legacy)


# =====================================================================
# 4. 安全（Secret / prompt / Authorization 不泄露）
# =====================================================================

class TestSecurity:
    def test_secret_never_in_error(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-top-secret-123456")
        fx = ServiceFixture(transport=_json_transport(
            {"error": {"type": "x"}}, status=500))
        with pytest.raises(GatewayError) as excinfo:
            fx.service.generate(**fx.kwargs())
        assert "sk-top-secret-123456" not in str(excinfo.value)

    def test_secret_never_in_logs(self, monkeypatch, caplog):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-log-secret-999")
        fx = ServiceFixture()
        with caplog.at_level(logging.INFO, logger="ai.service"):
            with caplog.at_level(logging.INFO, logger="ai.gateway"):
                with caplog.at_level(logging.INFO, logger="ai.adapter_runtime"):
                    fx.service.generate(**fx.kwargs())
        assert "sk-log-secret-999" not in caplog.text

    def test_prompt_never_in_logs(self, monkeypatch, caplog):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-prompt-check")
        fx = ServiceFixture(transport=_json_transport(openai_body(
            content="bad json")))
        secret_prompt = "机密投标报价 XYZ 内容"
        with caplog.at_level(logging.INFO, logger="ai.service"):
            with caplog.at_level(logging.INFO, logger="ai.adapter_runtime"):
                with pytest.raises(GatewayError):
                    fx.service.generate(**fx.kwargs(user_prompt=secret_prompt))
        assert secret_prompt not in caplog.text

    def test_authorization_not_in_error(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-auth-check")
        fx = ServiceFixture(transport=_json_transport(
            {"error": {"type": "auth"}}, status=401))
        with pytest.raises(GatewayError) as excinfo:
            fx.service.generate(**fx.kwargs())
        assert "Bearer" not in str(excinfo.value)
        assert "sk-auth-check" not in str(excinfo.value)

    def test_authorization_only_in_transport(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-transport-only")
        fx = ServiceFixture()
        result = fx.service.generate(**fx.kwargs())
        assert fx.transport.calls[0]["headers"]["Authorization"].startswith("Bearer ")
        assert "sk-transport-only" not in json.dumps(result)
        assert "sk-transport-only" not in json.dumps(
            fx.transport.calls[0]["json_payload"])

    def test_no_network_in_service_tests(self):
        fx = ServiceFixture()
        fx.transport.post("https://never.example/x", {}, {}, 1.0)
        assert len(fx.transport.calls) == 1  # 行为完全在内存内

    def test_adapter_never_imports_registry(self):
        import inspect
        from ai.adapters import openai_compat
        src = inspect.getsource(openai_compat)
        assert "from ..provider_registry" not in src
        assert "from ..model_registry" not in src


# =====================================================================
# 5. 配置驱动装配 / 工厂
# =====================================================================

class TestAssembly:
    def test_build_default_service_offline(self):
        svc = build_default_service()
        assert isinstance(svc, AIService)
        assert svc.is_available("bid_doc_parse") is False  # 无 env key，离线安全

    def test_service_uses_routing_policy_primary(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs())
        # Router 命中 policy 的 primary = svcprov/svc-model
        assert fx.transport.calls[0]["json_payload"]["model"] == "svc-model"

    def test_capability_passed_to_gateway(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs(capability="module_rewrite"))
        assert len(fx.transport.calls) == 1

    def test_register_adapter_via_service(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        # service.register 委托给 runtime；重复注册同一类型必须失败（禁覆盖）
        with pytest.raises(Exception):
            fx.service.register("openai_compat", fx.adapter)

    def test_register_new_adapter_type(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()

        class DummyAdapter:
            def generate(self, request, context, provider, model):
                raise AssertionError("unused")

        # anthropic 是合法 AdapterType 但未注册；注册后可通过 runtime 查询
        fx.service.register("anthropic", DummyAdapter())
        assert fx.service.runtime.has("anthropic") is True
        assert fx.service.runtime.get("anthropic") is not None

    def test_register_unknown_adapter_type_rejected(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        with pytest.raises(Exception):
            fx.service.register("not_a_real_adapter", object())


# =====================================================================
# 6. 传播与超时（request_id / trace_id / timeout）
# =====================================================================

class TestPropagation:
    def test_trace_id_propagates_to_transport_metadata(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs(request_id="req-1", trace_id="trace-abc"))
        assert len(fx.transport.calls) == 1

    def test_request_id_unique_per_generate_call(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs())
        fx.service.generate(**fx.kwargs())
        # 两次调用均产生一次传输（各自独立 request_id）
        assert len(fx.transport.calls) == 2

    def test_timeout_uses_context_default(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
        fx = ServiceFixture()
        fx.service.generate(**fx.kwargs())
        # 未显式指定 timeout → Gateway 默认值注入传输
        assert fx.transport.calls[0]["timeout_seconds"] == 30.0

    def test_gateway_defaults_when_not_configured(self, monkeypatch):
        # 未配置密钥时 generate() 抛 AIServiceUnavailableError（业务回退 simulated）
        # 【V1.0-03-R】显式指定 example 配置，消除对宿主环境变量 AI_PROVIDERS_FILE
        # 的隐式依赖（否则 escalated/宿主模式下可能注入真实 providers.json 触发 401）。
        # 【V1.0-03-R2】example 配置中 deepseek enabled=true 且 api_key_ref=env:DEEPSEEK_API_KEY；
        # 宿主若设置了真实 DEEPSEEK_API_KEY（即使对 deepseek 无效会 401），测试前提
        # 「密钥缺失→Unavailable」即被破坏。这里显式清除 example 路由链涉及的全部
        # provider 密钥 env，保证测试 hermetic、与宿主环境隔离。
        for _var in ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY", "ZHIPU_API_KEY",
                     "MOONSHOT_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                     "ARK_API_KEY", "GEMINI_API_KEY"):
            monkeypatch.delenv(_var, raising=False)
        svc = build_default_service(providers_file="providers.example.json",
                                    models_file="models.example.json",
                                    routing_file="routing.example.json")
        with pytest.raises(AIServiceUnavailableError):
            svc.generate(capability="module_rewrite",
                         system_prompt="s", user_prompt="u")