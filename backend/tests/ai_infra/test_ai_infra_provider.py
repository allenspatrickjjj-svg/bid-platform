"""ai_infra — Provider 接口与 MockProvider（Phase 9 / 覆盖点 1）。

零网络、零 DB：仅实例化协议/ABC/MockProvider 并断言行为。
"""
import pytest

from ai_infra import (
    AIExecutionContext,
    AIInfraRequest,
    AIProvider,
    AIProviderBase,
    ModelDescriptor,
    MockProvider,
)
from ai_infra.context import ExecutionContextError


def _ctx(task_type: str = "bid_analysis") -> AIExecutionContext:
    return AIExecutionContext(
        tenant_id="t-001",
        task_type=task_type,
        request_id="req-001",
        user_id="u-001",
    )


def _req(task_type: str = "bid_analysis") -> AIInfraRequest:
    return AIInfraRequest(task_type=task_type, input_text="分析某市政标书的技术评分项")


def _model() -> ModelDescriptor:
    return ModelDescriptor(
        model_id="mock-analysis",
        provider_id="mock",
        display_name="Mock Analysis Model",
        capabilities=("analysis",),
    )


# ---- 协议 / ABC 约束 ----

def test_protocol_is_runtime_checkable():
    provider = MockProvider()
    assert isinstance(provider, AIProvider)
    assert isinstance(provider, AIProviderBase)


def test_abc_cannot_be_instantiated():
    with pytest.raises(TypeError):
        AIProviderBase()  # type: ignore[abstract]


def test_abc_requires_all_three_methods():
    class Partial(AIProviderBase):
        def generate(self, request, context, model):
            ...

    with pytest.raises(TypeError):
        Partial()  # type: ignore[abstract]


# ---- MockProvider 行为 ----

def test_mock_generate_is_deterministic():
    p = MockProvider()
    r1 = p.generate(_req(), _ctx(), _model())
    r2 = p.generate(_req(), _ctx(), _model())
    assert r1.content == r2.content
    assert r1.usage.total_tokens == r2.usage.total_tokens
    assert r1.usage.estimated_cost == r2.usage.estimated_cost


def test_mock_generate_never_echoes_prompt():
    p = MockProvider()
    resp = p.generate(_req(), _ctx(), _model())
    assert "分析某市政标书的技术评分项" not in resp.content
    assert resp.provider_id == "mock"
    assert resp.model_id == "mock-analysis"
    assert resp.finish_reason == "stop"


def test_mock_generate_usage_fields():
    p = MockProvider()
    resp = p.generate(_req(), _ctx(), _model())
    usage = resp.usage
    assert usage.input_tokens > 0
    assert usage.output_tokens > 0
    assert usage.total_tokens == usage.input_tokens + usage.output_tokens
    assert usage.provider_id == "mock"
    assert usage.model_id == "mock-analysis"
    assert usage.execution_id == "req-001"
    assert usage.tenant_id == "t-001"
    assert usage.estimated_cost > 0


def test_mock_stream_matches_generate_content():
    p = MockProvider()
    streamed = "".join(p.stream(_req(), _ctx(), _model()))
    generated = p.generate(_req(), _ctx(), _model())
    assert streamed == generated.content


def test_mock_health_check_ok_offline():
    health = MockProvider().health_check()
    assert health.provider_id == "mock"
    assert health.healthy is True


def test_estimate_tokens_is_deterministic_heuristic():
    assert MockProvider.estimate_tokens("") == 0
    assert MockProvider.estimate_tokens("abcd") == 1
    assert MockProvider.estimate_tokens("abcde") == 2
    assert MockProvider.estimate_tokens("x" * 400) == 100


def test_execution_context_requires_tenant():
    with pytest.raises(ExecutionContextError):
        AIExecutionContext(tenant_id="", task_type="bid_analysis", request_id="r")
