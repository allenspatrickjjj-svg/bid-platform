"""Gateway 错误体系测试（TASK-003 §42 / §29-31）：解析失败 / 状态校验 /
capability / adapter 边界 / 结构化错误 / 安全（不泄露 Secret 与 prompt）。"""
from __future__ import annotations

import pytest
from helpers import FakeProviderAdapter, GatewayFixture, make_provider
from ai import (
    AdapterUnavailableError,
    AIExecutionError,
    AIMessage,
    CapabilityNotSupportedError,
    GatewayError,
    ModelDisabledError,
    ModelResolutionError,
    ProviderDisabledError,
    ProviderModelMismatchError,
    ProviderResolutionError,
)


@pytest.fixture()
def env():
    return GatewayFixture()


# ---------- 解析失败 ----------

def test_provider_not_found(env):
    req = env.request(provider_id="no-such-provider")
    with pytest.raises(ProviderResolutionError) as e:
        env.gateway.generate(req)
    assert e.value.error_code == "AI_PROVIDER_NOT_FOUND"
    assert e.value.request_id  # 结构化：request_id 已附加


def test_model_not_found(env):
    req = env.request(model_id="no-such-model")
    with pytest.raises(ModelResolutionError) as e:
        env.gateway.generate(req)
    assert e.value.error_code == "AI_MODEL_NOT_FOUND"


def test_provider_model_mismatch(env):
    # 再注册一个 provider，其 model 挂在别家 → mismatch
    env.providers.register(make_provider("otherprov", enabled=True))
    req = env.request(provider_id="otherprov", model_id="test-model")
    with pytest.raises(ProviderModelMismatchError) as e:
        env.gateway.generate(req)
    assert e.value.error_code == "AI_PROVIDER_MODEL_MISMATCH"


# ---------- 状态校验 ----------

def test_provider_disabled(env):
    env2 = GatewayFixture(provider_overrides={"enabled": False})
    with pytest.raises(ProviderDisabledError) as e:
        env2.gateway.generate(env2.request())
    assert e.value.error_code == "AI_PROVIDER_DISABLED"


def test_model_disabled(env):
    env2 = GatewayFixture(model_overrides={"enabled": False})
    with pytest.raises(ModelDisabledError) as e:
        env2.gateway.generate(env2.request())
    assert e.value.error_code == "AI_MODEL_DISABLED"


# ---------- Capability 校验 ----------

def test_capability_unsupported(env):
    req = env.request(capability="embedding")  # test-model 无 embedding
    with pytest.raises(CapabilityNotSupportedError) as e:
        env.gateway.generate(req)
    assert e.value.error_code == "AI_CAPABILITY_NOT_SUPPORTED"


def test_capability_supported_passes(env):
    resp = env.gateway.generate(env.request(capability="vision"))
    assert resp.content == "fake-model-response"


def test_capability_none_skips_check(env):
    resp = env.gateway.generate(env.request())  # 未声明 capability → 不校验
    assert resp.content == "fake-model-response"


# ---------- Adapter 边界 ----------

def test_adapter_unavailable(env):
    env2 = GatewayFixture(with_adapter=False)  # 未注册任何 adapter
    with pytest.raises(AdapterUnavailableError) as e:
        env2.gateway.generate(env2.request())
    assert e.value.error_code == "AI_ADAPTER_UNAVAILABLE"
    assert env2.fake.calls == []  # 未触达 adapter


def test_adapter_crash_wrapped_as_execution_error():
    env = GatewayFixture(adapter=FakeProviderAdapter(fail_with=RuntimeError("boom")))
    with pytest.raises(AIExecutionError) as e:
        env.gateway.generate(env.request())
    assert e.value.error_code == "AI_EXECUTION_FAILED"
    assert e.value.request_id
    assert "boom" in str(e.value)


# ---------- 错误结构 ----------

def test_all_gateway_errors_are_structured(env):
    """错误可区分 error_code + request_id + metadata，非裸 Exception。"""
    cases = [
        (env.request(provider_id="ghost"), ProviderResolutionError, "AI_PROVIDER_NOT_FOUND"),
        (env.request(model_id="ghost"), ModelResolutionError, "AI_MODEL_NOT_FOUND"),
        (env.request(capability="embedding"), CapabilityNotSupportedError,
         "AI_CAPABILITY_NOT_SUPPORTED"),
    ]
    for req, exc_type, code in cases:
        with pytest.raises(exc_type) as e:
            env.gateway.generate(req)
        assert isinstance(e.value, GatewayError)
        assert e.value.error_code == code
        assert e.value.request_id
        assert isinstance(e.value.metadata, dict)


# ---------- 安全 ----------

def test_errors_do_not_leak_secret_reference():
    """Secret Reference（env:XXX）不得出现在错误消息或 metadata 中。"""
    env = GatewayFixture(provider_overrides={
        "enabled": False, "api_key_ref": "env:SUPER_SECRET_KEY",
    })
    with pytest.raises(ProviderDisabledError) as e:
        env.gateway.generate(env.request())
    assert "env:SUPER_SECRET_KEY" not in str(e.value)
    assert "SUPER_SECRET_KEY" not in str(e.value)
    assert "SUPER_SECRET_KEY" not in str(e.value.metadata)


def test_errors_do_not_leak_prompt_content():
    """错误消息不得包含 prompt 内容。"""
    secret_prompt = "CONFIDENTIAL-BID-PRICE-98765"
    env = GatewayFixture(model_overrides={"enabled": False})
    req = env.request(messages=(AIMessage(role="user", content=secret_prompt),))
    with pytest.raises(ModelDisabledError) as e:
        env.gateway.generate(req)
    assert secret_prompt not in str(e.value)
