"""Context Resolver (Phase C-3) — multi-dimensional project context aggregation.

Responsible for:
- Aggregating project/tender/score/product/cost/risk data from business services
- Generating standardized Agent Context Package for AI execution
- Enforcing Canonical Authority (single source of truth)
- Strict Tenant Isolation (no cross-tenant data access)

Security Constraints:
- **READ ONLY**: All operations use business services, no data modification
- Tenant Isolation: All queries filtered by tenant_id via Canonical Resolver
- Minimum Privilege: Only returns data requested by Agent capabilities
- No sensitive data exposure: Truncates/filters sensitive fields
"""
from __future__ import annotations

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session

from models import BizProject, Product, ScoreItem, Tender
from canonical_bridge import resolve_legacy


class ContextResolver:
    """Context Resolver — aggregate project context for Agent execution.
    
    Enforces:
    1. Canonical Authority (read-only from business service layer)
    2. Tenant Isolation (all operations bound to current tenant)
    3. Minimum Privilege (only requested fields in output)
    """
    
    def __init__(self, db: Session, tenant_id: int):
        self._db = db
        self._tenant_id = tenant_id
    
    def resolve_project_context(
        self,
        project_id: int,
        capabilities: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Resolve full project context for Agent execution.
        
        Args:
            project_id: Project to resolve context for
            capabilities: Optional list of Agent capabilities (for field filtering)
        
        Returns:
            Standardized Agent Context Package with project data
        
        Raises:
            PermissionError: If project not found or tenant mismatch
        """
        # D-15 裁决：project_id 现在语义为 canonical `biz_projects.id`（与
        # context_cache / agent_context_snapshots 的 FK 靶一致）。解析前先以
        # canonical BizProject 校验归属（tenant 强制，fail closed）。
        project = self._db.query(BizProject).filter(
            BizProject.id == project_id,
            BizProject.tenant_id == self._tenant_id,
        ).first()

        if not project:
            raise PermissionError(f"Project {project_id} not found or access denied")

        # Build context package (strict read-only, no modification)
        context = {
            "project": self._serialize_project(project, capabilities),
            "tender": self._get_tender(project_id, capabilities),
            "score_rules": self._get_score_rules(project_id, capabilities),
            "products": self._get_products(project_id, capabilities),
            "cost": self._get_cost_summary(project_id, capabilities),
            "risk": self._get_risk_summary(project_id, capabilities),
            "history": self._get_bid_history(project_id, capabilities),
        }
        
        # Filter out empty/unsolicited fields based on capabilities
        if capabilities:
            context = self._filter_by_capabilities(context, capabilities)
        
        return context
    
    def _serialize_project(self, project: Any, capabilities: Optional[List[str]] = None) -> Dict[str, Any]:
        """Serialize canonical BizProject to safe dict (no sensitive data).

        D-15：project_id 现在为 canonical ``biz_projects.id``，故序列化源改为
        ``BizProject``。BizProject 无 ``budget`` 列（预算属独立财务域，且 canonical
        租户无 legacy Project 行可取）——budget 不再出现在项目切片中（诚实：
        无 canonical 数据源即不声称有值）。
        """
        data = {
            "id": project.id,
            "name": project.name,
            "status": project.status,
            "created_at": project.created_at,
        }
        return data

    def _get_tender(self, project_id: int, capabilities: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """Get tender data for project (tenant-isolated, canonical-native).

        D-15：``project_id`` 现在为 canonical ``biz_projects.id``，而 canonical
        ``Tender`` 已直接经 ``biz_project_id`` 归属（无需再走 legacy→canonical
        桥）。无对应招标 = UNRESOLVED，返回 None（诚实空态）。
        """
        tender = self._db.query(Tender).filter(
            Tender.biz_project_id == project_id,
            Tender.tenant_id == self._tenant_id,
        ).order_by(Tender.created_at.desc()).first()

        if not tender:
            return None

        return {
            "id": tender.id,
            "name": tender.title,
            "status": tender.status,
            "bid_deadline": tender.bid_deadline,
        }

    def _legacy_project_id(self, project_id: int) -> Optional[int]:
        """D-15：canonical ``biz_projects.id`` → legacy ``projects.id`` 桥接。

        仅走显式桥（canonical_entity_links，NO ID-equality inference）。无桥 =
        该 canonical 项目无 legacy 对应（canonical 租户常态）→ 返回 None，
        调用方据此返回空切片（诚实，不伪造 legacy 数据）。
        """
        links = resolve_legacy(
            self._db, self._tenant_id, "biz_project", project_id,
            legacy_type="project",
        )
        return links.get("project")

    def _get_score_rules(self, project_id: int, capabilities: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Get score rules for project (filter by capability if needed).

        D-15：canonical project_id 先桥接到 legacy project_id（若存在）再查
        legacy ``ScoreItem``；无桥 → 空列表（canonical 租户无 legacy 评分数据）。
        """
        legacy_pid = self._legacy_project_id(project_id)
        if legacy_pid is None:
            return []
        rules = self._db.query(ScoreItem).filter(
            ScoreItem.project_id == legacy_pid,
            ScoreItem.tenant_id == self._tenant_id,
        ).all()

        if capabilities and "scoring" not in capabilities:
            return []

        return [
            {
                "id": r.id,
                "name": r.name,
                "weight": float(r.weight) if r.weight else 0,
                "type": r.type,
            } for r in rules
        ]

    def _get_products(self, project_id: int, capabilities: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Get products for project (filter by capability if needed).

        D-15：同 ``_get_score_rules``——canonical project_id 桥接 legacy 后查
        legacy ``Product``；无桥 → 空列表。
        """
        legacy_pid = self._legacy_project_id(project_id)
        if legacy_pid is None:
            return []
        products = self._db.query(Product).filter(
            Product.project_id == legacy_pid,
            Product.tenant_id == self._tenant_id,
        ).limit(50).all()

        if capabilities and "products" not in capabilities:
            return []

        return [
            {
                "id": p.id,
                "name": p.name,
                "model": p.model,
                "category": p.category,
            } for p in products
        ]
    
    def _get_cost_summary(self, project_id: int, capabilities: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """Get cost summary (safe aggregation only)."""
        if capabilities and "cost" not in capabilities:
            return None
        
        # Cost data from business service (read-only)
        return None  # Placeholder: calls cost service layer
    
    def _get_risk_summary(self, project_id: int, capabilities: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """Get risk assessment summary (safe aggregation only)."""
        if capabilities and "risk" not in capabilities:
            return None
        
        return None  # Placeholder: calls risk service layer
    
    def _get_bid_history(self, project_id: int, capabilities: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Get bid history (summary only, no sensitive data)."""
        if capabilities and "history" not in capabilities:
            return []
        
        # Bid history from business service (read-only, summary only)
        return []  # Placeholder: calls bid history service
    
    def _filter_by_capabilities(self, context: Dict[str, Any], capabilities: List[str]) -> Dict[str, Any]:
        """Filter context fields based on Agent capabilities."""
        allowed_fields = set()
        for cap in capabilities:
            if cap == "analysis":
                allowed_fields.update(["project", "tender"])
            elif cap == "scoring":
                allowed_fields.add("score_rules")
            elif cap == "products":
                allowed_fields.add("products")
            elif cap == "cost":
                allowed_fields.add("cost")
            elif cap == "risk":
                allowed_fields.add("risk")
        
        # Always include project and basic info
        allowed_fields.add("project")
        
        return {k: v for k, v in context.items() if k in allowed_fields}
