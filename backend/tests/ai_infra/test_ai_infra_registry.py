"""ai_infra — Model Registry（Phase 9 / 覆盖点 2）。

零网络、零 DB：注册 / 查询 / 能力过滤 / 失败路径。
"""
import pytest

from ai_infra import (
    ModelDescriptor,
    ModelNotFoundError,
    ModelRegistry,
    ProviderDescriptor,
    ProviderNotFoundError,
    RegistryError,
    build_default_registry,
)


def _registry() -> ModelRegistry:
    return build_default_registry()


# ---- 默认注册表 ----

def test_default_registry_has_mock_provider_and_three_models():
    reg = _registry()
    providers = reg.list_providers()
    assert [p.provider_id for p in providers] == ["mock"]
    models = reg.list_models()
    assert [m.model_id for m in models] == [
        "mock-analysis", "mock-embedding", "mock-generation",
    ]


def test_default_registry_capability_queries():
    reg = _registry()
    assert [m.model_id for m in reg.list_models(capability="analysis")] == ["mock-analysis"]
    assert [m.model_id for m in reg.list_models(capability="generation")] == ["mock-generation"]
    assert [m.model_id for m in reg.list_models(capability="embedding")] == ["mock-embedding"]


def test_unknown_capability_query_rejected():
    reg = _registry()
    with pytest.raises(RegistryError):
        reg.list_models(capability="telepathy")


# ---- 注册约束 ----

def test_duplicate_provider_registration_rejected():
    reg = ModelRegistry()
    desc = ProviderDescriptor(provider_id="p1", display_name="P1")
    reg.register_provider(desc)
    with pytest.raises(RegistryError):
        reg.register_provider(desc)


def test_model_referencing_unregistered_provider_rejected():
    reg = ModelRegistry()
    with pytest.raises(ProviderNotFoundError):
        reg.register_model(ModelDescriptor(
            model_id="m1", provider_id="ghost", display_name="M1"))


def test_model_with_unknown_capability_rejected():
    reg = ModelRegistry()
    reg.register_provider(ProviderDescriptor(provider_id="p1", display_name="P1"))
    with pytest.raises(ValueError):
        reg.register_model(ModelDescriptor(
            model_id="m1", provider_id="p1", display_name="M1",
            capabilities=("analysis", "mind-reading")))


# ---- 查找 / 解析 ----

def test_get_missing_provider_and_model():
    reg = _registry()
    with pytest.raises(ProviderNotFoundError):
        reg.get_provider("ghost")
    with pytest.raises(ModelNotFoundError):
        reg.get_model("ghost-model")


def test_resolve_model_validates_provider_match():
    reg = _registry()
    with pytest.raises(RegistryError):
        reg.resolve_model("mock", "mock-analysis")  # ok
        reg.resolve_model("other", "mock-analysis")  # provider mismatch


def test_resolve_model_rejects_disabled_entries():
    reg = ModelRegistry()
    reg.register_provider(ProviderDescriptor(
        provider_id="p1", display_name="P1", enabled=False))
    reg.register_model(ModelDescriptor(
        model_id="m1", provider_id="p1", display_name="M1", enabled=False))
    with pytest.raises(ProviderNotFoundError):
        reg.resolve_model("p1", "m1")


def test_enabled_only_filters_disabled_models():
    reg = ModelRegistry()
    reg.register_provider(ProviderDescriptor(provider_id="p1", display_name="P1"))
    reg.register_model(ModelDescriptor(
        model_id="m1", provider_id="p1", display_name="M1", enabled=False))
    assert reg.list_models() == ()
    assert [m.model_id for m in reg.list_models(enabled_only=False)] == ["m1"]
