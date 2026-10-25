"""Phase 9.3 / 9.4 — Agent 工具目录、对话闭环与人工确认 HTTP 面（fail closed）。

GET  /api/agents/{agent_id}/tools
GET  /api/agents/{agent_id}/tasks
POST /api/agents/{agent_id}/chat
POST /api/agents/{agent_id}/confirmations   （V1.0-84：写工具人工确认签发）
POST /api/agents/{agent_id}/executions      （V1.0-84：凭据消费 + 服务端执行）

- 身份 / 租户一律取自**服务端会话与已校验的租户成员关系**（``require_password_current`` +
  ``require_legacy_tenant``），忽略请求体 / 查询参数中的任何身份字段，杜绝跨租户伪造；
- 会话用户未在当前租户绑定 TenantUser 主体 → **403（fail closed）**；
- Agent 不存在 → 404；
- tools 端点只读；chat 端点只允许服务端经 AgentRuntime 执行工具，写操作没有可信确认器时拒绝；
- 确认凭据由服务端签发（绑定主体 / 工具 / Task Scope / 参数快照，TTL + 单次使用），
  执行阶段客户端只能回传 ``confirmation_id``，不能新增或改写任何参数。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_confirmation import (
    AgentConfirmationInputError,
    AgentConfirmationRejectedError,
    execute_confirmed,
    issue_confirmation,
)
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
from ai.agent.tools import AgentToolError, AgentToolInputValidationError
from ai.service import AIServiceError, AIServiceUnavailableError
from auth import require_password_current
from database import get_db
from legacy_tenant_http import require_legacy_tenant

def _audit(db: Session, tenant_id: int, user, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 47：Agent 侧写操作审计（detail 只记坐标，不记对话/工具参数原文）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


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
        out = chat_with_agent(
            db,
            agent_id=agent_id,
            tenant_id=tenant_id,
            user_id=user.id,
            message=payload.get("message"),
            task_id=payload.get("task_id"),
            decision_provider=decision_provider,
        )
        # Phase 47：Agent 对话会产生工具调用/成本 → 审计；不记对话内容
        _audit(db, tenant_id, user, entity_type="agent_chat", action="chat",
               detail=f"agent={agent_id}")
        return out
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


def _map_confirmation_errors(exc: Exception) -> HTTPException:
    """确认凭据错误 → HTTP 语义（fail closed，不泄露内部细节）。"""
    if isinstance(exc, PrincipalNotBoundError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, AgentCatalogNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, AgentConfirmationInputError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, (AgentConfirmationRejectedError,
                        AgentChatToolRejectedError)):
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=502, detail="确认执行未通过服务端校验")


@router.post("/{agent_id}/confirmations")
def agent_confirmation_issue(
    agent_id: str,
    payload: Any = Body(default=None),
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """为写工具签发短时效、单次使用的人工确认凭据（服务端全量预检）。"""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    try:
        out = issue_confirmation(
            db,
            agent_id=agent_id,
            tenant_id=tenant_id,
            user_id=user.id,
            tool_name=payload.get("tool"),
            task_id=payload.get("task_id"),
            arguments=payload.get("arguments"),
        )
        # Phase 47：确认凭据签发（等价于授权执行工具）→ 审计
        _audit(db, tenant_id, user, entity_type="agent_confirmation", action="issue",
               detail=f"agent={agent_id} tool={payload.get('tool')}")
        return out
    except (PrincipalNotBoundError, AgentCatalogNotFoundError,
            AgentConfirmationInputError, AgentConfirmationRejectedError) as exc:
        raise _map_confirmation_errors(exc) from exc


@router.post("/{agent_id}/executions")
def agent_confirmation_execute(
    agent_id: str,
    payload: Any = Body(default=None),
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """消费确认凭据并以服务端身份执行签发时固化的参数快照。"""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    try:
        out = execute_confirmed(
            db,
            agent_id=agent_id,
            tenant_id=tenant_id,
            user_id=user.id,
            confirmation_id=payload.get("confirmation_id"),
        )
        # Phase 47：写工具实际执行（真实副作用）→ 审计
        _audit(db, tenant_id, user, entity_type="agent_confirmation", action="execute",
               detail=f"agent={agent_id} confirmation={payload.get('confirmation_id')}")
        return out
    except (PrincipalNotBoundError, AgentCatalogNotFoundError,
            AgentConfirmationInputError, AgentConfirmationRejectedError,
            AgentChatToolRejectedError) as exc:
        raise _map_confirmation_errors(exc) from exc
    except AgentToolInputValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AgentToolError as exc:
        raise HTTPException(status_code=403, detail="工具执行被安全策略拒绝") from exc
