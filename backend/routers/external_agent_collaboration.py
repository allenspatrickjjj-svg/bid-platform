"""Phase3 External Agent Collaboration API endpoints.

Exposes:
- POST /api/bid-agents/context-packages
- GET /api/bid-agents/context-packages/{context_package_id}
- POST /api/bid-agents/tasks
- GET /api/bid-agents/tasks
- GET /api/bid-agents/tasks/{task_id}
- POST /api/bid-agents/tasks/{task_id}/approve
- POST /api/bid-agents/tasks/{task_id}/dispatch
- POST /api/bid-agents/tasks/{task_id}/cancel
- POST /api/bid-agents/tasks/{task_id}/retry
- GET /api/bid-agents/tasks/{task_id}/result
- POST /api/bid-agents/tasks/{task_id}/result/review
- POST /api/bid-agents/tasks/{task_id}/result/import-draft
- GET /api/bid-agents/providers
- GET /api/bid-agents/providers/{provider}/health

Security:
- Strict Tenant Isolation: all operations bound to tenant_id
- Human Gate enforcement: all AI/external agent output requires manual review
- Canonical Authority: read-only operations from business services
- Provider/Capability allowlist enforcement
- Rate/concurrency limit enforcement
"""

from __future__ import annotations

from typing import Dict, Any, Optional, List
from time_utils import utcnow
import hashlib
import uuid
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Path, BackgroundTasks
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from auth import get_current_user
from legacy_tenant_http import require_legacy_tenant
from safe_errors import internal_error
from models import User
from models_agent_collaboration import (
    BidContextPackage,
    ExternalAgentTask,
    ExternalAgentResult,
)
from external_agent_gateway import ExternalAgentGateway, build_authorization_context
import rbac

router = APIRouter(prefix="/api/bid-agents", tags=["external-agent-collaboration"])
logger = logging.getLogger("external-agent-router")


def _gateway(db: Session, tenant_id: int, current_user: User) -> ExternalAgentGateway:
    """构造注入显式 AuthorizationContext 的 Gateway（身份解析只在路由层）。"""
    return ExternalAgentGateway(db, build_authorization_context(db, current_user, tenant_id))


# ------------------------------
# Security Helpers
# ------------------------------

def get_tenant_id(db: Session, user_id: int) -> int:
    """Get tenant ID from current user membership (security boundary)."""
    from models import LegacyUserMembership
    membership = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == user_id
    ).first()

    if not membership or not membership.tenant_id:
        raise HTTPException(
            status_code=403,
            detail="User not associated with any tenant"
        )

    return membership.tenant_id


def _enforce_permission(db: Session, tenant_id: int, current_user: User,
                        permission_code: str, fallback_roles: List[str]) -> None:
    """Enforce RBAC permission for bid.agent.* with legacy-role fallback.

    优先走真实 RBAC 判定（rbac.has_permission）；若用户通过身份桥绑定了
    TenantUser，则以 TenantUser 主体判定。若 RBAC 体系下该用户无任何角色
    绑定（permissions 为空），则回退到 legacy ``User.role`` 白名单判定，
    以保证未接入 RBAC 的存量租户仍可用，但绝不放宽到「无权限也放行」。
    """
    from identity_bridge import principal_id
    tenant_user_id = principal_id(db, current_user.id, tenant_id)
    if tenant_user_id is not None:
        if rbac.has_permission(db, tenant_id, tenant_user_id, permission_code):
            return
        # 已绑定 TenantUser 但无对应权限 → fail closed（不回退 legacy role）
        raise HTTPException(
            status_code=403,
            detail=f"Permission denied: requires {permission_code}"
        )
    # 未绑定 TenantUser（纯 legacy 会话）：回退到角色白名单
    if current_user.role not in fallback_roles:
        raise HTTPException(
            status_code=403,
            detail=f"Permission denied: requires {permission_code}"
        )


def check_agent_approve_permission(db: Session, tenant_id: int, current_user: User) -> None:
    """Check if user has bid.agent.approve permission (Gate A)."""
    _enforce_permission(db, tenant_id, current_user, "bid.agent.approve",
                        ["admin", "manager"])


def check_agent_review_permission(db: Session, tenant_id: int, current_user: User) -> None:
    """Check if user has bid.agent.review permission (Gate B)."""
    _enforce_permission(db, tenant_id, current_user, "bid.agent.review",
                        ["admin", "manager"])


def check_agent_create_permission(db: Session, tenant_id: int, current_user: User) -> None:
    """Check if user has bid.agent.create permission."""
    _enforce_permission(db, tenant_id, current_user, "bid.agent.create",
                        ["admin", "manager"])


def check_agent_dispatch_permission(db: Session, tenant_id: int, current_user: User) -> None:
    """Check if user has bid.agent.dispatch permission."""
    _enforce_permission(db, tenant_id, current_user, "bid.agent.dispatch",
                        ["admin", "manager"])


def check_agent_read_permission(db: Session, tenant_id: int, current_user: User) -> None:
    """Check if user has bid.agent.read permission."""
    _enforce_permission(db, tenant_id, current_user, "bid.agent.read",
                        ["admin", "manager", "member"])


def check_agent_import_permission(db: Session, tenant_id: int, current_user: User) -> None:
    """Check if user has bid.agent.import_draft permission."""
    _enforce_permission(db, tenant_id, current_user, "bid.agent.import_draft",
                        ["admin", "manager"])


def get_idempotency_key(request_id: Optional[str]) -> str:
    """Generate idempotency key if not provided."""
    return request_id or str(uuid.uuid4())


# ------------------------------
# Request Schemas (body-bound)
# ------------------------------

class CreateContextPackageRequest(BaseModel):
    bid_id: int
    capability: str
    provider: str
    task_instruction: str
    requested_sections: List[str]
    metadata: Dict[str, Any] = Field(default_factory=dict)
    request_id: Optional[str] = None


class CreateAgentTaskRequest(BaseModel):
    context_package_id: int
    task_input: Dict[str, Any] = Field(default_factory=dict)
    request_id: Optional[str] = None


class ApproveTaskRequest(BaseModel):
    notes: Optional[str] = None


class DispatchTaskRequest(BaseModel):
    request_id: Optional[str] = None


class CancelTaskRequest(BaseModel):
    reason: str


class RetryTaskRequest(BaseModel):
    request_id: Optional[str] = None


class ReviewResultRequest(BaseModel):
    approved: bool
    notes: Optional[str] = None


class ImportDraftRequest(BaseModel):
    chapter_id: Optional[int] = None


# ------------------------------
# Context Package Endpoints
# ------------------------------

@router.post("/context-packages", response_model=Dict[str, Any])
def create_context_package(
    payload: CreateContextPackageRequest,
    request_id: Optional[str] = None,  # Fallback for query param (backward compat)
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Create a new Context Package for external agent collaboration (Gate A - requires approval).

    Enforces:
    - Tenant Isolation
    - Idempotency (request_id-based)
    - Provider/Capability allowlist
    - Content hash generation for audit trail
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_create_permission(db, tenant_id, current_user)
    # Backward compat: prefer body request_id, fallback to query param
    effective_request_id = payload.request_id or request_id
    idempotency_key = get_idempotency_key(effective_request_id)

    try:
        # Use ExternalAgentGateway for the full flow
        gateway = _gateway(db, tenant_id, current_user)

        # Build analysis result for context package
        analysis_result = payload.metadata or {}
        analysis_result.update({
            "capability": payload.capability,
            "provider": payload.provider,
            "task_instruction": payload.task_instruction,
            "requested_sections": payload.requested_sections,
        })

        result = gateway.submit_agent_task(
            bid_id=payload.bid_id,
            analysis_result=analysis_result,
            capability=payload.capability,
            task_instruction=payload.task_instruction,
            requested_sections=payload.requested_sections,
            idempotency_key=idempotency_key,
        )

        return result

    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        logger.error("CREATE_CONTEXT_PACKAGE_FAILED", extra={
            "bid_id": payload.bid_id,
            "tenant_id": tenant_id,
            "error": str(e),
        })
        # REPAIR-47A-17：脱敏（原为 f"Failed to create context package: {str(e)}"）
        raise internal_error(e, event="external_agent.create_context_package")


@router.get("/context-packages/{context_package_id}", response_model=Dict[str, Any])
def get_context_package(
    context_package_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get a Context Package by ID (tenant-isolated)."""
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_read_permission(db, tenant_id, current_user)

    context_package = db.query(BidContextPackage).filter(
        BidContextPackage.context_package_id == context_package_id,
        BidContextPackage.tenant_id == tenant_id,
    ).first()

    if not context_package:
        raise HTTPException(status_code=404, detail="Context package not found")

    return {
        "context_package_id": context_package.context_package_id,
        "bid_id": context_package.bid_id,
        "capability": context_package.capability if hasattr(context_package, 'capability') else None,
        "provider": context_package.provider if hasattr(context_package, 'provider') else None,
        "content_hash": context_package.content_hash,
        "status": context_package.status if hasattr(context_package, 'status') else "draft",
        "metadata": context_package.metadata if hasattr(context_package, 'metadata') else {},
        "created_at": context_package.created_at.isoformat() if context_package.created_at else None,
        "requires_gate_a_approval": True,
    }


# ------------------------------
# Agent Task Endpoints
# ------------------------------

@router.post("/tasks", response_model=Dict[str, Any])
def create_agent_task(
    payload: CreateAgentTaskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Create an External Agent Task (starts in WAITING_HUMAN_APPROVAL state).

    Enforces:
    - Tenant Isolation
    - Idempotency
    - Context Package approval check (Gate A)
    - Provider/Capability allowlist
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_create_permission(db, tenant_id, current_user)
    idempotency_key = get_idempotency_key(payload.request_id)

    # Check if task already exists (idempotency)
    existing = db.query(ExternalAgentTask).filter(
        ExternalAgentTask.tenant_id == tenant_id,
        ExternalAgentTask.idempotency_key == idempotency_key,
    ).first()

    if existing:
        return {
            "success": True,
            "task_id": existing.task_id,
            "status": existing.status,
            "idempotent": True,
        }

    # Get context package
    context_package = db.query(BidContextPackage).filter(
        BidContextPackage.context_package_id == payload.context_package_id,
        BidContextPackage.tenant_id == tenant_id,
    ).first()

    if not context_package:
        raise HTTPException(status_code=404, detail="Context package not found")

    try:
        # Create task via ExternalAgentGateway
        gateway = _gateway(db, tenant_id, current_user)
        result = gateway.submit_agent_task(
            bid_id=context_package.bid_id,
            analysis_result=payload.task_input,
            capability=payload.task_input.get("capability", "default"),
            task_instruction=payload.task_input.get("instruction", ""),
            requested_sections=payload.task_input.get("sections", []),
            idempotency_key=idempotency_key,
        )

        return result

    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        logger.error("CREATE_TASK_FAILED", extra={
            "context_package_id": payload.context_package_id,
            "tenant_id": tenant_id,
            "error": str(e),
        })
        # REPAIR-47A-17：脱敏（原为 f"Failed to create agent task: {str(e)}"）
        raise internal_error(e, event="external_agent.create_task")


@router.get("/tasks", response_model=List[Dict[str, Any]])
def list_agent_tasks(
    status: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """List Agent Tasks for current tenant (tenant-isolated)."""
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_read_permission(db, tenant_id, current_user)

    query = db.query(ExternalAgentTask).filter(ExternalAgentTask.tenant_id == tenant_id)

    if status:
        query = query.filter(ExternalAgentTask.status == status)

    tasks = query.order_by(ExternalAgentTask.created_at.desc()).all()

    return [
        {
            "task_id": task.task_id,
            "status": task.status,
            "context_package_id": task.context_package_id,
            "provider": task.provider,
            "capability": task.capability,
            "created_at": task.created_at.isoformat() if task.created_at else None,
            "is_waiting_for_gate_a": task.status == "WAITING_HUMAN_APPROVAL",
            "is_waiting_for_dispatch": task.status == "APPROVED_FOR_DISPATCH",
            "is_in_progress": task.status == "RUNNING",
            "is_waiting_for_gate_b": task.status == "WAITING_RESULT_REVIEW",
            "is_completed": task.status == "SUCCEEDED",
            "is_failed": task.status == "FAILED",
        } for task in tasks
    ]


@router.get("/tasks/{task_id}", response_model=Dict[str, Any])
def get_agent_task(
    task_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get Agent Task by ID (tenant-isolated)."""
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_read_permission(db, tenant_id, current_user)

    task = db.query(ExternalAgentTask).filter(
        ExternalAgentTask.task_id == task_id,
        ExternalAgentTask.tenant_id == tenant_id,
    ).first()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    return {
        "task_id": task.task_id,
        "status": task.status,
        "context_package_id": task.context_package_id,
        "provider": task.provider,
        "capability": task.capability,
        "bid_id": task.bid_id,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "started_at": task.started_at.isoformat() if task.started_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "duration_ms": task.duration_ms if hasattr(task, 'duration_ms') else None,
        "is_waiting_for_gate_a": task.status == "WAITING_HUMAN_APPROVAL",
        "is_waiting_for_dispatch": task.status == "APPROVED_FOR_DISPATCH",
        "is_in_progress": task.status == "RUNNING",
        "is_waiting_for_gate_b": task.status == "WAITING_RESULT_REVIEW",
        "is_completed": task.status == "SUCCEEDED",
        "is_failed": task.status == "FAILED",
    }


# ------------------------------
# Gate A Approval / Dispatch / Cancellation
# ------------------------------

@router.post("/tasks/{task_id}/approve", response_model=Dict[str, Any])
def approve_agent_task(
    task_id: int,
    payload: ApproveTaskRequest = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Approve Task for dispatch (Gate A - requires bid.agent.approve permission).

    Transitions task from WAITING_HUMAN_APPROVAL → APPROVED_FOR_DISPATCH state.
    Only approved tasks can be dispatched to external agent.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_approve_permission(db, tenant_id, current_user)
    # 服务层授权边界：Gateway 基于显式 AuthorizationContext 再次执行 RBAC、
    # 职责分离、Context hash 失效检测与审计（HTTP/非 HTTP 调用同样受控）。
    gateway = _gateway(db, tenant_id, current_user)
    return gateway.approve_task_gate_a(
        task_id, notes=(payload.notes if payload else None),
    )


@router.post("/tasks/{task_id}/dispatch", response_model=Dict[str, Any])
def dispatch_agent_task(
    task_id: int,
    payload: DispatchTaskRequest = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Dispatch Task to External Agent (from APPROVED_FOR_DISPATCH state).

    Transitions task from APPROVED_FOR_DISPATCH → QUEUED state.
    Only dispatched tasks are sent to external agent.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_dispatch_permission(db, tenant_id, current_user)
    # 服务层授权边界：Gateway 复核 dispatch 权限、Gate A 真实存在与
    # Context hash 失效检测（审批失效则状态回退并 409）。
    gateway = _gateway(db, tenant_id, current_user)
    return gateway.dispatch_task(task_id)


@router.post("/tasks/{task_id}/cancel", response_model=Dict[str, Any])
def cancel_agent_task(
    task_id: int,
    payload: CancelTaskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Cancel an Agent Task (only QUEUED or RUNNING tasks can be cancelled).

    Transitions task to CANCELLED state.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_dispatch_permission(db, tenant_id, current_user)
    gateway = _gateway(db, tenant_id, current_user)
    return gateway.cancel_task(task_id, payload.reason)


@router.post("/tasks/{task_id}/retry", response_model=Dict[str, Any])
def retry_agent_task(
    task_id: int,
    payload: RetryTaskRequest = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retry a failed Agent Task.

    Transitions task from FAILED → APPROVED_FOR_DISPATCH state.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_dispatch_permission(db, tenant_id, current_user)
    gateway = _gateway(db, tenant_id, current_user)
    return gateway.retry_task(task_id)


# ------------------------------
# Task Result Endpoints (Gate B)
# ------------------------------

@router.get("/tasks/{task_id}/result", response_model=Dict[str, Any])
def get_agent_task_result(
    task_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get Agent Task Result (tenant-isolated).

    Only available for tasks in WAITING_RESULT_REVIEW or later states.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_read_permission(db, tenant_id, current_user)

    task = db.query(ExternalAgentTask).filter(
        ExternalAgentTask.task_id == task_id,
        ExternalAgentTask.tenant_id == tenant_id,
    ).first()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    if task.status not in ["WAITING_RESULT_REVIEW", "SUCCEEDED", "ACCEPTED", "REJECTED"]:
        raise HTTPException(
            status_code=400,
            detail=f"Result not available (current status: {task.status})"
        )

    # Get result
    result = db.query(ExternalAgentResult).filter(
        ExternalAgentResult.task_id == task_id,
        ExternalAgentResult.tenant_id == tenant_id,
    ).first()

    return {
        "task_id": task.task_id,
        "status": task.status,
        "result_id": result.result_id if result else None,
        "validation_status": result.validation_status if result else None,
        "validation_findings": result.validation_findings if result else None,
        "reviewed_by": result.reviewed_by if result else None,
        "reviewed_at": result.reviewed_at.isoformat() if result and result.reviewed_at else None,
        "accepted": result.accepted if result else None,
        "requires_gate_b": task.status == "WAITING_RESULT_REVIEW",
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
    }


@router.post("/tasks/{task_id}/result/review", response_model=Dict[str, Any])
def review_agent_task_result(
    task_id: int,
    payload: ReviewResultRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Review Agent Task Result (Gate B - requires bid.agent.review permission).

    Transitions task from WAITING_RESULT_REVIEW → ACCEPTED (if approved) or REJECTED (if rejected).
    Only approved results can be imported into business data.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_review_permission(db, tenant_id, current_user)
    # 服务层授权边界：Gateway 复核 review 权限、职责分离与结果 hash 失效检测。
    gateway = _gateway(db, tenant_id, current_user)
    return gateway.review_task_result(
        task_id, approved=payload.approved, notes=payload.notes,
    )


@router.post("/tasks/{task_id}/result/import-draft", response_model=Dict[str, Any])
def import_task_result_as_draft(
    task_id: int,
    payload: ImportDraftRequest = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Import Task Result as Draft into business documents (Gate B approved only).

    Only available for tasks with ACCEPTED status (Gate B approved).
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_import_permission(db, tenant_id, current_user)
    # 服务层授权边界 + 真实持久化语义：Gateway 复核 import_draft 权限、
    # Gate B 真实通过、hash 失效检测，并创建持久化 ExternalAgentDraft
    # （AI_GENERATED/EXTERNAL_AGENT_GENERATED/HUMAN_REVIEW_REQUIRED + citation_trace）。
    gateway = _gateway(db, tenant_id, current_user)
    return gateway.import_result_as_draft(
        task_id, chapter_id=(payload.chapter_id if payload else None),
    )


# ------------------------------
# Provider Endpoints
# ------------------------------

@router.get("/providers", response_model=List[Dict[str, Any]])
def list_agent_providers(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """List available External Agent Providers for current tenant."""
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_read_permission(db, tenant_id, current_user)

    # Get distinct providers from tasks
    providers = db.query(
        ExternalAgentTask.provider,
        ExternalAgentTask.capability,
    ).filter(
        ExternalAgentTask.tenant_id == tenant_id,
    ).distinct().all()

    result = {}
    for provider, capability in providers:
        if provider not in result:
            result[provider] = {
                "provider_name": provider,
                "capabilities": [],
                "task_count": 0,
            }
        result[provider]["capabilities"].append(capability)
        result[provider]["task_count"] += 1

    return list(result.values())


@router.get("/providers/{provider}/health", response_model=Dict[str, Any])
def get_provider_health(
    provider: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get External Agent Provider health status."""
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_read_permission(db, tenant_id, current_user)

    # Check if provider exists
    provider_task = db.query(ExternalAgentTask).filter(
        ExternalAgentTask.provider == provider,
        ExternalAgentTask.tenant_id == tenant_id,
    ).first()

    if not provider_task:
        raise HTTPException(status_code=404, detail="Provider not found")

    # Get health status via MCPAgentConnector
    gateway = _gateway(db, tenant_id, current_user)
    health = gateway.mcp_connector.health_check()

    return {
        "provider_name": provider,
        "status": health.get("status", "unknown"),
        "health_status": health.get("status", "unknown"),
        "latency_ms": health.get("latency_ms"),
        "last_check": utcnow().isoformat(),
        "capabilities": [t.capability for t in db.query(ExternalAgentTask).filter(
            ExternalAgentTask.provider == provider,
            ExternalAgentTask.tenant_id == tenant_id,
        ).distinct(ExternalAgentTask.capability).all()],
    }
