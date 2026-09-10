"""Agent 层实体（TASK-009）：Agent Definition / Capability / Execution Context。

设计（docs/task-roadmap.md TASK-009）：
- 本阶段只建立 Runtime 基础设施，不实现具体业务 Agent（投标解析等业务 Agent
  属后续业务域 TASK-018+）。
- Agent 定义声明它「能调用的 AI 能力」（AgentCapability），底层由
  AgentRuntime 委托给 AIService（能力驱动门面）执行，从而保持
  `Business → Agent → AI Gateway → Model Router → ...` 主链边界，
  不直接接触 Provider / Model / HTTP。
- Execution Context 是单次 Agent 执行的运行时上下文（request_id / trace_id /
  tenant_id / 输入 / 参数），与 TASK-010 的「统一 Context Package」不同：
  后者是跨业务域的标准化上下文容器，属后续 TASK，本阶段不实现。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Optional


# ----------------------------------------------------------------------
# AgentCapability：Agent 可调用的 AI 能力
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class AgentCapability:
    """一个 Agent 可调用的能力（与 AIService 的能力 id 对齐）。

    capability：能力 id（如 bid_doc_parse / module_rewrite / strategy_suggest），
                由 AgentRuntime 原样传给 AIService.generate()。
    description：能力说明。
    required_context：该能力执行所需的上下文字段名列表（如 request_id）。
    """
    capability: str
    description: str = ""
    required_context: tuple[str, ...] = ()


# ----------------------------------------------------------------------
# AgentDefinition：Agent 的定义
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class AgentDefinition:
    """一个 Agent 的静态定义（注册后不可变）。

    agent_id：Agent 唯一标识（如 tender-analysis）。
    name：Agent 显示名。
    description：Agent 职责说明。
    capabilities：Agent 能调用的能力集合（frozen set of AgentCapability）。
    system_prompt：Agent 的基础系统提示（可为空，业务按需覆盖）。
    tool_names：Agent 被允许发现和调用的工具名 allowlist。
    """
    agent_id: str
    name: str
    description: str = ""
    capabilities: frozenset[AgentCapability] = frozenset()
    system_prompt: str = ""
    tool_names: frozenset[str] = frozenset()

    def has_capability(self, capability: str) -> bool:
        return any(c.capability == capability for c in self.capabilities)

    def has_tool(self, tool_name: str) -> bool:
        return tool_name in self.tool_names


# ----------------------------------------------------------------------
# AgentExecutionContext：单次 Agent 执行的运行时上下文
# ----------------------------------------------------------------------

@dataclass
class AgentExecutionContext:
    """一次 Agent 执行的上下文（不可直接当作业务数据）。

    agent_id：本次执行的目标 Agent。
    capability：本次要调用的能力。
    user_prompt：用户输入。
    system_prompt：可选，覆盖 Agent 定义中的系统提示。
    request_id / trace_id：链路追踪（透传到底层 AIService）。
    tenant_id / user_id：可选的归属信息（供审计与隔离，本阶段透传，不强制）。
    metadata：额外透传信息（不落敏感内容）。
    """
    agent_id: str
    capability: str
    user_prompt: str = ""
    system_prompt: Optional[str] = None
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: Optional[str] = None
    tenant_id: Optional[int] = None
    user_id: Optional[int] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def effective_system_prompt(self, agent: "AgentDefinition") -> str:
        """返回生效的系统提示：显式覆盖优先，否则用 Agent 定义的基础提示。"""
        return (self.system_prompt if self.system_prompt is not None
                else agent.system_prompt)
