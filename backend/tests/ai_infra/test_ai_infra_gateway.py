"""ai_infra — Gateway 统一入口（Phase 9 / 覆盖点 6）。

零网络、零 DB：execute() 七步流程 / 上下文强制 / 路由失败传播 /
记账落账 / 响应规范化。
"""
import pytest

from ai_infra import (
    AIExecutionContext,
    AIGateway,
    AIInfraRequest,
    GatewayError,
    ModelRegistry,
    ModelRouter,
    TokenAccounting,
    build_default_registry,
)
from ai_infra.context import ExecutionContextError
from ai_infra.providers import MockProvider
from ai_infra.router import RoutingError


def _gateway() -> AIGateway:
    return AIGateway(
        registry=build_default_registry(),
        router=ModelRouter(),
        accounting=TokenAccounting(),
        providers={"mock": MockProvider()},
    )


def _ctx(task_type: str = "bid_analysis", tenant: str = "t-001") -> AIExecutionContext:
    return AIExecutionContext(
        tenant_id=tenant, task_type=task_type, request_id="req-001", user_id="u-001")


def _req(task_type: str = "bid_analysis") -> AIInfraRequest:
    return AIInfraRequest(task_type=task_type, input_text="某市政项目技术评分分析")


# ---- 正常流程 ----

def test_execute_full_flow_records_usage_and_backfills_ids():
    gw = _gateway()
    resp = gw.execute(_req(), _ctx())
    assert resp.provider_id == "mock"
    assert resp.model_id == "mock-analysis"
    assert resp.request_id == "req-001"
    assert resp.trace_id == "req-001"
    assert resp.usage.execution_id == "req-001"
    assert gw.accounting.count() == 1
    recorded = gw.accounting.records()[0]
    assert recorded.tenant_id == "t-001"
    assert recorded.total_tokens > 0


def test_execute_all_three_task_types():
    gw = _gateway()
    for task, model in [
        ("bid_analysis", "mock-analysis"),
        ("solution_generation", "mock-generation"),
        ("document_summary", "mock-analysis"),
    ]:
        resp = gw.execute(_req(task), _ctx(task))
        assert resp.model_id == model


def test_execute_never_leaks_prompt_into_response():
    gw = _gateway()
    resp = gw.execute(_req(), _ctx())
    assert "某市政项目技术评分分析" not in resp.content


# ---- 上下文强制（Tenant Isolation） ----

def test_execute_rejects_missing_tenant_context():
    gw = _gateway()
    with pytest.raises(ExecutionContextError):
        gw.execute(_req(), _ctx(tenant=""))  # 构造即失败，无法进入 Gateway


def test_execute_rejects_task_type_mismatch():
    gw = _gateway()
    with pytest.raises(GatewayError) as exc:
        gw.execute(_req("bid_analysis"), _ctx("solution_generation"))
    assert "mismatch" in str(exc.value)


def test_execute_rejects_non_context_argument():
    gw = _gateway()
    with pytest.raises(GatewayError):
        gw.execute(_req(), {"tenant_id": "t-001"})  # type: ignore[arg-type]


# ---- 路由失败 fail-closed 传播 ----

def test_execute_unknown_task_type_propagates_routing_error():
    gw = _gateway()
    req = AIInfraRequest(task_type="unknown_task", input_text="x")
    ctx = _ctx("unknown_task")
    with pytest.raises(RoutingError):
        gw.execute(req, ctx)
    assert gw.accounting.count() == 0  # 失败不落账


# ---- Provider 绑定 ----

def test_gateway_requires_at_least_one_provider():
    with pytest.raises(GatewayError):
        AIGateway(
            registry=ModelRegistry(),
            router=ModelRouter(),
            accounting=TokenAccounting(),
            providers={},
        )


def test_execute_fails_when_routed_provider_instance_missing():
    # 注册表有 mock，但 providers 映射里没有对应实例 → execute 失败，无静默回退
    gw = AIGateway(
        registry=build_default_registry(),
        router=ModelRouter(),
        accounting=TokenAccounting(),
        providers={"stub": MockProvider()},
    )
    with pytest.raises(GatewayError) as exc:
        gw.execute(_req(), _ctx())
    assert "no provider instance" in str(exc.value)
    assert gw.accounting.count() == 0  # 失败不落账


def test_execute_uses_provider_usage_or_synthesizes_zero():
    class NoUsageProvider(MockProvider):
        def generate(self, request, context, model):
            resp = super().generate(request, context, model)
            from dataclasses import replace
            return replace(resp, usage=None)

    gw = AIGateway(
        registry=build_default_registry(),
        router=ModelRouter(),
        accounting=TokenAccounting(),
        providers={"mock": NoUsageProvider()},
    )
    resp = gw.execute(_req(), _ctx())
    assert resp.usage is not None
    assert resp.usage.total_tokens == 0
    assert resp.usage.execution_id == "req-001"
    assert gw.accounting.count() == 1


# ---- 基础设施查询 ----

def test_gateway_health_reports_mock_provider():
    gw = _gateway()
    health = gw.health()
    assert health["status"] == "ok"
    assert health["registered_models"] == 3
    assert health["supported_task_types"] == [
        "bid_analysis", "document_summary", "solution_generation"]


def test_gateway_describe_models_filters_by_capability():
    gw = _gateway()
    all_models = gw.describe_models()
    assert len(all_models) == 3
    gen = gw.describe_models(capability="generation")
    assert [m["model_id"] for m in gen] == ["mock-generation"]
    with pytest.raises(GatewayError):
        gw.describe_models(capability="bogus")
