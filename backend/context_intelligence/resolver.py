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
        # Validate project belongs to current tenant (Tenant Isolation)
        from models import Project
        project = self._db.query(Project).filter(
            Project.id == project_id,
            Project.tenant_id == self._tenant_id,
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
        """Serialize project to safe dict (no sensitive data)."""
        # W2-B03 P0 修复：legacy Project 模型无 created_at 列（该项目实体从未定义
        # 该字段），原直取在运行期 AttributeError。用 getattr 兜底为 None。
        data = {
            "id": project.id,
            "name": project.name,
            "status": project.status,
            "created_at": getattr(project, "created_at", None),
        }
        # Add budget only if allowed by capabilities (cost/finance related)
        if not capabilities or "cost" in capabilities or "finance" in capabilities:
            data["budget"] = float(project.budget) if project.budget else None
        
        return data
    
    def _get_tender(self, project_id: int, capabilities: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """Get tender data for project (tenant-isolated, via canonical bridge).

        W2-B03 P0 修复：原实现直接按 ``Tender.project_id`` / ``tender.name`` 查询，
        但 canonical Tender 模型既无 ``project_id`` 也无 ``name`` 列（链接经
        ``biz_project_id`` → biz_projects，名称为 ``title``），查询在 ORM 编译期
        即 AttributeError。按 Phase 32 架构红线（NO ID-equality inference），
        legacy project → canonical BizProject 只走显式桥（canonical_entity_links），
        再按 ``Tender.biz_project_id`` 取招标；无桥 = UNRESOLVED，返回 None。
        """
        from models import Tender
        from canonical_bridge import list_links

        links = list_links(
            self._db, self._tenant_id,
            legacy_type="project", canonical_type="biz_project",
            legacy_id=project_id,
        )
        if not links:
            return None
        biz_project_id = links[0].canonical_id

        tender = self._db.query(Tender).filter(
            Tender.biz_project_id == biz_project_id,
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
    
    def _get_score_rules(self, project_id: int, capabilities: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Get score rules for project (filter by capability if needed)."""
        from models import ScoreItem
        rules = self._db.query(ScoreItem).filter(
            ScoreItem.project_id == project_id,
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
        """Get products for project (filter by capability if needed)."""
        from models import Product
        # W2-B03 P0 修复：原按 ``Product.status == "active"`` 过滤，但 legacy Product
        # 模型无 status 列（寻源状态为 sourcing_status）→ ORM 编译期 AttributeError。
        # 收敛为 tenant + project 作用域（最小权限由显式字段序列化保证）。
        products = self._db.query(Product).filter(
            Product.project_id == project_id,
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
