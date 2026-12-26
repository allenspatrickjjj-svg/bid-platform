"""Context Intelligence API (Phase C-3 / Wave2 C-5.6) — REST endpoints for context management.

D-14 repair-and-mount（镜像 D-09/C-5.1 先例）：本 router 原为孤儿模块
（四端点自 Phase C-3 实现起从未挂载 main.py，零 HTTP 覆盖、零前端调用方），
且租户推导存在歧义——四端点均为
``db.query(LegacyUserMembership).filter(user_id == ...).first()`` 无排序取
首个成员（D-06 同型缺陷：多成员用户取到任意租户）。现按 canonical 契约
修复后挂载：租户上下文统一经 ``require_legacy_tenant``（显式 X-Tenant-ID
头 + 活跃成员校验，fail closed），端点内 Depends 与路由级依赖缓存复用
同一解析。

Exposes:
- GET /api/context/projects/{project_id}: Project context with permission filtering
- GET /api/context/snapshots/{snapshot_id}: Context snapshot details
- GET /api/context/snapshots/execution/{execution_id}: Snapshots for execution
- GET /api/context/explain/{execution_id}: Explainability for execution
- GET /api/context/cache/{project_id}: Context cache read（C-5.6，诚实空态）
- POST /api/context/cache/invalidate: Context cache invalidation（C-5.6，写端点）
- GET /api/context/history/{execution_id}: Snapshot version chain（C-5.6）

Security:
- All endpoints enforce Tenant Isolation via canonical require_legacy_tenant
- Permission filtering via ContextPermissionFilter
- No sensitive data exposure
- Enforce Human Gate rules (AI_GENERATED, WAITING_HUMAN)
"""
from __future__ import annotations

from typing import Dict, List, Optional, Any
import hashlib
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from auth import get_current_user
from legacy_tenant_http import require_legacy_tenant
from identity_bridge import resolve_principal
from rbac import has_permission
from router_errors import domain_error
from models import User

from .resolver import ContextResolver
from .snapshot import ContextSnapshotManager
from .cache import ContextCacheService
from .permission import ContextPermissionFilter
from .explain import ContextExplainer


router = APIRouter(prefix="/api/context", tags=["context-intelligence"])


@router.get("/projects/{project_id}")
def get_project_context(
    project_id: int,
    capabilities: Optional[List[str]] = Query(None, description="Agent capabilities to filter context"),
    current_user: User = Depends(get_current_user),
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get project context for Agent execution (with permission filtering).

    Enforces:
    - Tenant Isolation (canonical require_legacy_tenant: explicit X-Tenant-ID
      header + active membership validation, fail closed — D-06/D-14 repair)
    - Project access permission
    - Capability-based context filtering

    Returns:
        Project context package (safe, filtered)
    """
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
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-18：原为 ``400 + f"Failed to resolve context: {exc}"``，
        # 把 PermissionError / 资源不存在 / 未预期缺陷统统降级成"客户端错误"，
        # 并把内部异常原文回显给调用方。改走统一映射：授权 403、不存在 404、
        # 业务校验 400，未预期异常脱敏 500。
        raise domain_error(exc) from exc
    
    # Filter sensitive fields
    context = permission_filter.filter_sensitive_fields(context, "project")

    # Mark as AI_GENERATED (Human Gate)
    context["is_ai_generated"] = True
    context["requires_human_review"] = True

    # D-15 resolver→cache 写穿（write-through）：解析结果（含 AI 标记、已脱敏）
    # 按 (tenant, project, context_hash) upsert 入 context_cache，使后续
    # GET /api/context/cache/{project_id} 可命中（诚实空态前先有真实命中路径）。
    # context_hash 由最终上下文决定——同一解析结果同键刷新，禁重复行。
    context_hash = hashlib.sha1(str(context).encode("utf-8")).hexdigest()
    ContextCacheService(db, tenant_id).put(project_id, context_hash, context)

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
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get context snapshot by ID (for current tenant).

    Enforces:
    - Tenant Isolation (canonical require_legacy_tenant — D-06/D-14 repair)
    - Snapshot exists and accessible
    - No sensitive data exposure
    """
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
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get all snapshots for an Agent execution (current tenant).

    Enforces:
    - Tenant Isolation (canonical require_legacy_tenant — D-06/D-14 repair)
    - Execution exists and accessible
    """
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
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get context explainability for an Agent execution.

    Enforces:
    - Tenant Isolation (canonical require_legacy_tenant — D-06/D-14 repair)
    - Provides data source attribution (no blackbox)
    """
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
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-18：同 resolve 路径——不得把未知缺陷降级成 400 并回显原文。
        raise domain_error(exc) from exc


# ---------------------------------------------------------------------- #
# Wave2 C-5.6（D-14 scope ⑤）— Cache 读/失效 + Snapshot 版本链
# ---------------------------------------------------------------------- #

class _CacheInvalidateRequest(BaseModel):
    """缓存失效请求体（写端点；project_id 来自显式契约，禁路径/查询歧义）。"""
    project_id: int


@router.get("/cache/{project_id}")
def get_context_cache(
    project_id: int,
    current_user: User = Depends(get_current_user),
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Read latest non-expired context cache for project（D-14 scope ⑤）。

    **诚实空态**：无缓存 / 已过期一律 ``hit=false`` + 200（禁伪造命中）。
    读端点不设权限点（只读 + 空态零暴露）；租户隔离经 canonical
    require_legacy_tenant，服务层 tenant 强制。
    """
    service = ContextCacheService(db, tenant_id)
    entry = service.get_latest(project_id)
    if entry is None:
        return {"project_id": project_id, "hit": False}
    return {"project_id": project_id, "hit": True, "entry": entry}


@router.post("/cache/invalidate")
def invalidate_context_cache(
    payload: _CacheInvalidateRequest,
    current_user: User = Depends(get_current_user),
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Invalidate all cache entries for project（D-14 scope ⑤，写端点）。

    RBAC：``context.cache.manage``（治理写面，镜像 ai.budget.manage
    最小暴露范式）。身份主体经身份桥解析为 TenantUser principal
    （permissions_of_user 按 TenantUser 主键查——禁直传 legacy
    User.id，身份体系最高风险）；未绑定 → 403（fail closed）。
    """
    principal = resolve_principal(db, current_user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体（fail closed）")
    if not has_permission(db, tenant_id, principal.id, "context.cache.manage"):
        raise HTTPException(status_code=403, detail="权限不足: 需要 context.cache.manage")

    service = ContextCacheService(db, tenant_id)
    deleted = service.invalidate_project(payload.project_id)
    return {
        "project_id": payload.project_id,
        "invalidated": deleted,
    }


@router.get("/history/{execution_id}")
def get_snapshot_history(
    execution_id: str,
    current_user: User = Depends(get_current_user),
    tenant_id: int = Depends(require_legacy_tenant),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get snapshot version chain for execution（D-14 scope ⑤，只读投影）。

    链序 = version asc；每条携带 previous_hash 追溯坐标。空链返回
    count=0（诚实空态，非 404——无快照的执行仍是合法查询）。
    """
    manager = ContextSnapshotManager(db, tenant_id)
    chain = manager.get_version_chain(execution_id)
    return {
        "execution_id": execution_id,
        "tenant_id": tenant_id,
        "chain": chain,
        "count": len(chain),
    }
