"""Agent Runtime（TASK-009）：Agent 执行编排。

职责：根据 AgentDefinition + AgentExecutionContext，把 Agent 的一次能力调用
委托给底层 AI 执行链执行。

边界（docs/task-roadmap.md）：
- Agent 位于 `Business → Agent → AI Gateway → Model Router → ...`。
- AgentRuntime 不直接接触 Provider / Model / HTTP / Gateway Adapter；
  它把 capability 委托给注入的「执行器」（AIService.generate），
  由执行器走完整的 Router→Gateway→Adapter→Transport 链。
- 因此 AgentRuntime 只依赖一个薄接口 `execute(capability, **kwargs) -> dict`，
  任何满足该签名的执行器（AIService / 测试 Fake）都能注入。
- 不硬编码模型 / Provider；不实现业务 Agent（本阶段仅 Runtime）。

依赖方向：runtime → entities / registry（不依赖 ai.service 具体类型，
仅依赖其调用签名，避免在 Runtime 与 Service 之间产生强耦合）。
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from .entities import AgentDefinition, AgentExecutionContext
from .registry import AgentRegistry


# 执行器类型：接收能力与执行上下文，返回业务 dict（与 AIService.generate 签名对齐）
AgentExecutor = Callable[..., dict]


class AgentRuntimeError(Exception):
    """Agent 执行失败。"""


class AgentCapabilityNotSupportedError(AgentRuntimeError):
    """Agent 未声明该能力。"""


class AgentRuntime:
    """Agent 执行运行时。

    构造：
        registry: AgentRegistry
        executor: 底层执行器（通常是 AIService.generate 的包装）。
                  需满足 execute(agent, ctx) -> dict 或任意 callable，
                  通过 exc kwarg 传入上下文与提示词。
    """

    def __init__(
        self,
        registry: Optional[AgentRegistry] = None,
        executor: Optional[AgentExecutor] = None,
    ) -> None:
        self._registry = registry if registry is not None else AgentRegistry()
        # 默认执行器：委托 AIService.generate（能力驱动，走完整 AI 主链）
        self._executor = executor if executor is not None else self._default_execute

    @property
    def registry(self) -> AgentRegistry:
        return self._registry

    def register(self, agent: AgentDefinition) -> None:
        self._registry.register(agent)

    # ---------- 执行 ----------

    def execute(self, ctx: AgentExecutionContext) -> dict:
        """执行一次 Agent 能力调用。

        流程：
          1. 校验 Agent 存在；
          2. 校验 Agent 声明了该能力（否则抛 AgentCapabilityNotSupportedError）；
          3. 调用底层执行器，返回业务 dict。
        """
        agent = self._registry.get(ctx.agent_id)
        if not agent.has_capability(ctx.capability):
            raise AgentCapabilityNotSupportedError(
                f"Agent {ctx.agent_id!r} 未声明能力 {ctx.capability!r}")

        result = self._executor(agent, ctx)
        if not isinstance(result, dict):
            raise AgentRuntimeError("Agent 执行结果必须是 dict")
        return result

    def is_capability_supported(self, agent_id: str, capability: str) -> bool:
        a = self._registry.get_or_none(agent_id)
        return bool(a and a.has_capability(capability))

    # ---------- 默认执行器：委托 AIService.generate ----------

    def _default_execute(self, agent: AgentDefinition, ctx: AgentExecutionContext) -> dict:
        """默认执行：通过 AIService（能力驱动）执行。

        需要进程内已装配 AIService 单例。若未装配则抛错，
        由上层决定回退策略（与业务层 simulated 语义一致）。
        """
        from ..service import get_service

        svc = get_service()
        return svc.generate(
            ctx.capability,
            system_prompt=ctx.effective_system_prompt(agent),
            user_prompt=ctx.user_prompt,
            request_id=ctx.request_id,
            trace_id=ctx.trace_id,
            metadata={"agent_id": ctx.agent_id,
                      "tenant_id": ctx.tenant_id,
                      "user_id": ctx.user_id,
                      **(ctx.metadata or {})},
        )
