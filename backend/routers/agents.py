"""Phase 9.3 第一步 — Agent 工具目录 HTTP 面（只读，fail closed）。

GET /api/agents/{agent_id}/tools

- 身份 / 租户一律取自**服务端会话与已校验的租户成员关系**（``require_password_current`` +
  ``require_legacy_tenant``），忽略请求体 / 查询参数中的任何身份字段，杜绝跨租户伪造；
- 会话用户未在当前租户绑定 TenantUser 主体 → **403（fail closed）**；
- Agent 不存在 → 404；
- 只读：不执行任何工具、不写库、不调外部 Provider / MCP。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_console import (
    AgentCatalogNotFoundError,
    PrincipalNotBoundError,
    list_agent_tools,
)
from auth import require_password_current
from database import get_db
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/agents", tags=["agents"])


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
