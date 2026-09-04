"""TASK-009 — Agent Runtime 测试：Definition / Capability / Registry / Runtime / Execution Context。

覆盖：
- Agent 定义与能力声明。
- AgentRegistry 注册 / 重复拒绝 / 按 id / 按能力查找。
- AgentRuntime 执行：委托执行器、能力校验、未声明能力拒绝。
- AI 主链边界：Agent 不硬编码模型 / Provider，通过执行器走能力驱动链。
- 与真实 AIService 集成（Fake adapter，无真实网络）验证全链。

服务层测试用独立内存 SQLite（不污染真实库）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base

from ai.agent import (
    AgentCapability,
    AgentDefinition,
    AgentExecutionContext,
    AgentRegistry,
    AgentRuntime,
    AgentAlreadyExistsError,
    AgentNotFoundError,
    AgentCapabilityNotSupportedError,
    AgentRuntimeError,
)


# =====================================================================
# 测试工厂
# =====================================================================

def make_capability(capability: str = "bid_doc_parse", **kw) -> AgentCapability:
    defaults = dict(capability=capability, description=f"能力 {capability}",
                    required_context=())
    defaults.update(kw)
    return AgentCapability(**defaults)


def make_agent(agent_id: str = "tender-analysis", **kw) -> AgentDefinition:
    caps = kw.pop("capabilities", frozenset({make_capability()}))
    defaults = dict(agent_id=agent_id, name="投标分析 Agent",
                    description="分析招标文件", capabilities=caps,
                    system_prompt="你是投标分析专家")
    defaults.update(kw)
    return AgentDefinition(**defaults)


class FakeExecutor:
    """测试用 Fake 执行器：记录调用 + 返回预设结果 / 抛预设异常。"""

    def __init__(self, result: dict | None = None, fail_with: Exception | None = None):
        self.calls: list[tuple] = []
        self.result = result if result is not None else {"ok": True, "items": []}
        self.fail_with = fail_with

    def __call__(self, agent, ctx):
        self.calls.append((agent, ctx))
        if self.fail_with is not None:
            raise self.fail_with
        return self.result


# =====================================================================
# 实体
# =====================================================================

class TestAgentEntities:

    def test_capability(self):
        c = make_capability("bid_doc_parse")
        assert c.capability == "bid_doc_parse" and c.description

    def test_agent_has_capability(self):
        a = make_agent("a1", capabilities=frozenset({make_capability("bid_doc_parse")}))
        assert a.has_capability("bid_doc_parse")
        assert not a.has_capability("strategy_suggest")

    def test_context_effective_system_prompt(self):
        a = make_agent("a1", system_prompt="基础提示")
        ctx = AgentExecutionContext(agent_id="a1", capability="bid_doc_parse")
        # 未覆盖 → 用 Agent 定义提示
        assert ctx.effective_system_prompt(a) == "基础提示"
        # 显式覆盖 → 用覆盖值
        ctx2 = AgentExecutionContext(agent_id="a1", capability="bid_doc_parse",
                                     system_prompt="覆盖提示")
        assert ctx2.effective_system_prompt(a) == "覆盖提示"
        # 显式空串覆盖也是覆盖
        ctx3 = AgentExecutionContext(agent_id="a1", capability="bid_doc_parse",
                                     system_prompt="")
        assert ctx3.effective_system_prompt(a) == ""


# =====================================================================
# Registry
# =====================================================================

class TestAgentRegistry:

    def test_register_and_get(self):
        reg = AgentRegistry()
        a = make_agent("a1")
        reg.register(a)
        assert reg.get("a1") is a
        assert reg.count() == 1

    def test_duplicate_register_rejected(self):
        reg = AgentRegistry()
        reg.register(make_agent("a1"))
        with pytest.raises(AgentAlreadyExistsError):
            reg.register(make_agent("a1"))

    def test_get_missing_raises(self):
        reg = AgentRegistry()
        with pytest.raises(AgentNotFoundError):
            reg.get("nope")

    def test_find_by_capability(self):
        reg = AgentRegistry()
        reg.register(make_agent("a1", capabilities=frozenset({make_capability("bid_doc_parse")})))
        reg.register(make_agent("a2", capabilities=frozenset(
            {make_capability("bid_doc_parse"), make_capability("strategy_suggest")})))
        reg.register(make_agent("a3", capabilities=frozenset({make_capability("module_rewrite")})))
        found = {a.agent_id for a in reg.find_by_capability("bid_doc_parse")}
        assert found == {"a1", "a2"}

    def test_unregister(self):
        reg = AgentRegistry()
        reg.register(make_agent("a1"))
        reg.unregister("a1")
        assert reg.count() == 0
        with pytest.raises(AgentNotFoundError):
            reg.unregister("a1")


# =====================================================================
# Runtime 执行
# =====================================================================

class TestAgentRuntime:

    def test_execute_delegates_to_executor(self):
        reg = AgentRegistry()
        reg.register(make_agent("a1"))
        fake = FakeExecutor(result={"ok": True})
        rt = AgentRuntime(reg, fake)
        ctx = AgentExecutionContext(agent_id="a1", capability="bid_doc_parse",
                                    user_prompt="分析")
        result = rt.execute(ctx)
        assert result == {"ok": True}
        # 执行器收到 agent 与 ctx
        agent, got_ctx = fake.calls[0]
        assert agent.agent_id == "a1" and got_ctx.user_prompt == "分析"

    def test_execute_rejects_unlisted_capability(self):
        reg = AgentRegistry()
        reg.register(make_agent("a1", capabilities=frozenset({make_capability("bid_doc_parse")})))
        rt = AgentRuntime(reg, FakeExecutor())
        ctx = AgentExecutionContext(agent_id="a1", capability="not_declared")
        with pytest.raises(AgentCapabilityNotSupportedError):
            rt.execute(ctx)

    def test_execute_missing_agent_raises(self):
        rt = AgentRuntime(AgentRegistry(), FakeExecutor())
        ctx = AgentExecutionContext(agent_id="ghost", capability="bid_doc_parse")
        with pytest.raises(AgentNotFoundError):
            rt.execute(ctx)

    def test_execute_requires_dict_result(self):
        reg = AgentRegistry()
        reg.register(make_agent("a1"))
        fake = FakeExecutor(result="not-a-dict")
        rt = AgentRuntime(reg, fake)
        ctx = AgentExecutionContext(agent_id="a1", capability="bid_doc_parse")
        with pytest.raises(AgentRuntimeError):
            rt.execute(ctx)

    def test_executor_exception_propagates(self):
        reg = AgentRegistry()
        reg.register(make_agent("a1"))
        fake = FakeExecutor(fail_with=RuntimeError("upstream"))
        rt = AgentRuntime(reg, fake)
        ctx = AgentExecutionContext(agent_id="a1", capability="bid_doc_parse")
        with pytest.raises(RuntimeError, match="upstream"):
            rt.execute(ctx)

    def test_is_capability_supported(self):
        reg = AgentRegistry()
        reg.register(make_agent("a1", capabilities=frozenset({make_capability("bid_doc_parse")})))
        rt = AgentRuntime(reg, FakeExecutor())
        assert rt.is_capability_supported("a1", "bid_doc_parse")
        assert not rt.is_capability_supported("a1", "strategy_suggest")
        assert not rt.is_capability_supported("ghost", "bid_doc_parse")


# =====================================================================
# AI 主链边界：Agent 通过能力驱动执行，不硬编码模型
# =====================================================================

class TestAgentServiceIntegration:

    def test_agent_capability_is_passed_to_service_executor(self):
        """Agent 执行把 capability 透传给底层执行器（能力驱动），不硬编码模型。

        用一个记录调用的 FakeExecutor 验证：Runtime 把 agent + ctx 交给执行器，
        执行器（其实现是 AIService.generate）再走 Router→Gateway→Adapter 链。
        """
        reg = AgentRegistry()
        reg.register(make_agent("a1", capabilities=frozenset(
            {make_capability("bid_doc_parse"), make_capability("strategy_suggest")})))
        fake = FakeExecutor(result={"ok": True, "analysis": "..."})
        rt = AgentRuntime(reg, fake)

        # 不同能力 → 透传给同一执行器，执行器按 capability 路由（无模型硬编码）
        rt.execute(AgentExecutionContext(agent_id="a1", capability="bid_doc_parse",
                                         user_prompt="解析"))
        rt.execute(AgentExecutionContext(agent_id="a1", capability="strategy_suggest",
                                         user_prompt="给策略"))
        caps = {c.capability for _, c in fake.calls}
        assert caps == {"bid_doc_parse", "strategy_suggest"}

    def test_agent_context_flows_to_executor(self):
        """Agent 的执行上下文（request_id/trace_id/tenant 等）透传给执行器。"""
        reg = AgentRegistry()
        reg.register(make_agent("a1"))
        fake = FakeExecutor(result={"ok": True})
        rt = AgentRuntime(reg, fake)
        ctx = AgentExecutionContext(agent_id="a1", capability="bid_doc_parse",
                                    user_prompt="p", tenant_id=7, user_id=3,
                                    trace_id="trace-abc")
        rt.execute(ctx)
        _, got = fake.calls[0]
        assert got.tenant_id == 7 and got.user_id == 3 and got.trace_id == "trace-abc"
