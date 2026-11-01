"""Context Builder (Phase C-2 / agent-execution canonicalization) — generate standard Agent Context Package.

Responsible for:
- Aggregating read-only project/tender/score/product/cost data
- Enforcing Canonical Authority (single source of truth = BizProject)
- Strict Tenant Isolation (only return current tenant's data)
- No data modification, read-only operations only

Security Constraints:
- All operations read-only, no business data modification
- Only returns data explicitly authorized for Agent
- Enforces Tenant Resolver to prevent cross-tenant access
- No sensitive data exposure (minimum privilege)

agent-execution canonicalization 变更（本文件）：

``project_id`` 入参现在代表 **canonical biz_projects.id**（canonical 租户只存在
biz_projects 行；legacy projects 无行）。因此本构建器以 ``BizProject`` 为权威项目源，
不再查询 legacy ``Project``（旧实现查 legacy Project 在 canonical 租户恒 PermissionError，
导致生产默认租户 agent-execution 实际不可用）。

桥接策略（NO ID-equality inference，遵循 Phase 32 红线）：
- Tender 已是 canonical 域，直接按 ``Tender.biz_project_id == project_id`` 取招标；
- ScoreItem / Product 仍是 legacy 域（``project_id`` 指向 legacy projects），经由
  ``canonical_bridge.resolve_legacy`` 显式桥回 legacy project id 后再查；
  无桥（canonical-only 租户无 legacy 行）= UNRESOLVED，返回空列表（不崩溃）。
- 预算（budget）为 legacy Project 字段，canonical BizProject 无此列且预算现归属 Tender，
  故从项目序列化中移除（去 budget）。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session

from models import BizProject, Tender, ScoreItem, Product  # canonical + legacy(bridge)
from canonical_bridge import resolve_legacy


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
            project_id: Canonical BizProject ID to load context for

        Returns:
            Standard Agent Context Package with project details, tender, score rules, etc.

        Raises:
            PermissionError: If biz_project not found or not owned by tenant
        """
        # Canonical Authority：以 BizProject 为权威项目源（tenant-isolated）。
        project = self._db.query(BizProject).filter(
            BizProject.id == project_id,
            BizProject.tenant_id == self._tenant_id,
        ).first()

        if not project:
            raise PermissionError(
                f"BizProject {project_id} not found or access denied")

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

    def _serialize_project(self, project: BizProject) -> Dict[str, Any]:
        """Serialize canonical project to safe dict (no sensitive data, no budget)."""
        return {
            "id": project.id,
            "name": project.name,
            "status": project.status,
            "code": getattr(project, "code", None),
        }

    def _get_tender(self, project_id: int) -> Optional[Dict[str, Any]]:
        """Get latest tender for canonical project (tenant-isolated, canonical-scoped).

        Tender 已是 canonical 域，直接按 ``biz_project_id`` 取招标；无对应招标返回 None。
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
        """Resolve canonical biz_project → legacy project id via explicit bridge.

        Returns legacy project id if a proven/derived/manual link exists; otherwise
        None (canonical-only tenant has no legacy rows). NO ID-equality inference.
        """
        links = resolve_legacy(
            self._db, self._tenant_id,
            canonical_type="biz_project", canonical_id=project_id,
            legacy_type="project",
        )
        return links.get("project")

    def _get_score_rules(self, project_id: int) -> List[Dict[str, Any]]:
        """Get score rules for project (tenant-isolated, bridged to legacy)."""
        legacy_pid = self._legacy_project_id(project_id)
        if legacy_pid is None:
            return []
        rules = self._db.query(ScoreItem).filter(
            ScoreItem.project_id == legacy_pid,
            ScoreItem.tenant_id == self._tenant_id,
        ).all()

        return [
            {
                "id": r.id,
                "name": r.name,
                "category": r.category,
                "max_score": float(r.max_score) if r.max_score is not None else None,
                "target_score": float(r.target_score) if r.target_score is not None else None,
                "current_score": float(r.current_score) if r.current_score is not None else None,
                "status": r.status,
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
        """Get products for project (tenant-isolated, minimum data, bridged to legacy)."""
        legacy_pid = self._legacy_project_id(project_id)
        if legacy_pid is None:
            return []
        products = self._db.query(Product).filter(
            Product.project_id == legacy_pid,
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
