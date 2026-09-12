"""Workflow → Agent 工具调用桥（Phase 10.4-F）。

职责单一：把工作流节点传来的**已解析 principal** 装配成 Agent 工具执行上下文，
再经 ``AgentRuntime.execute_tool`` 走完整安全门禁（allowlist → 身份 → 权限 →
Task Scope → 写操作人工确认 → 入参 JSON Schema）。

边界：
- 本模块**允许** import 数据层与 agent 业务实现（对应 ``workflow_runtime`` 侧的
  ``AgentToolInvoker`` 抽象，装配层不 import 这两者）。
- ``principal_id`` 必须是身份桥解析出的 **TenantUser 主键**；本桥不做任何
  "回退为 legacy User.id" 的兜底——``permissions_of_user`` 按 TenantUser 主键查权限，
  数字碰撞会直接越权。
- 写操作（risk=write/external）在无 ``confirmation_verifier`` 时由 Agent 工具层
  fail closed 抛错；本桥不代批确认。
"""
from __future__ import annotations

from typing import Any, Optional

from ai.agent import (
    AgentRuntime,
    AgentToolExecutionContext,
)
from ai.agent.bid_tools import build_bid_agent_runtime
from ai.agent.tools import AgentToolConfirmationVerifier


class AgentToolBridge:
    """``workflow_runtime.AgentToolInvoker`` 的真实实现（持有 AgentRuntime）。"""

    def __init__(self, runtime: AgentRuntime) -> None:
        if not isinstance(runtime, AgentRuntime):
            raise TypeError("runtime 必须是 AgentRuntime")
        self._runtime = runtime

    @property
    def runtime(self) -> AgentRuntime:
        return self._runtime

    def invoke(
        self,
        *,
        agent_id: str,
        tool_name: str,
        arguments: dict,
        tenant_id: int,
        principal_id: int,
        task_id: str,
        trace_id: Optional[str] = None,
    ) -> dict:
        """以 principal 身份调用工具；门禁失败抛 AgentToolError（由引擎标记 FAILED）。"""
        if not isinstance(principal_id, int) or principal_id <= 0:
            raise ValueError("principal_id 必须是身份桥解析出的正整数 TenantUser 主键")
        context = AgentToolExecutionContext(
            agent_id=agent_id,
            tool_name=tool_name,
            arguments=dict(arguments or {}),
            tenant_id=tenant_id,
            # RBAC 主体 = TenantUser 主键（不是 legacy User.id）
            user_id=principal_id,
            task_id=task_id,
            trace_id=trace_id,
            metadata={"source": "workflow", "principal_id": principal_id},
        )
        return self._runtime.execute_tool(context)


def build_workflow_agent_bridge(
    db: Any,
    confirmation_verifier: Optional[AgentToolConfirmationVerifier] = None,
) -> AgentToolBridge:
    """装配真实业务服务 + RBAC 的调用桥（写工具无确认器时 fail closed）。"""
    return AgentToolBridge(
        build_bid_agent_runtime(db, confirmation_verifier=confirmation_verifier))
