"""Agent Registry（TASK-009）：Agent 的注册与查找。

内存型注册中心，与 ProviderRegistry / ModelRegistry（TASK-002）模式一致。
"""
from __future__ import annotations

from .entities import AgentDefinition


class AgentError(Exception):
    """Agent 层基础错误。"""


class AgentAlreadyExistsError(AgentError):
    """Agent 已存在。"""


class AgentNotFoundError(AgentError):
    """Agent 不存在。"""


class AgentRegistry:
    """内存型 Agent 注册中心。

    支持注册 / 按 id 查找 / 按能力查找 / 列出全部 / 反注册。
    """

    def __init__(self) -> None:
        self._agents: dict[str, AgentDefinition] = {}

    # ---------- 注册 ----------

    def register(self, agent: AgentDefinition) -> None:
        if not agent or not agent.agent_id:
            raise AgentError("agent_id 不能为空")
        if agent.agent_id in self._agents:
            raise AgentAlreadyExistsError(f"Agent 已存在: {agent.agent_id}")
        self._agents[agent.agent_id] = agent

    def unregister(self, agent_id: str) -> None:
        if agent_id not in self._agents:
            raise AgentNotFoundError(f"Agent 不存在: {agent_id}")
        del self._agents[agent_id]

    # ---------- 查找 ----------

    def get(self, agent_id: str) -> AgentDefinition:
        a = self._agents.get(agent_id)
        if a is None:
            raise AgentNotFoundError(f"Agent 不存在: {agent_id}")
        return a

    def get_or_none(self, agent_id: str) -> AgentDefinition | None:
        return self._agents.get(agent_id)

    def find_by_capability(self, capability: str) -> list[AgentDefinition]:
        """返回全部声明了该能力的 Agent（供路由 / 发现）。"""
        return [a for a in self._agents.values() if a.has_capability(capability)]

    def list(self) -> list[AgentDefinition]:
        return list(self._agents.values())

    def count(self) -> int:
        return len(self._agents)

    def has(self, agent_id: str) -> bool:
        return agent_id in self._agents
