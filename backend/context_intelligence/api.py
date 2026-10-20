"""Context Intelligence API (Phase C-3) — REST endpoints for context management.

Exposes:
- GET /api/context/projects/{project_id}: Project context with permission filtering
- GET /api/context/snapshots/{snapshot_id}: Context snapshot details
- GET /api/context/snapshots/execution/{execution_id}: Snapshots for execution

Security:
- All endpoints enforce Tenant Isolation via authentication
- Permission filtering via ContextPermissionFilter
- No sensitive data exposure
- Enforce Human Gate rules (AI_GENERATED, WAITING_HUMAN)
"""
from __future__ import annotations

from typing import Dict, List, Optional, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db
from auth import get_current_user
from models import User

from .resolver import ContextResolver
from .snapshot import ContextSnapshotManager
from .permission import ContextPermissionFilter
from .explain import ContextExplainer


router = APIRouter(prefix="/api/context", tags=["context-intelligence"])


@router.get("/projects/{project_id}")
def get_project_context(
    project_id: int,
    capabilities: Optional[List[str]] = Query(None, description="Agent capabilities to filter context"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get project context for Agent execution (with permission filtering).
    
    Enforces:
    - Tenant Isolation (current user's tenant)
    - Project access permission
    - Capability-based context filtering
    
    Returns:
        Project context package (safe, filtered)
    """
    # Get tenant ID from current user's membership
    from models import LegacyUserMembership
    membership = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == current_user.id
    ).first()
    
    if not membership or not membership.tenant_id:
        raise HTTPException(status_code=403, detail="User not associated with any tenant")
    
    tenant_id = membership.tenant_id
    
    # Create permission filter and validate
    permission_filter = ContextPermissionFilter(db, tenant_id, current_user.id)
    
    try:
        # Validate tenant isolation
        permission_filter.validate_tenant_isolation(tenant_id)
        # Validate project access
        permission_filter.validate_project_access(project_id)
        # Validate context permissions (if capabilities specified)
        if capabilities:
            for cap in capabilities:
                permission_filter.validate_context_permission(cap)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    
    # Resolve context
    resolver = ContextResolver(db, tenant_id)
    try:
        context = resolver.resolve_project_context(project_id, capabilities=capabilities)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to resolve context: {str(e)}")
    
    # Filter sensitive fields
    context = permission_filter.filter_sensitive_fields(context, "project")
    
    # Mark as AI_GENERATED (Human Gate)
    context["is_ai_generated"] = True
    context["requires_human_review"] = True
    
    return {
        "project_id": project_id,
        "tenant_id": tenant_id,
        "context": context,
        "is_ai_generated": True,
        "requires_human_review": True,
    }


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(
    snapshot_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get context snapshot by ID (for current tenant).
    
    Enforces:
    - Tenant Isolation
    - Snapshot exists and accessible
    - No sensitive data exposure
    """
    from models import LegacyUserMembership
    membership = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == current_user.id
    ).first()
    
    if not membership or not membership.tenant_id:
        raise HTTPException(status_code=403, detail="User not associated with any tenant")
    
    tenant_id = membership.tenant_id
    
    snapshot_manager = ContextSnapshotManager(db, tenant_id)
    snapshot = snapshot_manager.get_snapshot(snapshot_id)
    
    if not snapshot:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    
    # Verify integrity (hash check)
    try:
        integrity = snapshot_manager.verify_snapshot_integrity(snapshot_id)
        snapshot["integrity_verified"] = integrity.get("is_valid", False)
    except Exception:
        snapshot["integrity_verified"] = False
    
    return snapshot


@router.get("/snapshots/execution/{execution_id}")
def get_snapshots_by_execution(
    execution_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get all snapshots for an Agent execution (current tenant).
    
    Enforces:
    - Tenant Isolation
    - Execution exists and accessible
    """
    from models import LegacyUserMembership
    membership = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == current_user.id
    ).first()
    
    if not membership or not membership.tenant_id:
        raise HTTPException(status_code=403, detail="User not associated with any tenant")
    
    tenant_id = membership.tenant_id
    
    snapshot_manager = ContextSnapshotManager(db, tenant_id)
    snapshots = snapshot_manager.get_snapshots_by_execution(execution_id)
    
    return {
        "execution_id": execution_id,
        "tenant_id": tenant_id,
        "snapshots": snapshots,
        "count": len(snapshots),
        "limit": limit,
        "offset": offset,
    }


@router.get("/explain/{execution_id}")
def get_execution_explanation(
    execution_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get context explainability for an Agent execution.
    
    Enforces:
    - Tenant Isolation
    - Provides data source attribution (no blackbox)
    """
    from models import LegacyUserMembership
    membership = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == current_user.id
    ).first()
    
    if not membership or not membership.tenant_id:
        raise HTTPException(status_code=403, detail="User not associated with any tenant")
    
    tenant_id = membership.tenant_id
    
    explainers = ContextExplainer(db)
    try:
        sources = explainers.get_execution_sources(execution_id, tenant_id)
        # Validate no blackbox execution
        explainers.validate_sources_complete(sources)
        human_summary = explainers.format_for_human(sources)
        
        return {
            "execution_id": execution_id,
            "tenant_id": tenant_id,
            "sources": sources["sources"],
            "confidence": sources["confidence"],
            "human_summary": human_summary,
            "is_complete": sources["is_complete"],
            "source_count": len(sources["sources"]),
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to get explanation: {str(e)}")
