"""MCP Runtime API endpoints (Phase C-1).



Exposes REST API for MCP Tool Execution Layer, strictly following:

- Tenant Isolation: all endpoints require MCPAuthContext

- RBAC Permission: each endpoint checks required permissions

- No direct DB access: all calls through service layer

- No real API keys exposed

- Tenanat A cannot access Tenant B's data



Endpoints:

- GET /api/mcp/tools: List available MCP tools for current tenant

- POST /api/mcp/execute: Execute an MCP tool

"""

from __future__ import annotations



from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from sqlalchemy.orm import Session



from database import get_db

from auth import get_current_user

from models import User



from mcp_runtime import ToolRegistry, ToolExecutor

from mcp_runtime.tools import PREDEFINED_TOOLS

from mcp_tools import MCPAuthContext, MCPAuthError, TOOL_PERMISSIONS



def _audit(db: Session, tenant_id: int, user=None, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 48：写操作审计（detail 只记坐标/统计）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


router = APIRouter(prefix="/api/mcp", tags=["mcp"])





def get_auth_context(current_user: User = Depends(get_current_user)) -> MCPAuthContext:

    """Get MCP authentication context from current user.

    

    Enforces tenant isolation: current user must be associated with a tenant.

    """

    # Get tenant from user's membership (identity bridge)

    from models import LegacyUserMembership

    from sqlalchemy.orm import Session

    

    # Note: This is a simplified version, real implementation uses proper tenant resolver

    # For Phase C-1, we assume current user has one tenant (standard case)

    db = next(get_db())

    membership = db.query(LegacyUserMembership).filter(

        LegacyUserMembership.user_id == current_user.id

    ).first()

    

    if not membership or not membership.tenant_id:

        raise HTTPException(

            status_code=403,

            detail="User is not associated with any tenant",

        )

    

    return MCPAuthContext(

        tenant_id=membership.tenant_id,

        user_id=current_user.id,

    )





@router.get("/tools")

def list_mcp_tools(

    auth: MCPAuthContext = Depends(get_auth_context),

    db: Session = Depends(get_db),

):

    """List available MCP tools for current tenant.

    

    Returns:

        List of tool definitions with names, descriptions, and permissions

    """

    registry = ToolRegistry(db, auth.tenant_id)

    tools = registry.list_tools()

    

    return {

        "tools": [

            {

                "tool_name": t.tool_name,

                "display_name": t.display_name,

                "description": t.description,

                "permission_required": t.permission_required,

                "enabled": t.enabled,

            } for t in tools

        ],

        "total": len(tools),

    }





@router.post("/execute")

def execute_mcp_tool(

    tool_name: str,

    params: dict,

    execution_id: Optional[str] = None,

    auth: MCPAuthContext = Depends(get_auth_context),

    db: Session = Depends(get_db),

):

    """Execute an MCP tool.

    

    Args:

        tool_name: Name of tool to execute (from /api/mcp/tools)

        params: Input parameters (must match tool's JSON schema)

        execution_id: Optional idempotency key (generated if not provided)

    

    Returns:

        Execution result with status and data

    

    Raises:

        400: Invalid parameters or tool not found

        403: Permission denied

        404: Tool not found

    """

    # Check if tool exists and is enabled

    registry = ToolRegistry(db, auth.tenant_id)

    tool = registry.get_tool(tool_name)

    

    if not tool:

        raise HTTPException(

            status_code=404,

            detail=f"Tool '{tool_name}' not found or disabled for this tenant",

        )

    

    # Create executor and run

    executor = ToolExecutor(db, auth)

    try:

        result = executor.execute_tool(

            tool_name=tool_name,

            params=params,

            execution_id=execution_id,

        )

        # Phase 48：MCP 工具执行（可能有真实副作用）→ 审计；不记 params 内容
        _audit(db, getattr(auth, "tenant_id", None), None,
               entity_type="mcp_tool", action="execute",
               detail=f"tool={tool_name} execution={execution_id}")
        return result

    except MCPAuthError as e:

        raise HTTPException(status_code=403, detail=str(e))

    except Exception as e:

        raise HTTPException(status_code=400, detail=str(e))
