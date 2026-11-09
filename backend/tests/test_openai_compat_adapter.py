"""TASK-005 Layer 4 测试 — OpenAI-Compatible Adapter（FakeHttpTransport，零网络）。"""
from __future__ import annotations

import pytest

from helpers import AdapterFixture, FakeHttpTransport, openai_body
from ai.adapters.transport import TransportResponse
from ai.entities import AIMessage, ToolChoiceFunction, ToolFunction, Usage
from ai.errors import (
    AdapterAuthenticationError,
    AdapterConfigurationError,
    AdapterRequestError,
    CapabilityNotSupportedError,
    InvalidAIRequestError,
    ProviderResponseError,
    ProviderUnavailableError,
    RateLimitError,
)


def _resp(body: dict, status: int = 200) -> TransportResponse:
    import json as _json
    return TransportResponse(status_code=status, text=_json.dumps(body), json_body=body)


class TestRequestMapping:

    def test_basic_chat_mapping(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        call = fx.transport.calls[0]
        assert call["url"] == "https://api.testprov.example/v1/chat/completions"
        assert call["headers"]["Authorization"] == "Bearer sk-fake-key"
        assert call["headers"]["Content-Type"] == "application/json"
        payload = call["json_payload"]
        assert payload["model"] == "test-model"
        assert payload["messages"] == [{"role": "user", "content": "你好"}]
        # 无可选字段时不发送 null
        assert "temperature" not in payload
        assert "max_tokens" not in payload
        assert "response_format" not in payload
        assert isinstance(response.content, str)

    def test_system_prompt_prepended(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        fx.adapter.generate(
            fx.request(system_prompt="你是投标助手"),
            fx.context(), fx.provider, fx.model,
        )
        messages = fx.transport.calls[0]["json_payload"]["messages"]
        assert messages[0] == {"role": "system", "content": "你是投标助手"}
        assert messages[1] == {"role": "user", "content": "你好"}

    def test_system_prompt_merged_with_existing_system(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        request = fx.request(
            system_prompt="统一系统指令",
            messages=(
                AIMessage(role="system", content="局部补充指令"),
                AIMessage(role="user", content="问题"),
            ),
        )
        fx.adapter.generate(request, fx.context(), fx.provider, fx.model)
        messages = fx.transport.calls[0]["json_payload"]["messages"]
        # 明确合并策略：唯一一条 system（快捷字段在前），无静默歧义
        assert len([m for m in messages if m["role"] == "system"]) == 1
        assert messages[0]["content"] == "统一系统指令\n\n局部补充指令"
        assert messages[1] == {"role": "user", "content": "问题"}

    def test_multiple_messages_preserved_in_order(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        request = fx.request(messages=(
            AIMessage(role="user", content="第一问"),
            AIMessage(role="assistant", content="第一答"),
            AIMessage(role="user", content="第二问"),
        ))
        fx.adapter.generate(request, fx.context(), fx.provider, fx.model)
        messages = fx.transport.calls[0]["json_payload"]["messages"]
        assert [m["content"] for m in messages] == ["第一问", "第一答", "第二问"]
        assert [m["role"] for m in messages] == ["user", "assistant", "user"]

    def test_optional_temperature_and_max_tokens(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        fx.adapter.generate(
            fx.request(temperature=0.3, max_tokens=1024),
            fx.context(), fx.provider, fx.model,
        )
        payload = fx.transport.calls[0]["json_payload"]
        assert payload["temperature"] == 0.3
        assert payload["max_tokens"] == 1024

    def test_response_format_text_omitted(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        fx.adapter.generate(
            fx.request(response_format="text"),
            fx.context(), fx.provider, fx.model,
        )
        assert "response_format" not in fx.transport.calls[0]["json_payload"]

    def test_response_format_json_mapped(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        fx.adapter.generate(
            fx.request(response_format="json"),
            fx.context(), fx.provider, fx.model,
        )
        payload = fx.transport.calls[0]["json_payload"]
        assert payload["response_format"] == {"type": "json_object"}

    def test_json_requires_json_mode_capability(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(model_overrides=dict(capabilities=("chat",)))
        with pytest.raises(CapabilityNotSupportedError):
            fx.adapter.generate(
                fx.request(response_format="json"),
                fx.context(), fx.provider, fx.model,
            )
        # 拒绝发生在发送之前
        assert fx.transport.calls == []

    def test_upstream_model_id_mapping_uses_provider_id_only_in_payload(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(model_overrides=dict(
            metadata={"upstream_model_id": "provider:model-id"}
        ))
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model,
        )
        payload = fx.transport.calls[0]["json_payload"]
        assert payload["model"] == "provider:model-id"
        # Registry / Router / Gateway / AIResponse 仍使用 schema-safe internal ID。
        assert response.model_id == "test-model"
        assert response.metadata["model_id"] == "test-model"

    def test_missing_upstream_model_id_keeps_internal_id(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model,
        )
        payload = fx.transport.calls[0]["json_payload"]
        assert payload["model"] == "test-model"
        assert response.model_id == "test-model"

    def test_invalid_upstream_model_id_mapping_fails_closed(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(model_overrides=dict(
            metadata={"upstream_model_id": "provider model id"}
        ))
        with pytest.raises(AdapterConfigurationError):
            fx.adapter.generate(
                fx.request(), fx.context(), fx.provider, fx.model,
            )
        assert fx.transport.calls == []

    def test_tools_omitted_keeps_original_payload(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model,
        )
        payload = fx.transport.calls[0]["json_payload"]
        assert "tools" not in payload
        assert "tool_choice" not in payload

    def test_valid_tools_and_forced_choice_are_emitted(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        tool = ToolFunction(
            name="report_bid_plan_readiness",
            description="Return a non-executing bid plan readiness probe",
            parameters={
                "type": "object",
                "properties": {"status": {"type": "string"}},
                "required": ["status"],
                "additionalProperties": False,
            },
        )
        fx = AdapterFixture()
        fx.adapter.generate(
            fx.request(
                tools=(tool,),
                tool_choice=ToolChoiceFunction(
                    function_name="report_bid_plan_readiness"
                ),
            ),
            fx.context(), fx.provider, fx.model,
        )
        payload = fx.transport.calls[0]["json_payload"]
        assert payload["tools"] == [tool.to_payload()]
        assert payload["tool_choice"] == {
            "type": "function",
            "function": {"name": "report_bid_plan_readiness"},
        }

    def test_invalid_tools_rejected_before_transport(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        with pytest.raises(InvalidAIRequestError):
            fx.adapter.generate(
                fx.request(tools=("not-a-tool",)),
                fx.context(), fx.provider, fx.model,
            )
        assert fx.transport.calls == []


class TestResponseNormalization:

    def test_tool_calls_response_structured(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = {
            "choices": [{
                "message": {
                    "content": None,
                    "tool_calls": [{
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "report_bid_plan_readiness",
                            "arguments": "{\"status\":\"READY\"}",
                        },
                    }],
                },
                "finish_reason": "tool_calls",
            }],
            "usage": {"prompt_tokens": 1, "completion_tokens": 2,
                      "total_tokens": 3},
        }
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model,
        )
        assert response.content == ""
        assert response.finish_reason == "tool_call"
        assert len(response.tool_calls) == 1
        call = response.tool_calls[0]
        assert call.id == "call_1"
        assert call.name == "report_bid_plan_readiness"
        assert call.arguments == {"status": "READY"}
        assert response.usage == Usage(input_tokens=1, output_tokens=2,
                                       total_tokens=3)
        # 不执行工具；仍只有一次 transport 调用。
        assert len(fx.transport.calls) == 1

    def test_malformed_tool_call_arguments_rejected(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = {
            "choices": [{
                "message": {
                    "content": None,
                    "tool_calls": [{
                        "id": "call_bad",
                        "type": "function",
                        "function": {
                            "name": "report_bid_plan_readiness",
                            "arguments": "{not-json",
                        },
                    }],
                },
                "finish_reason": "tool_calls",
            }],
        }
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        with pytest.raises(ProviderResponseError):
            fx.adapter.generate(
                fx.request(), fx.context(), fx.provider, fx.model,
            )
        assert len(fx.transport.calls) == 1

    def test_empty_content_with_tool_calls_allowed(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = {
            "choices": [{
                "message": {
                    "content": None,
                    "tool_calls": [{
                        "id": "call_empty",
                        "type": "function",
                        "function": {
                            "name": "noop",
                            "arguments": "{}",
                        },
                    }],
                },
                "finish_reason": "tool_calls",
            }],
        }
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model,
        )
        assert response.content == ""
        assert response.tool_calls[0].name == "noop"
        assert response.tool_calls[0].arguments == {}

    def test_usage_normalized(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = openai_body(usage={"prompt_tokens": 11, "completion_tokens": 22,
                                  "total_tokens": 33})
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        assert response.usage == Usage(input_tokens=11, output_tokens=22,
                                       total_tokens=33)

    def test_usage_extra_fields_in_metadata(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = openai_body(usage={"prompt_tokens": 1, "completion_tokens": 2,
                                  "total_tokens": 3, "reasoning_tokens": 9})
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        assert response.metadata["provider_usage_extra"] == {"reasoning_tokens": 9}

    def test_missing_usage_not_fabricated(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = openai_body(usage={})
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        assert response.usage is None

    def test_finish_reason_normalized(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        for raw, expected in [
            ("stop", "stop"), ("length", "length"),
            ("tool_calls", "tool_call"), ("content_filter", "content_filter"),
            ("weird_provider_reason", "unknown"),
        ]:
            body = openai_body(finish_reason=raw)
            fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
            response = fx.adapter.generate(
                fx.request(), fx.context(), fx.provider, fx.model
            )
            assert response.finish_reason == expected
            # 原始值始终保留在 metadata
            assert response.metadata["provider_finish_reason"] == raw

    def test_missing_usage_is_not_fabricated(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = openai_body()
        body.pop("usage")
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        assert response.usage is None

    @pytest.mark.parametrize("choice", [
        "invalid", {}, {"message": None}, {"message": {}},
        {"message": {"content": None}},
        {"message": {"content": ["not", "text"]}},
    ])
    def test_invalid_message_structure_fails_closed(self, monkeypatch, choice):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = openai_body()
        body["choices"] = [choice]
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        with pytest.raises(ProviderResponseError) as excinfo:
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)
        assert excinfo.value.metadata["provider_id"] == "testprov"
        assert "content" not in excinfo.value.metadata

    def test_refusal_is_normalized_without_synthesizing_content(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        body = openai_body(content="", finish_reason="content_filter")
        fx = AdapterFixture(transport=FakeHttpTransport(response=_resp(body)))
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        assert response.content == ""
        assert response.finish_reason == "content_filter"

    def test_response_identity_fields(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        response = fx.adapter.generate(
            fx.request(), fx.context(), fx.provider, fx.model
        )
        assert response.request_id == "req-test"
        assert response.trace_id == "trace-test"
        assert response.provider_id == "testprov"
        assert response.model_id == "test-model"
        assert response.estimated_cost is None  # 成本系统属后续 TASK


class TestProviderErrors:

    def _error_body(self, message="echoed prompt content 你好"):
        return {"error": {"type": "invalid_request_error", "message": message}}

    def test_401_authentication_error(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(transport=FakeHttpTransport(
            response=_resp(self._error_body(), status=401)))
        with pytest.raises(AdapterAuthenticationError) as excinfo:
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)
        assert excinfo.value.error_code == "AI_ADAPTER_AUTH_FAILED"
        assert excinfo.value.metadata["http_status"] == 401
        assert excinfo.value.metadata["provider_error_code"] == "invalid_request_error"

    def test_429_rate_limit_error(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(transport=FakeHttpTransport(
            response=_resp(self._error_body(), status=429)))
        with pytest.raises(RateLimitError):
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)

    def test_500_provider_unavailable(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(transport=FakeHttpTransport(
            response=_resp(self._error_body(), status=500)))
        with pytest.raises(ProviderUnavailableError):
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)

    def test_400_adapter_request_error(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(transport=FakeHttpTransport(
            response=_resp(self._error_body(), status=400)))
        with pytest.raises(AdapterRequestError):
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)

    def test_error_message_never_contains_provider_text(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        # Provider 错误 message 回显了 prompt —— 不得进入异常消息
        fx = AdapterFixture(transport=FakeHttpTransport(
            response=_resp(self._error_body(message="你的消息: 机密投标报价 12345"),
                           status=400)))
        with pytest.raises(AdapterRequestError) as excinfo:
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)
        assert "机密投标报价" not in str(excinfo.value)
        assert "你的消息" not in str(excinfo.value)

    def test_malformed_response_no_choices(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(transport=FakeHttpTransport(
            response=_resp({"id": "x"})))
        with pytest.raises(ProviderResponseError):
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)

    def test_malformed_response_not_json(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(transport=FakeHttpTransport(
            response=TransportResponse(status_code=200, text="not json")))
        with pytest.raises(ProviderResponseError):
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)


class TestConfiguration:

    def test_missing_base_url_rejected(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture(provider_overrides=dict(base_url=""))
        with pytest.raises(AdapterConfigurationError):
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)
        assert fx.transport.calls == []

    def test_empty_api_key_ref_means_no_auth_header(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        # 私有化端点可能无鉴权：api_key_ref 为空 → 不带 Authorization
        fx = AdapterFixture(provider_overrides=dict(api_key_ref=""))
        fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)
        assert "Authorization" not in fx.transport.calls[0]["headers"]

    def test_secret_resolution_failure(self, monkeypatch):
        monkeypatch.delenv("TEST_AI_API_KEY", raising=False)
        fx = AdapterFixture()
        from ai.errors import SecretResolutionError
        with pytest.raises(SecretResolutionError):
            fx.adapter.generate(fx.request(), fx.context(), fx.provider, fx.model)
        assert fx.transport.calls == []

    def test_timeout_uses_context_value(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        fx.adapter.generate(
            fx.request(), fx.context(timeout_seconds=77), fx.provider, fx.model
        )
        assert fx.transport.calls[0]["timeout_seconds"] == 77.0

    def test_timeout_falls_back_to_adapter_default(self, monkeypatch):
        monkeypatch.setenv("TEST_AI_API_KEY", "sk-fake-key")
        fx = AdapterFixture()
        fx.adapter.generate(
            fx.request(), fx.context(timeout_seconds=None), fx.provider, fx.model
        )
        assert fx.transport.calls[0]["timeout_seconds"] == 30.0
