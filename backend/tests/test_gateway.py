"""Gateway 主流程测试：正常请求 / request_id / trace_id / 响应规范化 / 边界（TASK-003 §42）。"""
from __future__ import annotations

import pytest
from helpers import FakeProviderAdapter, GatewayFixture, make_message
from ai import (
    AIRequest,
    AIResponse,
    AIMessage,
    InvalidAIRequestError,
    RequestContext,
)


@pytest.fixture()
def env():
    return GatewayFixture()


def test_normal_request_returns_unified_response(env):
    resp = env.gateway.generate(env.request(capability="chat"))
    assert isinstance(resp, AIResponse)
    assert resp.request_id            # 必含
    assert resp.provider_id == "testprov"
    assert resp.model_id == "test-model"
    assert resp.content == "fake-model-response"
    assert resp.finish_reason == "stop"
    assert resp.usage is not None     # 来自 Fake Adapter 的显式测试数据
    assert resp.usage.total_tokens == 30


def test_request_id_auto_generated(env):
    resp = env.gateway.generate(env.request())  # 未提供 request_id
    assert resp.request_id


def test_request_id_preserved(env):
    resp = env.gateway.generate(env.request(request_id="req-001"))
    assert resp.request_id == "req-001"


def test_trace_id_generated_when_absent(env):
    resp = env.gateway.generate(env.request())
    assert resp.trace_id  # 未提供 → Gateway 生成


def test_trace_id_preserved_when_provided(env):
    resp = env.gateway.generate(env.request(trace_id="trace-abc"))
    assert resp.trace_id == "trace-abc"


def test_explicit_context_used(env):
    ctx = RequestContext(request_id="req-ctx-1", trace_id="trace-ctx-1", source="agent")
    resp = env.gateway.generate(env.request(context=ctx))
    assert resp.request_id == "req-ctx-1"
    assert resp.trace_id == "trace-ctx-1"
    # Adapter 收到的 context 保留了 source
    assert env.fake.calls[0]["context"].source == "agent"


def test_default_source_is_business(env):
    env.gateway.generate(env.request())
    assert env.fake.calls[0]["context"].source == "business"


def test_request_id_mismatch_between_request_and_context_rejected(env):
    ctx = RequestContext(request_id="req-A")
    req = env.request(request_id="req-B", context=ctx)
    with pytest.raises(InvalidAIRequestError, match="mismatch"):
        env.gateway.generate(req)


def test_default_timeout_applied(env):
    env.gateway.generate(env.request())  # 未指定 timeout
    assert env.fake.calls[0]["context"].timeout_seconds == 30


def test_request_timeout_overrides_default(env):
    env.gateway.generate(env.request(timeout_seconds=10))
    assert env.fake.calls[0]["context"].timeout_seconds == 10


def test_adapter_boundary_receives_resolved_entities(env):
    """Gateway → ProviderAdapter 边界：Adapter 收到已解析的 Provider/Model 实体。"""
    env.gateway.generate(env.request(capability="vision"))
    call = env.fake.calls[0]
    assert call["provider"].provider_id == "testprov"
    assert call["model"].model_id == "test-model"
    assert call["model"].provider_id == call["provider"].provider_id
    assert isinstance(call["request"], AIRequest)
    assert isinstance(call["context"], RequestContext)


def test_response_normalization_fills_identity_fields():
    """Adapter 返回最小响应时，Gateway 回填统一标识（不伪造 usage/cost）。"""
    minimal = AIResponse(content="raw")  # 无 request_id / provider_id / usage
    env = GatewayFixture(adapter=FakeProviderAdapter(response=minimal))
    resp = env.gateway.generate(env.request(request_id="req-norm"))
    assert resp.request_id == "req-norm"
    assert resp.provider_id == "testprov"
    assert resp.model_id == "test-model"
    assert resp.trace_id
    assert resp.usage is None           # 未伪造 usage
    assert resp.estimated_cost is None  # 未伪造 cost


def test_generate_rejects_non_ai_request(env):
    with pytest.raises(InvalidAIRequestError):
        env.gateway.generate("not-a-request")


def test_multiple_messages_passthrough(env):
    msgs = (
        AIMessage(role="system", content="You are a helpful assistant."),
        AIMessage(role="user", content="Hello"),
    )
    resp = env.gateway.generate(env.request(messages=msgs))
    assert resp.content == "fake-model-response"
    assert env.fake.calls[0]["request"].messages == msgs
    _ = make_message()  # helper 可用性
