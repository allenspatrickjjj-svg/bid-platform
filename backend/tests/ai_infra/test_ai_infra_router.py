"""ai_infra — Model Router 静态路由（Phase 9 / 覆盖点 3）。

零网络、零 DB：静态表路由 / 未知任务 fail-closed / 能力校验 / 可注入路由表。
"""
import pytest

from ai_infra import (
    ModelDescriptor,
    ModelRegistry,
    ModelRouter,
    ProviderDescriptor,
    RoutingError,
    build_default_registry,
)


def test_static_routes_for_three_task_types():
    router = ModelRouter()
    reg = build_default_registry()
    decision = router.route("bid_analysis", reg)
    assert decision.provider_id == "mock"
    assert decision.model_id == "mock-analysis"
    assert decision.capability == "analysis"
    assert decision.strategy == "static"

    decision = router.route("solution_generation", reg)
    assert decision.model_id == "mock-generation"
    assert decision.capability == "generation"

    decision = router.route("document_summary", reg)
    assert decision.model_id == "mock-analysis"
    assert decision.capability == "analysis"


def test_unknown_task_type_fails_closed():
    router = ModelRouter()
    reg = build_default_registry()
    with pytest.raises(RoutingError) as exc:
        router.route("write_love_poem", reg)
    assert "unknown task_type" in str(exc.value)
    assert exc.value.error_code == "routing_error"


def test_empty_task_type_fails_closed():
    router = ModelRouter()
    with pytest.raises(RoutingError):
        router.route("", build_default_registry())


def test_route_target_unusable_fails_closed():
    router = ModelRouter(routes={"bid_analysis": ("ghost", "ghost-model")})
    with pytest.raises(RoutingError) as exc:
        router.route("bid_analysis", build_default_registry())
    assert "unusable" in str(exc.value)


def test_capability_mismatch_fails_closed():
    reg = ModelRegistry()
    reg.register_provider(ProviderDescriptor(provider_id="mock", display_name="M"))
    # 只注册 generation 能力的模型，但 bid_analysis 需要 analysis 能力
    reg.register_model(ModelDescriptor(
        model_id="only-gen", provider_id="mock", display_name="OnlyGen",
        capabilities=("generation",)))
    router = ModelRouter(routes={"bid_analysis": ("mock", "only-gen")})
    with pytest.raises(RoutingError) as exc:
        router.route("bid_analysis", reg)
    assert "lacks capability" in str(exc.value)


def test_supported_task_types_sorted():
    router = ModelRouter()
    assert router.supported_task_types() == (
        "bid_analysis", "document_summary", "solution_generation")


def test_routes_table_is_injectable():
    reg = ModelRegistry()
    reg.register_provider(ProviderDescriptor(provider_id="p", display_name="P"))
    reg.register_model(ModelDescriptor(
        model_id="m", provider_id="p", display_name="M", capabilities=("analysis",)))
    router = ModelRouter(routes={"custom_task": ("p", "m")})
    decision = router.route("custom_task", reg)
    assert decision.model_id == "m"
    # 未声明的任务仍 fail-closed
    with pytest.raises(RoutingError):
        router.route("bid_analysis", reg)
