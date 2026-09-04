"""Model Registry 测试（TASK-002 §38 全部 9 项）。"""
from __future__ import annotations

import pytest

from ai import (
    InvalidProviderReferenceError,
    ModelAlreadyExistsError,
    ModelNotFoundError,
    ModelRegistry,
    ProviderRegistry,
)
from helpers import make_model, make_provider


@pytest.fixture()
def linked():
    providers = ProviderRegistry()
    providers.register(make_provider("openai"))
    models = ModelRegistry(providers)
    return providers, models


def test_register_success():
    models = ModelRegistry()  # 未链接 Provider 时仍可注册（独立使用）
    m = make_model("test-model", provider_id="openai")
    assert models.register(m) is m
    assert len(models) == 1


def test_get_success():
    models = ModelRegistry()
    m = make_model("gpt-x", provider_id="openai", context_window=128000)
    models.register(m)
    got = models.get("gpt-x")
    assert got.context_window == 128000
    assert got.full_id == "openai/gpt-x"


def test_get_not_found():
    with pytest.raises(ModelNotFoundError):
        ModelRegistry().get("nonexistent")


def test_duplicate_register_rejected():
    models = ModelRegistry()
    models.register(make_model("gpt-x"))
    with pytest.raises(ModelAlreadyExistsError):
        models.register(make_model("gpt-x"))  # 同 ID 二次注册必须失败
    assert len(models) == 1


def test_find_enabled_filters():
    models = ModelRegistry()
    models.register(make_model("m-on", enabled=True))
    models.register(make_model("m-off", enabled=False))
    assert [m.model_id for m in models.find_enabled()] == ["m-on"]


def test_find_by_provider():
    models = ModelRegistry()
    models.register(make_model("m1", provider_id="openai"))
    models.register(make_model("m2", provider_id="openai"))
    models.register(make_model("m3", provider_id="deepseek"))
    assert [m.model_id for m in models.find_by_provider("openai")] == ["m1", "m2"]
    assert models.find_by_provider("unknown") == []


def test_find_by_capability():
    models = ModelRegistry()
    models.register(make_model("m1", capabilities=("chat", "json_mode")))
    models.register(make_model("m2", capabilities=("chat", "vision", "embedding")))
    assert {m.model_id for m in models.find_by_capability("vision")} == {"m2"}
    assert len(models.find_by_capability("chat")) == 2
    assert models.find_by_capability("rerank") == []


def test_remove_success():
    models = ModelRegistry()
    models.register(make_model("gpt-x"))
    removed = models.remove("gpt-x")
    assert removed.model_id == "gpt-x"
    assert len(models) == 0
    with pytest.raises(ModelNotFoundError):
        models.get("gpt-x")


def test_register_with_unknown_provider_rejected(linked):
    _, models = linked
    with pytest.raises(InvalidProviderReferenceError):
        models.register(make_model("orphan", provider_id="unknown-provider"))
    assert len(models) == 0  # 孤儿 Model 未进入 Registry
    # 合法引用正常注册
    models.register(make_model("gpt-x", provider_id="openai"))
    assert len(models) == 1
