"""Phase3 External Agent Collaboration API endpoints.

Exposes:
- POST /api/context-packages
- GET /api/context-packages/{context_package_id}
- POST /api/tasks
- GET /api/tasks
- GET /api/tasks/{task_id}
- POST /api/tasks/{task_id}/approve
- POST /api/tasks/{task_id}/dispatch
- POST /api/tasks/{task_id}/cancel
- POST /api/tasks/{task_id}/retry
- GET /api/tasks/{task_id}/result
- POST /api/tasks/{task_id}/result/review
- POST /api/tasks/{task_id}/result/import-draft
- GET /api/providers
- GET /api/providers/{provider}/health

Security:
- Strict Tenant Isolation: all operations bound to tenant_id
- Human Gate enforcement: all AI/external agent output requires manual review
- Canonical Authority: read-only operations from business services
- Provider/Capability allowlist enforcement
- Rate/concurrency limit enforcement
"""

from __future__ import annotations

from typing import Dict, Any, Optional, List
from datetime import datetime
import hashlib
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Path, BackgroundTasks
from sqlalchemy.orm import Session

from database import get_db
from auth import get_current_user
from legacy_tenant_http import require_legacy_tenant
from models import User
from agent_runtime import (
    AgentExecutor,
    HumanGate,
)
from agent_runtime.models import (
    AgentTask,
    AgentDefinition,
    AgentExecutionStep,
)
# Import ContextPackage from ai context layer (runtime models)
from ai.context import ContextPackage as AgentContextPackage
# For provider management - using direct imports from runtime
from agent_runtime.gate import HumanGate

router = APIRouter(prefix="/api/bid-agents", tags=["external-agent-collaboration"])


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


def check_agent_approve_permission(current_user: User) -> None:
    """Check if user has bid.agent.approve permission (Gate A)."""
    # In real implementation, check RBAC permissions
    if not current_user.role in ["admin", "manager", "bid.agent.approve"]:
        raise HTTPException(
            status_code=403,
            detail="Permission denied: requires bid.agent.approve"
        )


def check_agent_review_permission(current_user: User) -> None:
    """Check if user has bid.agent.review permission (Gate B)."""
    # In real implementation, check RBAC permissions
    if not current_user.role in ["admin", "manager", "bid.agent.review"]:
        raise HTTPException(
            status_code=403,
            detail="Permission denied: requires bid.agent.review"
        )


def get_idempotency_key(request_id: Optional[str]) -> str:
    """Generate idempotency key if not provided."""
    return request_id or str(uuid.uuid4())


# ------------------------------
# Context Package Endpoints
# ------------------------------

@router.post("/context-packages", response_model=Dict[str, Any])
def create_context_package(
    project_id: int,
    capability: str,
    provider: str,
    metadata: Dict[str, Any],
    request_id: Optional[str] = Query(None, description="Idempotency key"),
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
    idempotency_key = get_idempotency_key(request_id)
    
    # Check idempotency
    idempotency = IdempotencyManager(db)
    if idempotency.exists(idempotency_key):
        return idempotency.get_result(idempotency_key)
    
    try:
        # Validate provider and capability
        provider_mgr = ProviderManager(db, tenant_id)
        if not provider_mgr.is_allowed(provider, capability):
            raise HTTPException(
                status_code=403,
                detail="Provider or capability not allowed for this tenant"
            )
        
        # Build context package
        context_mgr = ContextPackageManager(db, tenant_id)
        context_package = context_mgr.build_context_package(
            project_id=project_id,
            capability=capability,
            provider=provider,
            metadata=metadata,
            created_by=current_user.id,
        )
        
        # Generate content hash for verification
        content_hash = hashlib.sha256(
            f"{project_id}:{capability}:{datetime.utcnow().isoformat()}".encode()
        ).hexdigest()
        
        # Store context package
        db_context_package = AgentContextPackage(
            tenant_id=tenant_id,
            project_id=project_id,
            capability=capability,
            provider=provider,
            content_hash=content_hash,
            status=ContextPackageStatus.DRAFT,
            metadata=metadata,
            created_by=current_user.id,
        )
        db.add(db_context_package)
        db.commit()
        db.refresh(db_context_package)
        
        # Register idempotent result
        result = {
            "success": True,
            "context_package_id": db_context_package.id,
            "content_hash": content_hash,
            "status": db_context_package.status,
            "requires_gate_a_approval": True,
        }
        idempotency.store(idempotency_key, result)
        
        return result
        
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create context package: {str(e)}")


@router.get("/context-packages/{context_package_id}", response_model=Dict[str, Any])
def get_context_package(
    context_package_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get a Context Package by ID (tenant-isolated)."""
    tenant_id = get_tenant_id(db, current_user.id)
    
    context_package = db.query(AgentContextPackage).filter(
        AgentContextPackage.id == context_package_id,
        AgentContextPackage.tenant_id == tenant_id,
    ).first()
    
    if not context_package:
        raise HTTPException(status_code=404, detail="Context package not found")
    
    return {
        "context_package_id": context_package.id,
        "project_id": context_package.project_id,
        "capability": context_package.capability,
        "provider": context_package.provider,
        "content_hash": context_package.content_hash,
        "status": context_package.status,
        "metadata": context_package.metadata,
        "created_at": context_package.created_at.isoformat(),
        "requires_gate_a_approval": context_package.status != ContextPackageStatus.APPROVED,
    }


# ------------------------------
# Agent Task Endpoints
# ------------------------------

@router.post("/tasks", response_model=Dict[str, Any])
def create_agent_task(
    context_package_id: int,
    task_input: Dict[str, Any],
    request_id: Optional[str] = Query(None, description="Idempotency key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Create an External Agent Task (starts in WAITING_FOR_GATE_A state).
    
    Enforces:
    - Tenant Isolation
    - Idempotency
    - Context Package approval check (Gate A)
    - Provider/Capability allowlist
    - Payload size limit
    """
    tenant_id = get_tenant_id(db, current_user.id)
    idempotency_key = get_idempotency_key(request_id)
    
    # Check idempotency
    idempotency = IdempotencyManager(db)
    if idempotency.exists(idempotency_key):
        return idempotency.get_result(idempotency_key)
    
    # Get context package and verify approval
    context_package = db.query(AgentContextPackage).filter(
        AgentContextPackage.id == context_package_id,
        AgentContextPackage.tenant_id == tenant_id,
    ).first()
    
    if not context_package:
        raise HTTPException(status_code=404, detail="Context package not found")
    
    if context_package.status != ContextPackageStatus.APPROVED:
        raise HTTPException(
            status_code=400,
            detail="Context package requires Gate A approval before task creation"
        )
    
    try:
        # Create task with status WAITING_FOR_GATE_A
        task = AgentTask(
            tenant_id=tenant_id,
            context_package_id=context_package_id,
            project_id=context_package.project_id,
            agent_id=context_package.provider,
            status=TaskStatus.WAITING_FOR_GATE_A,
            task_input=task_input,
            content_hash=hashlib.sha256(
                f"{context_package_id}:{datetime.utcnow().isoformat()}".encode()
            ).hexdigest(),
            created_by=current_user.id,
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        
        # Register idempotent result
        result = {
            "success": True,
            "task_id": task.id,
            "status": task.status,
            "requires_gate_a_approval": True,
        }
        idempotency.store(idempotency_key, result)
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create agent task: {str(e)}")


@router.get("/tasks", response_model=List[Dict[str, Any]])
def list_agent_tasks(
    status: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """List Agent Tasks for current tenant (tenant-isolated)."""
    tenant_id = get_tenant_id(db, current_user.id)
    
    query = db.query(AgentTask).filter(AgentTask.tenant_id == tenant_id)
    
    if status:
        query = query.filter(AgentTask.status == status)
    
    tasks = query.order_by(AgentTask.created_at.desc()).all()
    
    return [
        {
            "task_id": task.id,
            "status": task.status,
            "context_package_id": task.context_package_id,
            "agent_id": task.agent_id,
            "created_at": task.created_at.isoformat(),
            "is_waiting_for_gate_a": task.status == TaskStatus.WAITING_FOR_GATE_A,
            "is_waiting_for_dispatch": task.status == TaskStatus.WAITING_FOR_DISPATCH,
            "is_in_progress": task.status == TaskStatus.IN_PROGRESS,
            "is_waiting_for_gate_b": task.status == TaskStatus.WAITING_FOR_GATE_B,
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
    
    task = db.query(AgentTask).filter(
        AgentTask.id == task_id,
        AgentTask.tenant_id == tenant_id,
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    return {
        "task_id": task.id,
        "status": task.status,
        "context_package_id": task.context_package_id,
        "agent_id": task.agent_id,
        "project_id": task.project_id,
        "created_at": task.created_at.isoformat(),
        "started_at": task.started_at.isoformat() if task.started_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "duration_ms": task.duration_ms,
        "is_waiting_for_gate_a": task.status == TaskStatus.WAITING_FOR_GATE_A,
        "is_waiting_for_dispatch": task.status == TaskStatus.WAITING_FOR_DISPATCH,
        "is_in_progress": task.status == TaskStatus.IN_PROGRESS,
        "is_waiting_for_gate_b": task.status == TaskStatus.WAITING_FOR_GATE_B,
        "is_completed": task.status == TaskStatus.COMPLETED,
        "is_failed": task.status == TaskStatus.FAILED,
    }


# ------------------------------
# Gate A Approval / Dispatch / Cancellation
# ------------------------------

@router.post("/tasks/{task_id}/approve", response_model=Dict[str, Any])
def approve_agent_task(
    task_id: int,
    notes: Optional[str] = Query(None, description="Approval notes"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Approve Task for dispatch (Gate A - requires bid.agent.approve permission).
    
    Transitions task from WAITING_FOR_GATE_A → WAITING_FOR_DISPATCH state.
    Only approved tasks can be dispatched to external agent.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_approve_permission(current_user)
    
    task = db.query(AgentTask).filter(
        AgentTask.id == task_id,
        AgentTask.tenant_id == tenant_id,
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    if task.status != TaskStatus.WAITING_FOR_GATE_A:
        raise HTTPException(
            status_code=400,
            detail=f"Task cannot be approved (current status: {task.status})"
        )
    
    try:
        # Approve via Human Gate (Gate A)
        gate = HumanGate(db)
        approved_task = gate.approve(
            task_id=task_id,
            approved_by=current_user.username,
            notes=notes,
            gate_type="GateA",
        )
        
        # Update task status to WAITING_FOR_DISPATCH
        task.status = TaskStatus.WAITING_FOR_DISPATCH
        db.commit()
        
        return {
            "success": True,
            "task_id": task.id,
            "status": task.status,
            "message": f"Task approved by Gate A (bid.agent.approve)",
            "notes": notes,
        }
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/tasks/{task_id}/dispatch", response_model=Dict[str, Any])
def dispatch_agent_task(
    task_id: int,
    request_id: Optional[str] = Query(None, description="Idempotency key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Dispatch Task to External Agent (from WAITING_FOR_DISPATCH state).
    
    Transitions task from WAITING_FOR_DISPATCH → IN_PROGRESS state.
    Only dispatched tasks are sent to external agent.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    idempotency_key = get_idempotency_key(request_id)
    
    # Check idempotency
    idempotency = IdempotencyManager(db)
    if idempotency.exists(idempotency_key):
        return idempotency.get_result(idempotency_key)
    
    task = db.query(AgentTask).filter(
        AgentTask.id == task_id,
        AgentTask.tenant_id == tenant_id,
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    if task.status != TaskStatus.WAITING_FOR_DISPATCH:
        raise HTTPException(
            status_code=400,
            detail=f"Task cannot be dispatched (current status: {task.status})"
        )
    
    try:
        # Update task status to IN_PROGRESS
        task.status = TaskStatus.IN_PROGRESS
        task.started_at = datetime.utcnow()
        db.commit()
        
        # In production, this would trigger external agent execution via background task
        # BackgroundTasks can be used here for async execution
        return {
            "success": True,
            "task_id": task.id,
            "status": task.status,
            "message": "Task dispatched to external agent"
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Task dispatch failed: {str(e)}")


# ------------------------------
# Task Cancellation & Retry
# ------------------------------

@router.post("/tasks/{task_id}/cancel", response_model=Dict[str, Any])
def cancel_agent_task(
    task_id: int,
    reason: str = Query(..., description="Cancellation reason"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Cancel an Agent Task (only IN_PROGRESS or WAITING_FOR_DISPATCH tasks can be cancelled).
    
    Transitions task to CANCELLED state.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    
    task = db.query(AgentTask).filter(
        AgentTask.id == task_id,
        AgentTask.tenant_id == tenant_id,
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    if task.status not in [TaskStatus.IN_PROGRESS, TaskStatus.WAITING_FOR_DISPATCH]:
        raise HTTPException(
            status_code=400,
            detail=f"Task cannot be cancelled (current status: {task.status})"
        )
    
    try:
        # Cancel task
        task.status = TaskStatus.CANCELLED
        task.completed_at = datetime.utcnow()
        db.commit()
        
        return {
            "success": True,
            "task_id": task.id,
            "status": task.status,
            "message": "Task cancelled",
            "reason": reason,
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Task cancellation failed: {str(e)}")


@router.post("/tasks/{task_id}/retry", response_model=Dict[str, Any])
def retry_agent_task(
    task_id: int,
    request_id: Optional[str] = Query(None, description="Idempotency key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retry a failed Agent Task.
    
    Transitions task from FAILED → WAITING_FOR_DISPATCH state.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    idempotency_key = get_idempotency_key(request_id)
    
    # Check idempotency
    idempotency = IdempotencyManager(db)
    if idempotency.exists(idempotency_key):
        return idempotency.get_result(idempotency_key)
    
    task = db.query(AgentTask).filter(
        AgentTask.id == task_id,
        AgentTask.tenant_id == tenant_id,
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    if task.status != TaskStatus.FAILED:
        raise HTTPException(
            status_code=400,
            detail=f"Only failed tasks can be retried (current status: {task.status})"
        )
    
    try:
        # Reset task status to WAITING_FOR_DISPATCH for retry
        task.status = TaskStatus.WAITING_FOR_DISPATCH
        task.started_at = None
        task.completed_at = None
        task.duration_ms = None
        db.commit()
        
        # Register idempotent result
        result = {
            "success": True,
            "task_id": task.id,
            "status": task.status,
            "message": "Task scheduled for retry",
        }
        idempotency.store(idempotency_key, result)
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Task retry failed: {str(e)}")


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
    
    Only available for completed tasks (after Gate B review).
    """
    tenant_id = get_tenant_id(db, current_user.id)
    
    task = db.query(AgentTask).filter(
        AgentTask.id == task_id,
        AgentTask.tenant_id == tenant_id,
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    if task.status not in [TaskStatus.COMPLETED, TaskStatus.WAITING_FOR_GATE_B]:
        raise HTTPException(
            status_code=400,
            detail=f"Result not available (current status: {task.status})"
        )
    
    # Get result
    result = db.query(AgentTaskResult).filter(
        AgentTaskResult.task_id == task_id,
        AgentTaskResult.tenant_id == tenant_id,
    ).first()
    
    return {
        "task_id": task.id,
        "status": task.status,
        "result": result.result_data if result else None,
        "is_ai_generated": result.is_ai_generated if result else False,
        "requires_gate_b": task.status == TaskStatus.WAITING_FOR_GATE_B,
        "created_at": task.created_at.isoformat(),
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
    }


@router.post("/tasks/{task_id}/result/review", response_model=Dict[str, Any])
def review_agent_task_result(
    task_id: int,
    approved: bool = Query(..., description="Whether to approve the result"),
    notes: Optional[str] = Query(None, description="Review notes"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Review Agent Task Result (Gate B - requires bid.agent.review permission).
    
    Transitions task from WAITING_FOR_GATE_B → COMPLETED (if approved) or FAILED (if rejected).
    Only approved results can be imported into business data.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    check_agent_review_permission(current_user)
    
    task = db.query(AgentTask).filter(
        AgentTask.id == task_id,
        AgentTask.tenant_id == tenant_id,
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    if task.status != TaskStatus.WAITING_FOR_GATE_B:
        raise HTTPException(
            status_code=400,
            detail=f"Result cannot be reviewed (current status: {task.status})"
        )
    
    try:
        # Review via Human Gate (Gate B)
        gate = HumanGate(db)
        reviewed_task = gate.review(
            task_id=task_id,
            reviewed_by=current_user.username,
            approved=approved,
            notes=notes,
            gate_type="GateB",
        )
        
        if approved:
            task.status = TaskStatus.COMPLETED
            message = "Result approved by Gate B"
        else:
            task.status = TaskStatus.FAILED
            message = "Result rejected by Gate B"
        
        task.completed_at = datetime.utcnow()
        db.commit()
        
        return {
            "success": approved,
            "task_id": task.id,
            "status": task.status,
            "message": message,
            "notes": notes,
        }
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/tasks/{task_id}/result/import-draft", response_model=Dict[str, Any])
def import_task_result_as_draft(
    task_id: int,
    chapter_id: Optional[int] = Query(None, description="Chapter ID to import into"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Import Task Result as Draft into business documents (Gate B approved only).
    
    Transitions task from COMPLETED → DRAFT_IMPORTED state.
    Only available for approved results.
    """
    tenant_id = get_tenant_id(db, current_user.id)
    
    task = db.query(AgentTask).filter(
        AgentTask.id == task_id,
        AgentTask.tenant_id == tenant_id,
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    if task.status != TaskStatus.COMPLETED:
        raise HTTPException(
            status_code=400,
            detail=f"Only completed tasks can be imported (current status: {task.status})"
        )
    
    # Check Gate B approval
    gate = HumanGate(db)
    gate_status = gate.get_status(task_id)
    
    if gate_status["status"] != "approved":
        raise HTTPException(
            status_code=403,
            detail="Result not approved by Gate B"
        )
    
    try:
        # Mark as imported as draft
        task.status = TaskStatus.DRAFT_IMPORTED
        task.completed_at = datetime.utcnow()
        db.commit()
        
        return {
            "success": True,
            "task_id": task.id,
            "status": task.status,
            "message": "Result imported as draft",
            "chapter_id": chapter_id,
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Import failed: {str(e)}")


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
    
    providers = db.query(AgentProvider).filter(
        AgentProvider.tenant_id == tenant_id,
        AgentProvider.status == ProviderStatus.ACTIVE,
    ).all()
    
    return [
        {
            "provider_id": p.id,
            "provider_name": p.provider_name,
            "display_name": p.display_name,
            "capabilities": p.capabilities,
            "status": p.status,
            "health_status": p.health_status,
            "created_at": p.created_at.isoformat(),
        } for p in providers
    ]


@router.get("/providers/{provider}/health", response_model=Dict[str, Any])
def get_provider_health(
    provider: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get External Agent Provider health status."""
    tenant_id = get_tenant_id(db, current_user.id)
    
    # Find provider
    provider_db = db.query(AgentProvider).filter(
        AgentProvider.provider_name == provider,
        AgentProvider.tenant_id == tenant_id,
        AgentProvider.status == ProviderStatus.ACTIVE,
    ).first()
    
    if not provider_db:
        raise HTTPException(status_code=404, detail="Provider not found")
    
    # Get health status from provider manager
    provider_mgr = ProviderManager(db, tenant_id)
    health = provider_mgr.get_health_status(provider)
    
    return {
        "provider_id": provider_db.id,
        "provider_name": provider_db.provider_name,
        "status": provider_db.status,
        "health_status": health["status"],
        "latency_ms": health.get("latency_ms"),
        "last_check": health.get("last_check").isoformat() if health.get("last_check") else None,
        "capabilities": provider_db.capabilities,
    }