"""Phase 9.3 — Agent 工具目录与对话闭环 HTTP 面（fail closed）。

GET /api/agents/{agent_id}/tools
GET /api/agents/{agent_id}/tasks
POST /api/agents/{agent_id}/chat

- 身份 / 租户一律取自**服务端会话与已校验的租户成员关系**（``require_password_current`` +
  ``require_legacy_tenant``），忽略请求体 / 查询参数中的任何身份字段，杜绝跨租户伪造；
- 会话用户未在当前租户绑定 TenantUser 主体 → **403（fail closed）**；
- Agent 不存在 → 404；
- tools 端点只读；chat 端点只允许服务端经 AgentRuntime 执行工具，写操作没有可信确认器时拒绝。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_console import (
    AgentCatalogNotFoundError,
    AgentChatDecisionError,
    AgentChatInputError,
    AgentChatRoundLimitError,
    AgentChatToolRejectedError,
    PrincipalNotBoundError,
    _default_decision_provider,
    chat_with_agent,
    list_agent_tasks,
    list_agent_tools,
)
from ai.service import AIServiceError, AIServiceUnavailableError
from auth import require_password_current
from database import get_db
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/agents", tags=["agents"])


def get_agent_decision_provider():
    """FastAPI 注入点；生产固定走 AIService，测试可替换为确定性执行器。"""
    return _default_decision_provider


@router.get("/{agent_id}/tools")
def agent_tools(
    agent_id: str,
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """列出该 Agent 对当前租户声明的可用工具（只读元数据）。"""
    if not agent_id.strip():
        raise HTTPException(status_code=404, detail="Agent 不存在")
    try:
        return list_agent_tools(
            db, agent_id=agent_id, tenant_id=tenant_id, user_id=user.id)
    except PrincipalNotBoundError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except AgentCatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{agent_id}/tasks")
def agent_tasks(
    agent_id: str,
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """列出当前服务端主体可见、明确分配给该 Agent 的任务范围摘要。"""
    try:
        return list_agent_tasks(
            db, agent_id=agent_id, tenant_id=tenant_id, user_id=user.id)
    except PrincipalNotBoundError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except AgentCatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AgentChatToolRejectedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/{agent_id}/chat")
def agent_chat(
    agent_id: str,
    payload: Any = Body(default=None),
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
    decision_provider=Depends(get_agent_decision_provider),
):
    """有界对话闭环；请求体中的身份/租户/确认字段一律忽略。"""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    try:
        return chat_with_agent(
            db,
            agent_id=agent_id,
            tenant_id=tenant_id,
            user_id=user.id,
            message=payload.get("message"),
            task_id=payload.get("task_id"),
            decision_provider=decision_provider,
        )
    except PrincipalNotBoundError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except AgentCatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AgentChatInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AgentChatToolRejectedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (AgentChatDecisionError, AgentChatRoundLimitError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except AIServiceUnavailableError as exc:
        raise HTTPException(status_code=503, detail="AI 服务当前不可用") from exc
    except AIServiceError as exc:
        raise HTTPException(status_code=502, detail="AI 服务返回无效结果") from exc
