"""Context Builder (Phase C-2) — generate standard Agent Context Package.

Responsible for:
- Aggregating read-only project/tender/score/product/cost data
- Enforcing Canonical Authority (single source of truth)
- Strict Tenant Isolation (only return current tenant's data)
- No data modification, read-only operations only

Security Constraints:
- All operations read-only, no business data modification
- Only returns data explicitly authorized for Agent
- Enforces Tenant Resolver to prevent cross-tenant access
- No sensitive data exposure (minimum privilege)
"""
from __future__ import annotations

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session

from models import Project, Tender, ScoreItem, Product  # WAVE1 models


class ContextBuilder:
    """Context Builder — generate Agent Context Package (read-only).
    
    Follows Canonical Authority and Tenant Isolation strictly.
    """
    
    def __init__(self, db: Session, tenant_id: int):
        self._db = db
        self._tenant_id = tenant_id
    
    def build_project_context(self, project_id: int) -> Dict[str, Any]:
        """Build full project context for Agent execution.
        
        Args:
            project_id: Project ID to load context for
        
        Returns:
            Standard Agent Context Package with project details, tender, score rules, etc.
        
        Raises:
            PermissionError: If project not found or not owned by tenant
        """
        # Validate project belongs to current tenant (Tenant Isolation)
        project = self._db.query(Project).filter(
            Project.id == project_id,
            Project.tenant_id == self._tenant_id,
        ).first()
        
        if not project:
            raise PermissionError(f"Project {project_id} not found or access denied")
        
        # Build context package (strict read-only)
        context = {
            "project": self._serialize_project(project),
            "tender": self._get_tender(project_id),
            "score_rules": self._get_score_rules(project_id),
            "technical_requirements": self._get_technical_requirements(project_id),
            "commercial_requirements": self._get_commercial_requirements(project_id),
            "products": self._get_products(project_id),
            "cost": self._get_cost(project_id),
            "risk": self._get_risk_analysis(project_id),
            "history": self._get_bid_history(project_id),
            "ai_execution": self._get_recent_executions(project_id),
        }
        
        return context
    
    def _serialize_project(self, project: Project) -> Dict[str, Any]:
        """Serialize project to safe dict (no sensitive data)."""
        return {
            "id": project.id,
            "name": project.name,
            "status": project.status,
            "budget": float(project.budget) if project.budget else None,
            "tender_count": len(project.tenders) if hasattr(project, "tenders") else 0,
        }
    
    def _get_tender(self, project_id: int) -> Optional[Dict[str, Any]]:
        """Get latest tender for project (tenant-isolated, via canonical bridge).

        W2-B03 P0 修复：原实现直接按 ``Tender.project_id`` / ``tender.name`` 查询，
        但 canonical Tender 模型既无 ``project_id`` 也无 ``name`` 列（链接经
        ``biz_project_id`` → biz_projects，名称为 ``title``），查询在 ORM 编译期
        即 AttributeError。按 Phase 32 架构红线（NO ID-equality inference），
        legacy project → canonical BizProject 只走显式桥（canonical_entity_links），
        再按 ``Tender.biz_project_id`` 取招标；无桥 = UNRESOLVED，返回 None。
        """
        from canonical_bridge import list_links

        links = list_links(
            self._db, self._tenant_id,
            legacy_type="project", canonical_type="biz_project",
            legacy_id=project_id,
        )
        if not links:
            return None

        tender = self._db.query(Tender).filter(
            Tender.biz_project_id == links[0].canonical_id,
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
    
    def _get_score_rules(self, project_id: int) -> List[Dict[str, Any]]:
        """Get score rules for project (tenant-isolated)."""
        rules = self._db.query(ScoreItem).filter(
            ScoreItem.project_id == project_id,
            ScoreItem.tenant_id == self._tenant_id,
        ).all()
        
        return [
            {
                "id": r.id,
                "name": r.name,
                "weight": float(r.weight) if r.weight else 0,
                "type": r.type,
            } for r in rules
        ]
    
    def _get_technical_requirements(self, project_id: int) -> Optional[Dict[str, Any]]:
        """Get technical requirements for project (read-only)."""
        # Implementation would access canonical technical requirements
        return None  # Placeholder
    
    def _get_commercial_requirements(self, project_id: int) -> Optional[Dict[str, Any]]:
        """Get commercial requirements for project (read-only)."""
        # Implementation would access canonical commercial terms
        return None  # Placeholder
    
    def _get_products(self, project_id: int) -> List[Dict[str, Any]]:
        """Get products for project (tenant-isolated, minimum data)."""
        # W2-B03 P0 修复：原按 ``Product.status == "active"`` 过滤，但 legacy Product
        # 模型无 status 列（寻源状态为 sourcing_status）→ ORM 编译期 AttributeError。
        # 收敛为 tenant + project 作用域（最小权限由显式字段序列化保证）。
        products = self._db.query(Product).filter(
            Product.project_id == project_id,
            Product.tenant_id == self._tenant_id,
        ).limit(100).all()
        
        return [
            {
                "id": p.id,
                "name": p.name,
                "model": p.model,
                "category": p.category,
            } for p in products
        ]
    
    def _get_cost(self, project_id: int) -> Optional[Dict[str, Any]]:
        """Get cost summary for project (read-only, aggregate only)."""
        # Implementation would access cost calculations
        return None  # Placeholder
    
    def _get_risk_analysis(self, project_id: int) -> Optional[Dict[str, Any]]:
        """Get risk assessment for project (read-only summary)."""
        # Implementation would access risk data
        return None  # Placeholder
    
    def _get_bid_history(self, project_id: int) -> List[Dict[str, Any]]:
        """Get bid history for project (summary only)."""
        # Implementation would access previous bids
        return []  # Placeholder
    
    def _get_recent_executions(self, project_id: int) -> List[Dict[str, Any]]:
        """Get recent AI executions for project (summary only)."""
        # Implementation would access agent_execution records
        return []  # Placeholder
