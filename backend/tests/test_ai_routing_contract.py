"""Wave2 C-5.5 — Multi-Provider Routing 契约测试（D-13 scope ⑦）。

锁定 D-13 裁决「链声明 / 显式 retryable 分类 / 有界 failover / trail
持久化 / 只读端点」的全链路契约（缺陷原在面 + 向后兼容面）：

1. **路由层**（TestRoutingProfileValidation + TestModelRouterChainDecisions）：
   RoutingProfile 构造期结构校验 fail-closed（空键 / 空链 / 非二元组 /
   空元素 / 链内重复 / 只读暴露 / 未声明回退 None）；ModelRouter
   ``candidates()`` 链决策树（链保序 + strategy 标识 / 未注册 / 能力
   不匹配 / 停用候选剔除 / 全无效 RoutingError fail-closed）与静态
   模式**逐字向后兼容**（Phase 4 消息语义不变；``route()`` =
   ``candidates()[0]``；``supported_task_types`` 并集；``static_routes``
   只读视图）；
2. **Gateway 层**（TestFailoverGatewayMemory + TestFailoverGatewayPersistence）：
   仅 ``ProviderError(retryable=True)`` 触发回退（显式分类，禁消息
   猜测）；非 retryable（含非 ProviderError 异常）立即中止 fail fast；
   provider 实例缺失记 trail 后推进（末位 GatewayError）；全链耗尽
   末位原错上抛；**禁双计**（记账仅最终成功 attempt）；预算闸**循环
   前一次**（每请求一次，防链长放大预算消耗假象）；幂等重放 success
   早返回先于一切路由/尝试；error 行同 ``request_id`` 重试经
   ``retry_execution`` 同行复位（坐标切换可见）；db 模式 trail 经
   ``complete_execution`` 落 ``failover_trail`` JSON 列（写过保即写，
   单 attempt 无回退 NULL 零行为变化）；路由失败不落执行行；
3. **HTTP 只读面**（TestRoutingHttpContract）：``GET /api/ai/routing``
   无鉴权 200 + 结构（supported_task_types / static_routes / routes
   每任务 strategy + 候选序列）；链注入后反映 fallback_chain 拓扑；
   全无效链以 ``strategy="unavailable"`` + error 如实呈现（fail-closed
   可观测）；``/providers`` 返 ``_GATEWAY`` 单例真实注册表（消除
   diverged，无凭证字段）；``/routing`` 与 ``/health`` 的
   supported_task_types 一致。

夹具范式镜像 tests/test_ai_budget_contract.py：内存 SQLite + StaticPool
+ monkeypatch seed.SessionLocal + dependency_overrides，绝不触碰真实库。
"""
from __future__ import annotations

import datetime
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import routers.ai_infra as ai_router_mod
import seed as seed_mod
from ai_infra import (
    CAPABILITY_ANALYSIS,
    CAPABILITY_GENERATION,
    AIExecutionContext,
    AIGateway,
    AIInfraRequest,
    AIInfraResponse,
    AIProviderBase,
    BudgetExceededError,
    GatewayError,
    MockProvider,
    ModelDescriptor,
    ModelRegistry,
    ModelRouter,
    ProviderDescriptor,
    ProviderError,
    ProviderHealth,
    RoutingError,
    RoutingProfile,
    RoutingProfileError,
    RouteDecision,
    TenantBudgetService,
    TokenAccounting,
    build_default_gateway,
    build_default_registry,
)
from ai_infra.router import STRATEGY_FALLBACK_CHAIN, STRATEGY_STATIC
from database import Base, get_db
from models import AIExecution, Tenant

# C-5.5 契约测试专用租户（db 模式 FK 目标；与其它套件隔离）
_C55_TENANT = 905

# 确定性双候选链（primary p1/m1 → fallback p2/m2，均具 analysis 能力）
_CHAIN = {"bid_analysis": (("p1", "m1"), ("p2", "m2"))}


def _memory_db():
    """隔离内存 SQLite（StaticPool 单连接；绝不触碰真实库）。"""
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    return tmp_engine, sessionmaker(bind=tmp_engine)


def _seed_execution(db, request_id: str, *, status: str = "success",
                    total_tokens: int = 100) -> AIExecution:
    """直埋一条执行记录（预算阻断测试装置；created_at = 当前真实月）。"""
    stamp = datetime.datetime.now().isoformat()
    row = AIExecution(
        tenant_id=_C55_TENANT,
        request_id=request_id,
        trace_id=request_id,
        model_id="mock-analysis",
        provider_id="mock",
        task_type="bid_analysis",
        status=status,
        started_at=stamp,
        created_at=stamp,
        total_tokens=total_tokens,
    )
    db.add(row)
    db.commit()
    return row


# --------------------------------------------------------------------------- #
# 测试装置：Provider / Registry / Gateway 构造器（链式 failover 专用）
# --------------------------------------------------------------------------- #

class _FlakyProvider(AIProviderBase):
    """可配置 retryable 的失败 provider（模拟限流 / 5xx 瞬时故障）。"""

    provider_id = "p1"

    def __init__(self, *, retryable: bool = True) -> None:
        self._retryable = retryable
        self.calls = 0

    def generate(self, request, context, model):
        self.calls += 1
        raise ProviderError(
            f"transient failure on {model.model_id}", retryable=self._retryable
        )

    def stream(self, request, context, model):
        raise ProviderError("unused")

    def health_check(self):
        return ProviderHealth(provider_id=self.provider_id, healthy=False,
                              detail="flaky")


class _BoomProvider(AIProviderBase):
    """非 ProviderError 异常 provider（fatal 语义验证：禁按类型猜回退）。"""

    provider_id = "p1"

    def generate(self, request, context, model):
        raise RuntimeError("unexpected boom")

    def stream(self, request, context, model):
        raise RuntimeError("unused")

    def health_check(self):
        return ProviderHealth(provider_id=self.provider_id, healthy=False,
                              detail="boom")


class _OkProvider(AIProviderBase):
    """确定性成功 provider。"""

    provider_id = "p2"

    def __init__(self) -> None:
        self.calls = 0

    def generate(self, request, context, model):
        self.calls += 1
        return AIInfraResponse(
            content=f"[ok:{model.model_id}] done",
            provider_id=self.provider_id,
            model_id=model.model_id,
            finish_reason="stop",
        )

    def stream(self, request, context, model):
        yield "ok"

    def health_check(self):
        return ProviderHealth(provider_id=self.provider_id, healthy=True,
                              detail="ok")


def _chain_registry(*, m1_capabilities=(CAPABILITY_ANALYSIS,),
                    m2_capabilities=(CAPABILITY_ANALYSIS,),
                    m1_enabled: bool = True,
                    m2_enabled: bool = True) -> ModelRegistry:
    """双 provider 双 analysis 模型注册表（能力/停用可按场景收窄）。"""
    reg = ModelRegistry()
    reg.register_provider(ProviderDescriptor(provider_id="p1", display_name="P1"))
    reg.register_provider(ProviderDescriptor(provider_id="p2", display_name="P2"))
    reg.register_model(ModelDescriptor(model_id="m1", provider_id="p1",
                                       display_name="M1",
                                       capabilities=m1_capabilities,
                                       enabled=m1_enabled))
    reg.register_model(ModelDescriptor(model_id="m2", provider_id="p2",
                                       display_name="M2",
                                       capabilities=m2_capabilities,
                                       enabled=m2_enabled))
    return reg


def _mixed_registry() -> ModelRegistry:
    """mock 默认注册表 + p1/p2 双候选（HTTP 端点拓扑观测专用：
    静态 task_type 仍可解析，链 task_type 显 fallback_chain）。"""
    reg = build_default_registry()
    reg.register_provider(ProviderDescriptor(provider_id="p1", display_name="P1"))
    reg.register_provider(ProviderDescriptor(provider_id="p2", display_name="P2"))
    reg.register_model(ModelDescriptor(model_id="m1", provider_id="p1",
                                       display_name="M1",
                                       capabilities=(CAPABILITY_ANALYSIS,)))
    reg.register_model(ModelDescriptor(model_id="m2", provider_id="p2",
                                       display_name="M2",
                                       capabilities=(CAPABILITY_ANALYSIS,)))
    return reg


def _chain_gateway(providers, *, registry=None, profile=None) -> AIGateway:
    """链式 Gateway（缺省链 _CHAIN + 双候选注册表）。"""
    return AIGateway(
        registry=registry if registry is not None else _chain_registry(),
        router=ModelRouter(
            routing_profile=profile if profile is not None else RoutingProfile(_CHAIN)
        ),
        accounting=TokenAccounting(),
        providers=providers,
    )


def _ctx(request_id: str, task_type: str = "bid_analysis") -> AIExecutionContext:
    return AIExecutionContext(tenant_id=str(_C55_TENANT), task_type=task_type,
                              request_id=request_id, user_id="u-c55")


def _req(task_type: str = "bid_analysis") -> AIInfraRequest:
    return AIInfraRequest(task_type=task_type, input_text="C-5.5 路由契约测试输入")


def _run(gw, request_id: str, *, task_type: str = "bid_analysis", db=None):
    return gw.execute(_req(task_type), _ctx(request_id, task_type), db)


# --------------------------------------------------------------------------- #
# 1a. 路由层契约：RoutingProfile 结构校验（构造期 fail-closed）
# --------------------------------------------------------------------------- #

class TestRoutingProfileValidation:

    def test_empty_profile_is_accepted(self):
        for profile in (RoutingProfile(), RoutingProfile(None)):
            assert len(profile) == 0
            assert profile.chains == {}
            assert profile.chain_for("bid_analysis") is None
            assert profile.supported_task_types() == ()

    def test_blank_task_type_key_rejected(self):
        for bad_key in ("", "   "):
            with pytest.raises(RoutingProfileError) as ei:
                RoutingProfile({bad_key: (("p", "m"),)})
            assert "task_type" in str(ei.value)

    def test_empty_chain_rejected(self):
        with pytest.raises(RoutingProfileError) as ei:
            RoutingProfile({"bid_analysis": ()})
        assert "empty candidate chain" in str(ei.value)

    def test_non_tuple_candidate_rejected(self):
        # 列表候选（非 tuple）一律拒绝——链内元素必须是二元 tuple
        with pytest.raises(RoutingProfileError) as ei:
            RoutingProfile({"bid_analysis": [["p1", "m1"]]})  # type: ignore[arg-type]
        assert "expected (provider_id, model_id)" in str(ei.value)

    def test_candidate_arity_and_empty_parts_rejected(self):
        for bad in (("p1",), ("p1", "m1", "x"), ("p1", ""), ("", "m1")):
            with pytest.raises(RoutingProfileError):
                RoutingProfile({"bid_analysis": (bad,)})

    def test_duplicate_candidate_in_chain_rejected(self):
        with pytest.raises(RoutingProfileError) as ei:
            RoutingProfile({"bid_analysis": (("p1", "m1"), ("p1", "m1"))})
        assert "duplicate candidate" in str(ei.value)

    def test_error_code_stable(self):
        assert RoutingProfileError.error_code == "routing_profile_error"
        with pytest.raises(RoutingProfileError) as ei:
            RoutingProfile({"bid_analysis": ()})
        assert ei.value.error_code == "routing_profile_error"

    def test_chains_exposed_readonly(self):
        profile = RoutingProfile(_CHAIN)
        assert profile.chains["bid_analysis"] == (("p1", "m1"), ("p2", "m2"))
        with pytest.raises(TypeError):
            profile.chains["bid_analysis"] = ()  # type: ignore[index]

    def test_chain_for_declared_and_undeclared(self):
        profile = RoutingProfile(_CHAIN)
        # 声明链原序返回（primary 在前）
        assert profile.chain_for("bid_analysis") == (("p1", "m1"), ("p2", "m2"))
        # 未声明 → None（调用方回退静态表，禁静默默认链）
        assert profile.chain_for("document_summary") is None
        assert profile.chain_for("") is None

    def test_supported_task_types_sorted_and_len(self):
        profile = RoutingProfile({
            "solution_generation": (("p", "m"),),
            "bid_analysis": (("p1", "m1"),),
        })
        assert profile.supported_task_types() == ("bid_analysis", "solution_generation")
        assert len(profile) == 2

    def test_declaration_order_is_not_normalized(self):
        """链序即优先级序：构造不改写调用方声明顺序（primary 必须在前）。"""
        chain = (("p2", "m2"), ("p1", "m1"))
        profile = RoutingProfile({"bid_analysis": chain})
        assert profile.chain_for("bid_analysis") == chain


# --------------------------------------------------------------------------- #
# 1b. 路由层契约：ModelRouter candidates() 链决策树 + 静态向后兼容
# --------------------------------------------------------------------------- #

class TestModelRouterChainDecisions:

    # ---- 静态模式（向后兼容：Phase 4 语义逐字保持） ----

    def test_static_mode_single_candidate_backward_compatible(self):
        router = ModelRouter()
        registry = build_default_registry()
        decisions = router.candidates("bid_analysis", registry)
        assert len(decisions) == 1
        decision = decisions[0]
        assert (decision.provider_id, decision.model_id) == ("mock", "mock-analysis")
        assert decision.strategy == STRATEGY_STATIC
        assert decision.capability == CAPABILITY_ANALYSIS
        assert decision.task_type == "bid_analysis"

    def test_route_equals_first_candidate(self):
        router = ModelRouter()
        registry = build_default_registry()
        assert router.route("bid_analysis", registry) == router.candidates(
            "bid_analysis", registry)[0]

    def test_empty_task_type_rejected(self):
        router = ModelRouter()
        for bad in ("", "   "):
            with pytest.raises(RoutingError) as ei:
                router.candidates(bad, build_default_registry())
            assert "task_type" in str(ei.value)

    def test_unknown_task_type_static_error_message_verbatim(self):
        router = ModelRouter()
        with pytest.raises(RoutingError) as ei:
            router.candidates("nonexistent_task", build_default_registry())
        assert "unknown task_type" in str(ei.value)
        assert "supported:" in str(ei.value)

    def test_static_unusable_target_raises_verbatim(self):
        router = ModelRouter(routes={"bid_analysis": ("ghost", "g1")})
        with pytest.raises(RoutingError) as ei:
            router.candidates("bid_analysis", build_default_registry())
        message = str(ei.value)
        assert "unusable" in message and "lacks capability" not in message

    def test_static_capability_mismatch_raises_verbatim(self):
        # 静态目标能力不匹配 → RoutingError（消息与 Phase 4 一致，禁剔除）
        router = ModelRouter(routes={"bid_analysis": ("mock", "mock-generation")})
        with pytest.raises(RoutingError) as ei:
            router.candidates("bid_analysis", build_default_registry())
        assert "lacks capability" in str(ei.value)

    def test_constructor_rejects_invalid_route_entry(self):
        for bad in ({"bid_analysis": "mock"}, {"bid_analysis": ("mock",)},
                    {"": ("mock", "mock-analysis")}):
            with pytest.raises(RoutingError):
                ModelRouter(routes=bad)

    def test_static_routes_readonly_and_injectable(self):
        custom = {"bid_analysis": ("p1", "m1")}
        router = ModelRouter(routes=custom)
        assert dict(router.static_routes) == custom
        with pytest.raises(TypeError):
            router.static_routes["bid_analysis"] = ("p2", "m2")  # type: ignore[index]
        # 注入表后续变更不影响 router 已持有的快照
        custom["bid_analysis"] = ("p9", "m9")
        assert dict(router.static_routes) == {"bid_analysis": ("p1", "m1")}

    # ---- 链模式（C-5.5：保序 + 剔除 + 全无效 fail-closed） ----

    def test_chain_mode_preserves_order_and_marks_strategy(self):
        router = ModelRouter(routing_profile=RoutingProfile(_CHAIN))
        decisions = router.candidates("bid_analysis", _chain_registry())
        assert len(decisions) == 2
        assert [(d.provider_id, d.model_id) for d in decisions] == [
            ("p1", "m1"), ("p2", "m2")]
        assert all(d.strategy == STRATEGY_FALLBACK_CHAIN for d in decisions)
        assert decisions[0].capability == CAPABILITY_ANALYSIS

    def test_chain_drops_unregistered_candidate(self):
        profile = RoutingProfile(
            {"bid_analysis": (("ghost", "g1"), ("p1", "m1"))})
        router = ModelRouter(routing_profile=profile)
        decisions = router.candidates("bid_analysis", _chain_registry())
        assert [(d.provider_id, d.model_id) for d in decisions] == [("p1", "m1")]

    def test_chain_drops_capability_mismatch(self):
        # primary 缺 analysis 能力 → 剔除；fallback 有效 → 决策
        profile = RoutingProfile(_CHAIN)
        router = ModelRouter(routing_profile=profile)
        registry = _chain_registry(m1_capabilities=(CAPABILITY_GENERATION,))
        decisions = router.candidates("bid_analysis", registry)
        assert [(d.provider_id, d.model_id) for d in decisions] == [("p2", "m2")]

    def test_chain_drops_disabled_target(self):
        profile = RoutingProfile(_CHAIN)
        router = ModelRouter(routing_profile=profile)
        registry = _chain_registry(m1_enabled=False)
        decisions = router.candidates("bid_analysis", registry)
        assert [(d.provider_id, d.model_id) for d in decisions] == [("p2", "m2")]

    def test_chain_all_invalid_raises_routing_error(self):
        profile = RoutingProfile({"bid_analysis": (("ghost", "g1"), ("p9", "m9"))})
        router = ModelRouter(routing_profile=profile)
        with pytest.raises(RoutingError) as ei:
            router.candidates("bid_analysis", _chain_registry())
        assert "no usable candidate" in str(ei.value)

    def test_undeclared_task_type_falls_back_to_static_in_chain_router(self):
        # 链 router 上未声明的 task_type 维持静态语义（向后兼容）
        router = ModelRouter(routing_profile=RoutingProfile(_CHAIN))
        decisions = router.candidates("document_summary", build_default_registry())
        assert len(decisions) == 1
        assert decisions[0].strategy == STRATEGY_STATIC
        assert (decisions[0].provider_id, decisions[0].model_id) == (
            "mock", "mock-analysis")

    def test_supported_task_types_union_sorted(self):
        profile = RoutingProfile({"solution_generation": (("p1", "m1"),)})
        router = ModelRouter(routing_profile=profile)
        # 静态三目标 ∪ 链声明（solution_generation 重叠去重）
        assert router.supported_task_types() == (
            "bid_analysis", "document_summary", "solution_generation")

    def test_routing_profile_property_roundtrip(self):
        profile = RoutingProfile(_CHAIN)
        router = ModelRouter(routing_profile=profile)
        assert router.routing_profile is profile
        assert ModelRouter().routing_profile is None

    def test_route_decision_is_frozen_dataclass(self):
        router = ModelRouter()
        decision = router.route("bid_analysis", build_default_registry())
        assert isinstance(decision, RouteDecision)
        with pytest.raises(Exception):
            decision.model_id = "other"  # type: ignore[misc]


# --------------------------------------------------------------------------- #
# 2a. Gateway 层契约：failover 循环（内存模式，db=None）
# --------------------------------------------------------------------------- #

class TestFailoverGatewayMemory:

    def test_retryable_fallback_success_with_trail_and_single_accounting(self):
        gw = _chain_gateway({"p1": _FlakyProvider(), "p2": _OkProvider()})
        resp = _run(gw, "req-c55-1")
        assert resp.provider_id == "p2" and resp.model_id == "m2"
        trail = resp.metadata["failover_attempts"]
        assert len(trail) == 1
        assert trail[0]["provider_id"] == "p1" and trail[0]["model_id"] == "m1"
        assert trail[0]["outcome"] == "retryable_error"
        assert trail[0]["error_code"] == "provider_error"
        # 禁双计：记账仅最终成功 attempt
        assert gw.accounting.count() == 1
        assert len(gw.accounting.records()) == 1
        assert gw.accounting.records()[0].model_id == "m2"

    def test_non_retryable_provider_error_aborts_immediately(self):
        ok = _OkProvider()
        gw = _chain_gateway({"p1": _FlakyProvider(retryable=False), "p2": ok})
        with pytest.raises(ProviderError) as ei:
            _run(gw, "req-c55-2")
        assert ei.value.retryable is False
        assert ok.calls == 0  # fail fast：不尝试 fallback
        assert gw.accounting.count() == 0

    def test_plain_exception_is_fatal_not_retried(self):
        # 非 ProviderError 异常一律 fatal（禁按异常类型猜回退）
        ok = _OkProvider()
        gw = _chain_gateway({"p1": _BoomProvider(), "p2": ok})
        with pytest.raises(RuntimeError):
            _run(gw, "req-c55-3")
        assert ok.calls == 0
        assert gw.accounting.count() == 0

    def test_provider_instance_missing_advances_with_trail(self):
        gw = _chain_gateway({"p2": _OkProvider()})
        resp = _run(gw, "req-c55-4")
        assert resp.provider_id == "p2"
        trail = resp.metadata["failover_attempts"]
        assert len(trail) == 1
        assert trail[0]["outcome"] == "provider_missing"
        assert trail[0]["error_code"] == "provider_instance_missing"
        assert trail[0]["model_id"] == "m1"
        assert gw.accounting.count() == 1

    def test_last_provider_missing_raises_gateway_error(self):
        # 末位 provider 实例缺失 → GatewayError（禁静默成功）；
        # p1 存在且 retryable 失败先推进一棒，p2 实例缺失且为末位
        gw = _chain_gateway({"p1": _FlakyProvider()})
        with pytest.raises(GatewayError) as ei:
            _run(gw, "req-c55-5")
        assert "no provider instance registered" in str(ei.value)
        assert "'p2'" in str(ei.value)

    def test_chain_exhausted_raises_last_attempt_error(self):
        # 全链 retryable 失败 → 末位原错上抛（p2 的错误，非 p1）
        gw = _chain_gateway({"p1": _FlakyProvider(), "p2": _FlakyProvider()})
        with pytest.raises(ProviderError) as ei:
            _run(gw, "req-c55-6")
        assert "m2" in str(ei.value)
        assert gw.accounting.count() == 0

    def test_single_attempt_static_no_trail_zero_behavior_change(self):
        # 无链静态单候选：attempt 0 直接成功 → 元数据零变化（向后兼容）
        gw = build_default_gateway()
        resp = _run(gw, "req-c55-7")
        assert "failover_attempts" not in resp.metadata
        assert resp.model_id == "mock-analysis"
        assert resp.provider_id == "mock"

    def test_routing_error_pre_execution_no_attempt(self):
        # 路由失败（全无效链）→ RoutingError，provider 零调用
        ok = _OkProvider()
        gw = _chain_gateway({"p1": ok, "p2": ok},
                            profile=RoutingProfile({"bid_analysis": (("ghost", "g"),)}))
        with pytest.raises(RoutingError):
            _run(gw, "req-c55-8")
        assert ok.calls == 0

    def test_task_type_mismatch_guard(self):
        gw = _chain_gateway({"p1": _FlakyProvider(), "p2": _OkProvider()})
        with pytest.raises(GatewayError) as ei:
            gw.execute(_req("document_summary"), _ctx("req-c55-9", "bid_analysis"))
        assert "task_type mismatch" in str(ei.value)

    def test_execute_requires_execution_context(self):
        gw = _chain_gateway({"p1": _FlakyProvider(), "p2": _OkProvider()})
        with pytest.raises(GatewayError):
            gw.execute(_req(), {"tenant_id": "x"})  # type: ignore[arg-type]

    def test_gateway_requires_at_least_one_provider(self):
        with pytest.raises(GatewayError):
            AIGateway(registry=_chain_registry(),
                      router=ModelRouter(routing_profile=RoutingProfile(_CHAIN)),
                      accounting=TokenAccounting(),
                      providers={})


# --------------------------------------------------------------------------- #
# 2b. Gateway 层契约：db 模式 trail 持久化 / 幂等 / 预算闸 / 同行复位
# --------------------------------------------------------------------------- #

@pytest.fixture()
def gw_db():
    tmp_engine, S = _memory_db()
    db = S()
    db.add(Tenant(id=_C55_TENANT, code="c55-rt", name="C55 路由租户"))
    db.commit()
    yield db
    db.close()
    tmp_engine.dispose()


class TestFailoverGatewayPersistence:

    def test_db_trail_persisted_as_deterministic_json(self, gw_db):
        gw = _chain_gateway({"p1": _FlakyProvider(), "p2": _OkProvider()})
        resp = _run(gw, "req-c55-db-1", db=gw_db)
        assert resp.provider_id == "p2"
        row = gw_db.query(AIExecution).filter_by(request_id="req-c55-db-1").one()
        assert row.status == "success"
        assert row.provider_id == "p2" and row.model_id == "m2"
        trail = json.loads(row.failover_trail)
        assert len(trail) == 1
        assert trail[0]["outcome"] == "retryable_error"
        assert trail[0]["provider_id"] == "p1"
        # 落库 JSON 与响应 metadata 同源（键序确定性，可 diff）
        assert row.failover_trail == json.dumps(
            trail, ensure_ascii=False, sort_keys=True)

    def test_single_attempt_db_trail_null(self, gw_db):
        # 无回退 → 列保持 NULL（零行为变化，禁写空数组）
        gw = build_default_gateway()
        resp = _run(gw, "req-c55-db-2", db=gw_db)
        assert "failover_attempts" not in resp.metadata
        row = gw_db.query(AIExecution).filter_by(request_id="req-c55-db-2").one()
        assert row.status == "success"
        assert row.failover_trail is None

    def test_provider_missing_trail_persisted(self, gw_db):
        gw = _chain_gateway({"p2": _OkProvider()})
        resp = _run(gw, "req-c55-db-3", db=gw_db)
        assert resp.provider_id == "p2"
        row = gw_db.query(AIExecution).filter_by(request_id="req-c55-db-3").one()
        trail = json.loads(row.failover_trail)
        assert trail[0]["outcome"] == "provider_missing"

    def test_idempotent_replay_cached_before_routing(self, gw_db):
        ok = _OkProvider()
        flaky = _FlakyProvider()
        gw = _chain_gateway({"p1": flaky, "p2": ok})
        first = _run(gw, "req-c55-db-4", db=gw_db)
        assert first.provider_id == "p2"
        calls_after_first = ok.calls
        # success 早返回先于一切路由/尝试：重放不再调用任何 provider
        replay = _run(gw, "req-c55-db-4", db=gw_db)
        assert replay.provider_id == "cache"
        assert replay.model_id == "m2"  # 缓存分支读 existing.model_id
        assert ok.calls == calls_after_first
        assert flaky.calls == 1
        assert gw_db.query(AIExecution).filter_by(
            request_id="req-c55-db-4").count() == 1  # 审计行不复制

    def test_error_row_retry_switches_coordinates_same_row(self, gw_db):
        # 首轮：p1 fatal（非 retryable）→ error 行（坐标 m1）
        gw1 = _chain_gateway({"p1": _FlakyProvider(retryable=False)})
        with pytest.raises(ProviderError):
            _run(gw1, "req-c55-db-5", db=gw_db)
        row = gw_db.query(AIExecution).filter_by(request_id="req-c55-db-5").one()
        assert row.status == "error"
        assert row.model_id == "m1" and row.provider_id == "p1"
        # 次轮：p1 实例缺失 → 回退 p2 成功；同行复位坐标（m1 → m2）
        gw2 = _chain_gateway({"p2": _OkProvider()})
        resp = _run(gw2, "req-c55-db-5", db=gw_db)
        assert resp.provider_id == "p2"
        rows = gw_db.query(AIExecution).filter_by(request_id="req-c55-db-5").all()
        assert len(rows) == 1  # latest-attempt-wins：UNIQUE 审计行不复制
        assert rows[0].id == row.id
        assert rows[0].status == "success"
        assert rows[0].model_id == "m2" and rows[0].provider_id == "p2"

    def test_pending_row_replay_is_rejected(self, gw_db):
        _seed_execution(gw_db, "req-c55-db-6", status="pending", total_tokens=0)
        gw = _chain_gateway({"p1": _FlakyProvider(), "p2": _OkProvider()})
        with pytest.raises(GatewayError) as ei:
            _run(gw, "req-c55-db-6", db=gw_db)
        assert "already in progress" in str(ei.value)
        row = gw_db.query(AIExecution).filter_by(request_id="req-c55-db-6").one()
        assert row.status == "pending"  # 行不被改写

    def test_budget_gate_runs_once_per_request_not_per_attempt(
            self, gw_db, monkeypatch):
        # 预算闸循环前一次：链长 2（一次回退）→ check 恰一次（禁放大假象）
        calls = []
        original_check = TenantBudgetService.check

        def counting_check(self, *args, **kwargs):
            calls.append(kwargs.get("tenant_id", args[0] if args else None))
            return original_check(self, *args, **kwargs)

        monkeypatch.setattr(TenantBudgetService, "check", counting_check)
        gw = _chain_gateway({"p1": _FlakyProvider(), "p2": _OkProvider()})
        resp = _run(gw, "req-c55-db-7", db=gw_db)
        assert resp.provider_id == "p2"
        assert len(calls) == 1

    def test_budget_exceeded_precedes_any_provider_call_in_chain(self, gw_db):
        # 超限预算在链模式同样先行阻断：provider 零调用、不落账
        TenantBudgetService(gw_db).upsert_budget(_C55_TENANT, 100, True)
        _seed_execution(gw_db, "req-c55-db-seed", total_tokens=100)  # used=100
        flaky, ok = _FlakyProvider(), _OkProvider()
        gw = _chain_gateway({"p1": flaky, "p2": ok})
        with pytest.raises(BudgetExceededError):
            _run(gw, "req-c55-db-8", db=gw_db)
        assert flaky.calls == 0 and ok.calls == 0
        row = gw_db.query(AIExecution).filter_by(request_id="req-c55-db-8").one()
        assert row.status == "error"
        assert row.error_code == "BudgetExceededError"
        assert row.model_id == "m1"  # 阻断发生在首候选 attempt 前
        assert gw.accounting.count() == 0

    def test_routing_error_lands_no_execution_row(self, gw_db):
        # 路由失败是执行前配置失败：禁落执行行（无 attempt 无审计噪声）
        gw = _chain_gateway({"p1": _OkProvider(), "p2": _OkProvider()},
                            profile=RoutingProfile({"bid_analysis": (("ghost", "g"),)}))
        with pytest.raises(RoutingError):
            _run(gw, "req-c55-db-9", db=gw_db)
        assert gw_db.query(AIExecution).filter_by(
            request_id="req-c55-db-9").count() == 0

    def test_fatal_error_row_records_error_without_trail(self, gw_db):
        # 非 retryable 中止：error 行落库（fail fast 原错面上抛），trail 不落
        gw = _chain_gateway({"p1": _FlakyProvider(retryable=False),
                             "p2": _OkProvider()})
        with pytest.raises(ProviderError):
            _run(gw, "req-c55-db-10", db=gw_db)
        row = gw_db.query(AIExecution).filter_by(request_id="req-c55-db-10").one()
        assert row.status == "error"
        assert row.error_code == "ProviderError"
        assert row.failover_trail is None  # trail 仅随成功 attempt 落库


# --------------------------------------------------------------------------- #
# 3. HTTP 只读面契约（D-13 scope ⑤：/routing 拓扑 + /providers 单例修正）
# --------------------------------------------------------------------------- #

@pytest.fixture()
def client(monkeypatch):
    tmp_engine, S = _memory_db()
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


class TestRoutingHttpContract:

    def test_routing_endpoint_200_no_auth_structure(self, client):
        c, _db = client
        r = c.get("/api/ai/routing")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["supported_task_types"] == [
            "bid_analysis", "document_summary", "solution_generation"]
        # 静态表原样暴露
        assert body["static_routes"]["bid_analysis"] == {
            "provider_id": "mock", "model_id": "mock-analysis"}
        assert body["static_routes"]["solution_generation"] == {
            "provider_id": "mock", "model_id": "mock-generation"}
        # 每个 task_type：strategy + 有效候选序列
        for task in body["supported_task_types"]:
            entry = body["routes"][task]
            assert entry["strategy"] == "static"
            assert len(entry["candidates"]) == 1
            candidate = entry["candidates"][0]
            assert set(candidate) == {"provider_id", "model_id", "capability"}
        assert body["routes"]["bid_analysis"]["candidates"][0] == {
            "provider_id": "mock", "model_id": "mock-analysis",
            "capability": CAPABILITY_ANALYSIS}

    def test_routing_endpoint_reflects_chain_topology_after_injection(
            self, client, monkeypatch):
        # 注入链式单例：bid_analysis 显 fallback_chain 双候选；无链
        # task_type 维持静态（mixed registry 含 mock 目标）
        c, _db = client
        gw = AIGateway(
            registry=_mixed_registry(),
            router=ModelRouter(routing_profile=RoutingProfile(_CHAIN)),
            accounting=TokenAccounting(),
            providers={"mock": MockProvider(), "p1": _FlakyProvider(),
                       "p2": _OkProvider()},
        )
        monkeypatch.setattr(ai_router_mod, "_GATEWAY", gw)

        body = c.get("/api/ai/routing").json()
        entry = body["routes"]["bid_analysis"]
        assert entry["strategy"] == STRATEGY_FALLBACK_CHAIN
        assert [(x["provider_id"], x["model_id"])
                for x in entry["candidates"]] == [("p1", "m1"), ("p2", "m2")]
        # 未声明链的 task_type 仍静态（向后兼容可观测）
        assert body["routes"]["document_summary"]["strategy"] == "static"
        assert body["routes"]["document_summary"]["candidates"] == [{
            "provider_id": "mock", "model_id": "mock-analysis",
            "capability": CAPABILITY_ANALYSIS}]
        # supported_task_types 并集不变（链未引入新 task_type）
        assert body["supported_task_types"] == [
            "bid_analysis", "document_summary", "solution_generation"]

    def test_routing_endpoint_unavailable_fail_closed_observability(
            self, client, monkeypatch):
        # 全无效链 → strategy="unavailable" + error（禁静默省略）
        c, _db = client
        gw = AIGateway(
            registry=_mixed_registry(),
            router=ModelRouter(routing_profile=RoutingProfile(
                {"solution_generation": (("ghost", "g"),)})),
            accounting=TokenAccounting(),
            providers={"mock": MockProvider()},
        )
        monkeypatch.setattr(ai_router_mod, "_GATEWAY", gw)

        body = c.get("/api/ai/routing").json()
        entry = body["routes"]["solution_generation"]
        assert entry["strategy"] == "unavailable"
        assert entry["candidates"] == []
        assert "error" in entry and "no usable candidate" in entry["error"]
        # 其余 task_type 不受影响（静态目标在 mixed registry 中有效）
        assert body["routes"]["bid_analysis"]["strategy"] == "static"

    def test_providers_endpoint_matches_singleton_registry(self, client):
        c, _db = client
        r = c.get("/api/ai/providers")
        assert r.status_code == 200, r.text
        body = r.json()
        ids = [p["provider_id"] for p in body["providers"]]
        # 端点所见即网关所用：与 _GATEWAY 单例真实注册表一致
        assert ids == [p.provider_id for p in
                       ai_router_mod._GATEWAY.registry.list_providers()]
        assert ids == ["mock"]
        provider = body["providers"][0]
        assert set(provider) == {"provider_id", "display_name", "enabled",
                                 "metadata"}
        # 无凭证泄露（描述符不含 api_key；metadata 无敏感键）
        dumped = json.dumps(body, ensure_ascii=False)
        assert "api_key" not in dumped and "secret" not in dumped.lower()

    def test_routing_and_health_supported_task_types_consistent(self, client):
        c, _db = client
        routing_types = c.get("/api/ai/routing").json()["supported_task_types"]
        health = c.get("/api/ai/health").json()
        assert routing_types == health["supported_task_types"]
        assert routing_types == sorted(routing_types)  # 确定性排序
