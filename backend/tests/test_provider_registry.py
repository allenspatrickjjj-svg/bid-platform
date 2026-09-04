"""Provider Registry 测试（TASK-002 §37 全部 8 项）。"""
from __future__ import annotations

import pytest

from ai import (
    AdapterType,
    ModelRegistry,
    ProviderAlreadyExistsError,
    ProviderHasModelsError,
    ProviderNotFoundError,
    ProviderRegistry,
)
from helpers import make_model, make_provider


@pytest.fixture()
def linked():
    """互相链接的空 Registry 对（删除保护 / 引用校验生效）。"""
    providers = ProviderRegistry()
    models = ModelRegistry(providers)
    return providers, models


def test_register_success():
    reg = ProviderRegistry()
    p = make_provider("openai")
    assert reg.register(p) is p
    assert len(reg) == 1
    assert "openai" in reg


def test_get_success():
    reg = ProviderRegistry()
    reg.register(make_provider("openai", base_url="https://api.openai.com/v1"))
    got = reg.get("openai")
    assert got.provider_id == "openai"
    assert got.base_url == "https://api.openai.com/v1"


def test_get_not_found():
    reg = ProviderRegistry()
    with pytest.raises(ProviderNotFoundError):
        reg.get("nonexistent")


def test_duplicate_register_rejected():
    reg = ProviderRegistry()
    reg.register(make_provider("openai"))
    with pytest.raises(ProviderAlreadyExistsError):
        reg.register(make_provider("openai"))  # 同 ID 二次注册必须失败
    assert len(reg) == 1  # 未被静默覆盖


def test_get_enabled_filters():
    reg = ProviderRegistry()
    reg.register(make_provider("openai", enabled=True))
    reg.register(make_provider("anthropic", enabled=False))
    enabled = reg.get_enabled()
    assert [p.provider_id for p in enabled] == ["openai"]


def test_find_by_adapter():
    reg = ProviderRegistry()
    reg.register(make_provider("openai", adapter=AdapterType.OPENAI_COMPAT))
    reg.register(make_provider("deepseek", adapter=AdapterType.OPENAI_COMPAT))
    reg.register(make_provider("claude", adapter=AdapterType.ANTHROPIC))
    compat = reg.find_by_adapter(AdapterType.OPENAI_COMPAT)
    assert {p.provider_id for p in compat} == {"openai", "deepseek"}
    # 字符串形式亦可
    assert reg.find_by_adapter("anthropic") == [reg.get("claude")]
    assert reg.find_by_adapter("doubao") == []


def test_remove_success():
    reg = ProviderRegistry()
    reg.register(make_provider("openai"))
    removed = reg.remove("openai")
    assert removed.provider_id == "openai"
    assert len(reg) == 0
    with pytest.raises(ProviderNotFoundError):
        reg.get("openai")


def test_remove_rejected_when_has_models(linked):
    providers, models = linked
    providers.register(make_provider("openai"))
    models.register(make_model("gpt-x", provider_id="openai"))
    with pytest.raises(ProviderHasModelsError) as exc_info:
        providers.remove("openai")  # 仍被 gpt-x 引用，禁止删除
    assert "gpt-x" in str(exc_info.value)
    assert len(providers) == 1  # Provider 仍在
    # 先删 Model 再删 Provider 则成功
    models.remove("gpt-x")
    providers.remove("openai")
    assert len(providers) == 0
