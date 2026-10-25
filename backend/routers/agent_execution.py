"""Phase C-4 Agent + Context + MCP Integration API endpoints.



Exposes:

- POST /api/agent/executions: Execute an Agent task with full lifecycle

- GET /api/agent/executions/{execution_id}: Get execution status

- POST /api/agent/executions/{execution_id}/approve: Approve AI output (Human Gate)

- POST /api/agent/executions/{execution_id}/reject: Reject AI output (Human Gate)



Security:

- Strict Tenant Isolation: all operations bound to tenant_id

- Canonical Authority: read-only operations from business services

- Human Gate enforcement: all AI output requires manual review

- No direct business data modification (write operations only via approval)

"""

from __future__ import annotations



from typing import Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from sqlalchemy.orm import Session



from database import get_db

from auth import get_current_user

# W2-B03 P0 修复：require_legacy_tenant 定义在 legacy_tenant_http
# （auth 无此符号），原 `from auth import ..., require_legacy_tenant`
# 导致本路由模块 ImportError → main.py 全应用崩溃。
from legacy_tenant_http import require_legacy_tenant

from models import User, LegacyUserMembership

from agent_runtime import AgentExecutor, HumanGate

from agent_runtime.models import AgentTask

from agent_runtime.context import ContextBuilder

from agent_runtime.gate import HumanGate as GateStatus



router = APIRouter(prefix="/api/agent", tags=["agent-execution"])





def get_tenant_id(db: Session, user_id: int) -> int:

    """Get tenant ID from current user membership (security boundary)."""

    membership = db.query(LegacyUserMembership).filter(

        LegacyUserMembership.user_id == user_id

    ).first()

    

    if not membership or not membership.tenant_id:

        raise HTTPException(

            status_code=403,

            detail="User not associated with any tenant"

        )

    

    return membership.tenant_id





@router.post("/executions", response_model=Dict[str, Any])

def execute_agent_task(

    agent_name: str,

    project_id: int,

    request_id: Optional[str] = Query(None, description="Idempotency key"),

    current_user: User = Depends(get_current_user),

    db: Session = Depends(get_db),

) -> Dict[str, Any]:

    """Execute an Agent task with full lifecycle management.

    

    This is the core execution endpoint for Phase C-4 Agent + Context + MCP Integration.

    Enforces:

    - Tenant Isolation (strict)

    - Idempotency (request_id-based)

    - Human Gate (result starts in WAITING_HUMAN state)

    - Context Intelligence integration (builds project context)

    - MCP Tool integration (selects and executes tools)

    

    Args:

        agent_name: Name of Agent to execute (from /api/agents/definitions)

        project_id: Project ID to execute on

        request_id: Optional idempotency key (generated if not provided)

    

    Returns:

        Execution result with status and task ID

    """

    # Get tenant ID (security boundary - never trust request data)

    tenant_id = get_tenant_id(db, current_user.id)

    

    try:

        # Initialize AgentExecutor with tenant isolation

        executor = AgentExecutor(db, tenant_id)

        

        # Execute task with full lifecycle

        result = executor.execute_task(

            agent_name=agent_name,

            project_id=project_id,

            request_id=request_id,

            user_id=current_user.id,

        )

        

        # Phase 47：Agent 执行会创建执行记录（真实落库）→ 审计；不记任务输入内容
        from audit_ops import audit_write, principal_of
        audit_write(db, tenant_id, entity_type="agent_execution", action="execute",
                    principal=principal_of(db, tenant_id, current_user),
                    detail=f"agent={agent_name} project={project_id}")

        return {

            "success": True,

            "execution": result,

            "security_flags": {

                "is_ai_generated": True,

                "requires_human_review": True,

                "allow_auto_apply": False,

            }

        }

        

    except ValueError as e:

        raise HTTPException(status_code=400, detail=str(e))

    except PermissionError as e:

        raise HTTPException(status_code=403, detail=str(e))

    except Exception as e:

        raise HTTPException(status_code=500, detail=f"Agent execution failed: {str(e)}")





@router.get("/executions/{execution_id}", response_model=Dict[str, Any])

def get_agent_execution(

    execution_id: int,

    current_user: User = Depends(get_current_user),

    db: Session = Depends(get_db),

) -> Dict[str, Any]:

    """Get Agent execution status and details.

    

    Enforces:

    - Tenant Isolation (only access to own tenant's executions)

    - Full audit trail (state, steps, timing)

    - Human Gate status

    

    Args:

        execution_id: Agent execution task ID

    

    Returns:

        Execution details with step status and Human Gate status

    """

    # Get tenant ID

    tenant_id = get_tenant_id(db, current_user.id)

    

    # Get task with tenant isolation

    task = db.query(AgentTask).filter(

        AgentTask.id == execution_id,

        AgentTask.tenant_id == tenant_id,

    ).first()

    

    if not task:

        raise HTTPException(status_code=404, detail="Execution not found")

    

    # Get steps for this task

    from agent_runtime.models import AgentExecutionStep

    steps = db.query(AgentExecutionStep).filter(

        AgentExecutionStep.task_id == execution_id

    ).all()

    

    # Get Human Gate status

    gate = HumanGate(db)

    gate_status = gate.get_status(execution_id)

    

    return {

        "execution_id": task.id,

        "request_id": task.request_id,

        "agent_id": task.agent_id,

        "project_id": task.project_id,

        "status": task.status,

        "is_waiting_human": task.status == GateStatus.STATUS_PENDING,

        "created_at": task.created_at.isoformat() if task.created_at else None,

        "started_at": task.started_at.isoformat() if task.started_at else None,

        "completed_at": task.completed_at.isoformat() if task.completed_at else None,

        "duration_ms": task.duration_ms,

        "output_summary": task.output_summary,

        "steps": [

            {

                "step_id": step.id,

                "step_type": step.step_type,

                "tool_name": step.tool_name,

                "status": step.status,

                "created_at": step.created_at.isoformat() if step.created_at else None,

                "result_summary": step.result_summary,

            } for step in steps

        ],

        "human_gate": {

            "status": gate_status["status"],

            "can_approve": gate_status["can_approve"],

            "can_reject": gate_status["can_reject"],

        },

    }





@router.post("/executions/{execution_id}/approve", response_model=Dict[str, Any])

def approve_agent_execution(

    execution_id: int,

    notes: Optional[str] = Query(None, description="Review notes"),

    current_user: User = Depends(get_current_user),

    db: Session = Depends(get_db),

) -> Dict[str, Any]:

    """Approve Agent execution result (Human Gate).

    

    Transitions execution from WAITING_HUMAN → APPROVED state.

    Only approved results can be applied to business data.

    

    Enforces:

    - Tenant Isolation

    - Can only approve executions in WAITING_HUMAN state

    - Audit trail for approver

    

    Args:

        execution_id: Agent execution task ID

        notes: Optional review notes

    

    Returns:

        Updated execution status with approval confirmation

    """

    tenant_id = get_tenant_id(db, current_user.id)

    

    # Verify task exists and belongs to tenant

    task = db.query(AgentTask).filter(

        AgentTask.id == execution_id,

        AgentTask.tenant_id == tenant_id,

    ).first()

    

    if not task:

        raise HTTPException(status_code=404, detail="Execution not found")

    

    try:

        gate = HumanGate(db)

        approved_task = gate.approve(

            task_id=execution_id,

            approved_by=current_user.username,

            notes=notes,

        )

        

        # Phase 47：人工批准（Human Gate 决策）→ 审计
        from audit_ops import audit_write, principal_of
        audit_write(db, tenant_id, entity_type="agent_task", action="approve",
                    principal=principal_of(db, tenant_id, current_user),
                    entity_id=execution_id, detail=f"by={current_user.username}")

        return {

            "success": True,

            "execution_id": approved_task.id,

            "status": approved_task.status,

            "message": f"Execution approved by {current_user.username}",

            "notes": notes,

        }

        

    except ValueError as e:

        raise HTTPException(status_code=400, detail=str(e))





@router.post("/executions/{execution_id}/reject", response_model=Dict[str, Any])

def reject_agent_execution(

    execution_id: int,

    reason: str = Query(..., description="Rejection reason"),

    current_user: User = Depends(get_current_user),

    db: Session = Depends(get_db),

) -> Dict[str, Any]:

    """Reject Agent execution result (Human Gate).

    

    Transitions execution from WAITING_HUMAN → REJECTED state.

    Rejected results cannot be applied to business data.

    

    Enforces:

    - Tenant Isolation

    - Can only reject executions in WAITING_HUMAN state

    - Audit trail for rejection

    

    Args:

        execution_id: Agent execution task ID

        reason: Rejection reason (required)

    

    Returns:

        Updated execution status with rejection confirmation

    """

    tenant_id = get_tenant_id(db, current_user.id)

    

    # Verify task exists and belongs to tenant

    task = db.query(AgentTask).filter(

        AgentTask.id == execution_id,

        AgentTask.tenant_id == tenant_id,

    ).first()

    

    if not task:

        raise HTTPException(status_code=404, detail="Execution not found")

    

    try:

        gate = HumanGate(db)

        rejected_task = gate.reject(

            task_id=execution_id,

            rejected_by=current_user.username,

            reason=reason,

        )

        

        # Phase 47：人工驳回（Human Gate 决策）→ 审计；reason 属主观评语不入审计
        from audit_ops import audit_write, principal_of
        audit_write(db, tenant_id, entity_type="agent_task", action="reject",
                    principal=principal_of(db, tenant_id, current_user),
                    entity_id=execution_id, detail=f"by={current_user.username}")

        return {

            "success": False,

            "execution_id": rejected_task.id,

            "status": rejected_task.status,

            "message": f"Execution rejected by {current_user.username}",

            "reason": reason,

        }

        

    except ValueError as e:

        raise HTTPException(status_code=400, detail=str(e))





@router.get("/context/{project_id}", response_model=Dict[str, Any])

def get_agent_context(

    project_id: int,

    current_user: User = Depends(get_current_user),

    db: Session = Depends(get_db),

) -> Dict[str, Any]:

    """Build Agent context for a project (Phase C-4).

    

    This is the Context Intelligence API endpoint for Agent execution context.

    Enforces:

    - Tenant Isolation (strict)

    - Canonical Authority (read-only from business services)

    - No sensitive data exposure (filtered)

    - AI_GENERATED marking for Human Gate

    

    Args:

        project_id: Project ID to build context for

    

    Returns:

        Project context package ready for Agent execution

    """

    tenant_id = get_tenant_id(db, current_user.id)

    

    try:

        # Build project context (read-only)

        builder = ContextBuilder(db, tenant_id)

        context = builder.build_project_context(project_id)

        

        # Apply Human Gate marking for AI content

        context["is_ai_generated"] = True

        context["requires_human_review"] = True

        

        return {

            "success": True,

            "project_id": project_id,

            "tenant_id": tenant_id,

            "context": context,

            "security_flags": {

                "is_ai_generated": True,

                "requires_human_review": True,

                "allow_direct_write": False,

            }

        }

        

    except PermissionError as e:

        raise HTTPException(status_code=403, detail=str(e))

    except Exception as e:

        raise HTTPException(status_code=400, detail=f"Failed to build context: {str(e)}")
