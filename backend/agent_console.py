"""Phase 9.3 第一步 — Agent 工具目录（只读，fail closed）。

职责单一：把「已认证 legacy ``User`` + 已校验租户」经身份桥解析为 **TenantUser 主体**，
再返回某个 Agent 对该租户**声明的可用工具目录**（元数据，不含执行）。

红线（对齐 docs/roadmap.md Frozen Boundaries 与 identity_bridge 语义）：
- 解析失败一律 **fail closed**（抛 ``PrincipalNotBoundError``），**绝不**回退 legacy ``User.id``
  —— ``permissions_of_user`` 按 TenantUser 主键查权限，数字碰撞会直接越权；
- **只读**：本模块不执行任何工具、不写库、不调外部 HTTP / Provider / MCP；
- **解析 ≠ 授权**：目录只列 Agent allowlist 与注册中心的交集；真正的授权（RBAC / Task Scope /
  写操作人工确认）在 ``AgentRuntime.execute_tool`` 执行时由工具层判定，本接口不代判。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ai.agent.bid_tools import build_bid_agent_runtime
from ai.agent.registry import AgentNotFoundError
from identity_bridge import resolve_principal


class AgentConsoleError(Exception):
    """Agent 控制台基础错误。"""


class PrincipalNotBoundError(AgentConsoleError):
    """会话用户在当前租户未绑定 TenantUser 主体（fail closed）。"""


class AgentCatalogNotFoundError(AgentConsoleError):
    """请求的 Agent 不在可信注册表中。"""


def _tool_payload(definition: Any) -> dict[str, Any]:
    """把工具定义转成可序列化的只读元数据（防御性，不泄露 handler）。"""
    return {
        "name": definition.name,
        "description": definition.description,
        "permission": definition.permission,
        "risk": definition.risk.value,
        "requires_task_scope": bool(definition.requires_task_scope),
        "input_schema": definition.input_schema,
    }


def list_agent_tools(
    db: Session,
    *,
    agent_id: str,
    tenant_id: int,
    user_id: int,
) -> dict[str, Any]:
    """返回 Agent 工具目录；主体未绑定 / agent 不存在时抛错（fail closed）。

    调用方（路由层）负责把 ``PrincipalNotBoundError`` → 403、
    ``AgentCatalogNotFoundError`` → 404。
    """
    principal = resolve_principal(db, user_id, tenant_id)
    if principal is None:
        raise PrincipalNotBoundError(
            "会话用户在当前租户未绑定 TenantUser 主体（fail closed）")

    runtime = build_bid_agent_runtime(db)
    try:
        agent = runtime.registry.get(agent_id)
    except AgentNotFoundError as exc:
        raise AgentCatalogNotFoundError(f"Agent 不存在: {agent_id}") from exc

    tools = runtime.list_tools(agent_id)
    return {
        "agent_id": agent.agent_id,
        "agent_name": agent.name,
        "agent_description": agent.description,
        "tenant_id": tenant_id,
        "principal_id": principal.id,
        "tool_count": len(tools),
        "tools": [_tool_payload(item) for item in tools],
    }
