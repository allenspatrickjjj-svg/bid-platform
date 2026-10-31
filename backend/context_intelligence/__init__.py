"""Context Intelligence Runtime (Phase C-3 / Wave2 C-5.6) — Unified AI Context Layer.

Core Components:
1. Context Resolver: Multi-dimensional project context aggregation (project/tender/score/product/cost/risk)
2. Context Snapshot: Snapshot creation and management (for audit/explainability)
3. Context Permission Filter: Tenant/Project/RBAC permission enforcement
4. Context Explainability: Source attribution for AI execution results
5. Context Cache (C-5.6, D-14): project context resolution cache
   (read-time expiry filter, no purge daemon, tenant-forced)

Security Constraints:
- Strict Tenant Isolation (all operations bound to tenant_id)
- Canonical Authority (all data from business service layer, no direct DB access)
- No sensitive data exposure (minimum privilege filtering)
- AI-generated content follows Human Gate rules (Phase C-2)
- No modification to WAVE1 code or data
"""
from .models import AgentContextSnapshot, ContextCache
from .resolver import ContextResolver
from .snapshot import ContextSnapshotManager
from .permission import ContextPermissionFilter
from .explain import ContextExplainer
from .cache import ContextCacheService

__all__ = [
    "AgentContextSnapshot",
    "ContextCache",
    "ContextResolver",
    "ContextSnapshotManager",
    "ContextPermissionFilter",
    "ContextExplainer",
    "ContextCacheService",
]
