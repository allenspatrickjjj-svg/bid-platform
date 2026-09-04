"""Gateway 请求校验测试（TASK-003 §42 Invalid Request 项）。"""
from __future__ import annotations

import pytest
from helpers import GatewayFixture, make_message
from ai import AIRequest, AIMessage, InvalidAIRequestError


@pytest.fixture()
def env():
    return GatewayFixture()


def _mk(**kw):
    """构造请求的默认合法参数，允许覆盖为非法值。"""
    defaults = dict(
        provider_id="testprov",
        model_id="test-model",
        messages=(make_message(),),
    )
    defaults.update(kw)
    return AIRequest(**defaults)


def test_empty_messages_rejected(env):
    with pytest.raises(InvalidAIRequestError, match="messages"):
        _mk(messages=())


def test_invalid_message_role_rejected():
    with pytest.raises(InvalidAIRequestError, match="role"):
        AIMessage(role="wizard", content="hi")


def test_empty_provider_id_rejected():
    with pytest.raises(InvalidAIRequestError, match="provider_id"):
        _mk(provider_id="")


def test_empty_model_id_rejected():
    with pytest.raises(InvalidAIRequestError, match="model_id"):
        _mk(model_id="")


def test_negative_temperature_rejected():
    with pytest.raises(InvalidAIRequestError, match="temperature"):
        _mk(temperature=-0.1)


def test_zero_temperature_allowed(env):
    resp = env.gateway.generate(_mk(temperature=0.0))
    assert resp.content == "fake-model-response"


def test_zero_max_tokens_rejected():
    with pytest.raises(InvalidAIRequestError, match="max_tokens"):
        _mk(max_tokens=0)


def test_zero_timeout_rejected():
    with pytest.raises(InvalidAIRequestError, match="timeout"):
        _mk(timeout_seconds=0)


def test_invalid_response_format_rejected():
    with pytest.raises(InvalidAIRequestError, match="response_format"):
        _mk(response_format="yaml")


def test_valid_response_formats_allowed(env):
    for fmt in ("text", "json"):
        resp = env.gateway.generate(_mk(response_format=fmt))
        assert resp.content == "fake-model-response"


def test_non_aimessage_items_rejected():
    with pytest.raises(InvalidAIRequestError, match="AIMessage"):
        _mk(messages=({"role": "user", "content": "hi"},))
