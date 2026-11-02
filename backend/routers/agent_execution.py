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



from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from agent_runtime.batch_gate import (
    BatchHumanGate,
    BatchNotFoundError,
    BatchRequestError,
    BatchStateError,
)

from fastapi import APIRouter, Depends, HTTPException, Query

from sqlalchemy.orm import Session



from database import get_db

from auth import require_password_current

# W2-B03 P0 修复：require_legacy_tenant 定义在 legacy_tenant_http
# （auth 无此符号），原 `from auth import ..., require_legacy_tenant`
# 导致本路由模块 ImportError → main.py 全应用崩溃。
from legacy_tenant_http import require_legacy_tenant

from models import User

from agent_runtime import AgentExecutor, HumanGate

from agent_runtime.models import AgentTask

from agent_runtime.context import ContextBuilder

from agent_runtime.gate import HumanGate as GateStatus



import rbac



router = APIRouter(prefix="/api/agent", tags=["agent-execution"])



# ----------------------------------------------------------------------
# C-5.7（存量缺口补齐）— Agent 执行 Human Gate：单条 / 批量 approve / reject
# 独立 RBAC 权限点 `agent.review` 的强制判定（最小授权，与 quote.review /
# selection.review 范式一致：单点覆盖 approve + reject 两类人工决策）。
# AI 不得自行通过；复用 external_agent_collaboration._enforce_permission 的
# 安全范式：优先真实 RBAC 判定（身份桥 TenantUser 主体），未绑定 TenantUser
# 的纯 legacy 会话回退至 User.role 白名单（["admin","manager"]），绝不放宽到
# 「无权限也放行」——已绑定 TenantUser 但无权限则 fail closed（403）。
# ----------------------------------------------------------------------

def _enforce_review_permission(db: Session, tenant_id: int, current_user: User) -> None:
    """强制 Human Gate 审批权限（agent.review），含 legacy admin/manager 回退。"""
    from identity_bridge import principal_id
    tenant_user_id = principal_id(db, current_user.id, tenant_id)
    if tenant_user_id is not None:
        if rbac.has_permission(db, tenant_id, tenant_user_id, "agent.review"):
            return
        # 已绑定 TenantUser 但无对应权限 → fail closed（不回退 legacy role）
        raise HTTPException(
            status_code=403,
            detail="Permission denied: requires agent.review",
        )
    # 未绑定 TenantUser（纯 legacy 会话）：回退到角色白名单
    if current_user.role not in ("admin", "manager"):
        raise HTTPException(
            status_code=403,
            detail="Permission denied: requires agent.review",
        )




# CTL-2（Architecture Controller 裁决 D-06）：租户上下文改用平台 canonical 依赖
# require_legacy_tenant——显式 X-Tenant-ID 请求头 + 活跃租户成员校验（fail closed：
# 未指定且成员关系不唯一 → 403；指定但不属于该用户 → 404），替换原「当前用户首个
# LegacyUserMembership」无排序推导（多成员用户语义歧义）。原 get_tenant_id() 删除，
# 杜绝两条并行的租户推导路径。


@router.post("/executions", response_model=Dict[str, Any])

def execute_agent_task(

    agent_name: str,

    project_id: int,

    request_id: Optional[str] = Query(None, description="Idempotency key"),

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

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

    try:

        # Initialize AgentExecutor with tenant isolation

        executor = AgentExecutor(db, tenant_id)

        

        # Execute task with full lifecycle

        result = executor.execute_task(

            agent_name=agent_name,

            project_id=project_id,

            request_id=request_id,

            user_id=user.id,

        )

        

        # Phase 47：Agent 执行会创建执行记录（真实落库）→ 审计；不记任务输入内容
        from audit_ops import audit_write, principal_of
        audit_write(db, tenant_id, entity_type="agent_execution", action="execute",
                    principal=principal_of(db, tenant_id, user),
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

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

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

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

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





# ---------------------------------------------------------------------------
# C-5.7 / D-16 — Batch Human Gate（批处理审批）
#
# 路由声明位置是硬约束：FastAPI 按声明顺序匹配，`/executions/{execution_id}/approve`
# 的 execution_id 声明为 int；若批处理端点在其后声明，`/executions/batch/approve`
# 会先命中带参路由、因 "batch" 无法转 int 而返回 422。故批处理端点必须在所有
# `/executions/{execution_id}/...` 声明之前注册。见 docs/authorization-decisions-v1.2.md D-16。
# ---------------------------------------------------------------------------


class BatchApproveRequest(BaseModel):
    """批处理批准请求体（D-16 §1）。"""

    execution_ids: List[int] = Field(default_factory=list)
    notes: Optional[str] = None


class BatchRejectRequest(BaseModel):
    """批处理驳回请求体（D-16 §1）：reason 为必填驳回理由。"""

    execution_ids: List[int] = Field(default_factory=list)
    reason: Optional[str] = None


def _run_batch_gate(
    *,
    db: Session,
    tenant_id: int,
    user: User,
    execution_ids: List[int],
    action: str,
    note: Optional[str],
) -> Dict[str, Any]:
    """执行一批人工决策，并把服务层异常映射为 400/404/409（D-16 §1）。"""
    from audit_ops import principal_of

    gate = BatchHumanGate(db, tenant_id)
    try:
        return gate.decide(
            execution_ids,
            action=action,
            actor=getattr(user, "username", None) or "unknown",
            note=note,
            principal=principal_of(db, tenant_id, user),
        )
    except BatchRequestError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except BatchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except BatchStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "BATCH_NOT_WAITING_HUMAN",
                "message": "One or more executions are not awaiting human review",
                "blocked": {str(k): v for k, v in exc.blocked.items()},
            },
        )


@router.post("/executions/batch/approve", response_model=Dict[str, Any])
def batch_approve_agent_executions(
    payload: BatchApproveRequest,
    user: User = Depends(require_password_current),
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """批量批准 Agent 执行结果（Human Gate，D-16）。

    语义与单条端点逐字一致：每条仍要求 WAITING_HUMAN、仍逐条写审计、仍禁止
    自动写业务数据；批量 ≠ 免审。预校验不通过时整批拒绝且零写入。
    """
    # C-5.7：批量审批同样强制 agent.review 权限点（批量 ≠ 免审）。
    _enforce_review_permission(db, tenant_id, user)
    return _run_batch_gate(
        db=db,
        tenant_id=tenant_id,
        user=user,
        execution_ids=payload.execution_ids,
        action="approve",
        note=payload.notes,
    )


@router.post("/executions/batch/reject", response_model=Dict[str, Any])
def batch_reject_agent_executions(
    payload: BatchRejectRequest,
    user: User = Depends(require_password_current),
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """批量驳回 Agent 执行结果（Human Gate，D-16）；reason 必填。"""
    # C-5.7：批量审批同样强制 agent.review 权限点（批量 ≠ 免审）。
    _enforce_review_permission(db, tenant_id, user)
    return _run_batch_gate(
        db=db,
        tenant_id=tenant_id,
        user=user,
        execution_ids=payload.execution_ids,
        action="reject",
        note=payload.reason,
    )


@router.post("/executions/{execution_id}/approve", response_model=Dict[str, Any])

def approve_agent_execution(

    execution_id: int,

    notes: Optional[str] = Query(None, description="Review notes"),

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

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

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    # C-5.7：单条审批强制 agent.review 权限点（AI 不得自行通过）。
    # 判定先于存在性查询 —— fail closed：无权限一律 403，不泄露「执行是否存在」
    # （与批处理端点语义一致：权限判定前置，存在性 404 仅在有权时可见）。
    _enforce_review_permission(db, tenant_id, user)

    # Verify task exists and belongs to tenant

    task = db.query(AgentTask).filter(

        AgentTask.id == execution_id,

        AgentTask.tenant_id == tenant_id,

    ).first()

    

    if not task:

        raise HTTPException(status_code=404, detail="Execution not found")

    

    try:

        gate = HumanGate(db)
        from audit_ops import audit_write, principal_of

        def write_audit() -> None:
            audit_write(db, tenant_id, entity_type="agent_task", action="approve",
                        principal=principal_of(db, tenant_id, user),
                        entity_id=execution_id, detail=f"by={user.username}",
                        commit=False)

        approved_task = gate.approve(
            task_id=execution_id,
            approved_by=user.username,
            notes=notes,
            audit=write_audit,
        )

        return {

            "success": True,

            "execution_id": approved_task.id,

            "status": approved_task.status,

            "message": f"Execution approved by {user.username}",

            "notes": notes,

        }

        

    except ValueError as e:

        raise HTTPException(status_code=400, detail=str(e))





@router.post("/executions/{execution_id}/reject", response_model=Dict[str, Any])

def reject_agent_execution(

    execution_id: int,

    reason: str = Query(..., description="Rejection reason"),

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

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

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

    # C-5.7：单条审批强制 agent.review 权限点（AI 不得自行通过）。
    # 判定先于存在性查询 —— fail closed：无权限一律 403，不泄露「执行是否存在」
    # （与批处理端点语义一致：权限判定前置，存在性 404 仅在有权时可见）。
    _enforce_review_permission(db, tenant_id, user)

    # Verify task exists and belongs to tenant

    task = db.query(AgentTask).filter(

        AgentTask.id == execution_id,

        AgentTask.tenant_id == tenant_id,

    ).first()

    

    if not task:

        raise HTTPException(status_code=404, detail="Execution not found")

    

    try:

        gate = HumanGate(db)
        from audit_ops import audit_write, principal_of

        def write_audit() -> None:
            audit_write(db, tenant_id, entity_type="agent_task", action="reject",
                        principal=principal_of(db, tenant_id, user),
                        entity_id=execution_id, detail=f"by={user.username}",
                        commit=False)

        rejected_task = gate.reject(
            task_id=execution_id,
            rejected_by=user.username,
            reason=reason,
            audit=write_audit,
        )

        return {

            "success": False,

            "execution_id": rejected_task.id,

            "status": rejected_task.status,

            "message": f"Execution rejected by {user.username}",

            "reason": reason,

        }

        

    except ValueError as e:

        raise HTTPException(status_code=400, detail=str(e))





@router.get("/context/{project_id}", response_model=Dict[str, Any])

def get_agent_context(

    project_id: int,

    user: User = Depends(require_password_current),

    tenant_id: int = Depends(require_legacy_tenant),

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

    # 租户上下文来自 require_legacy_tenant 依赖（CTL-2 / D-06）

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
