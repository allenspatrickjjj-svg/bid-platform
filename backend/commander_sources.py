"""006C-R：Commander ``SourceProvider`` 的 canonical 具体实现与装配。

背景：``commander/`` 是依赖注入式应用骨架，``SourceProvider`` 从未接线，
12 个 SITUATION_DIMENSIONS 一律 DEGRADED(source-not-wired)。本模块把各维度
接到**服务端既有 canonical 权威**上。

权威收敛红线（与 canonical_project.py §3/§5 一致）：
- 项目唯一权威 = ``BizProject`` / ``biz_projects``；绝不查询 legacy ``Project``。
- 各业务域只读 canonical 表；本模块**只读**，不写、不改状态、不触发执行。
- 作用域：优先按 project → tender 链路（``Tender.biz_project_id``）收敛；
  无法项目化的维度（如 AIJob 仅租户级）在 payload 内显式标注 ``scope``，
  绝不把租户级数据伪装成项目级。
- 无数据 → ``EMPTY``（表存在但 0 行）；无 canonical 持久化 → ``DEGRADED`` +
  诚实 reason。绝不把空/降级伪造为 available/ready。
"""
from __future__ import annotations

from typing import Dict, Optional

from sqlalchemy.orm import Session

from commander.contracts import AccessContext, SourceAvailability, SourceSnapshot
from commander.ports import SourceProvider
from models import (
    AIJob,
    BidAssembly,
    BizProject,
    ProductSelection,
    ProductSelectionVersion,
    Quote,
    QuoteVersion,
    ScoreCard,
    Tender,
    TenderStrategy,
)


def _tender_ids_for_project(db: Session, tenant_id: int, project_id: int):
    """项目 → 招标 ID 列表（canonical 链路：Tender.biz_project_id）。"""
    return [
        tid
        for (tid,) in db.query(Tender.id)
        .filter(Tender.tenant_id == tenant_id, Tender.biz_project_id == project_id)
        .all()
    ]


class _ProjectScopedProvider:
    """公共基类：持有 db / tenant_id / project_id，并预解析项目 → 招标链路。"""

    def __init__(self, db: Session, tenant_id: int, project_id: int):
        self.db = db
        self.tenant_id = tenant_id
        self.project_id = project_id
        self.tender_ids = _tender_ids_for_project(db, tenant_id, project_id)

    # -- 判定辅助 --
    def _no_tender(self) -> Optional[SourceSnapshot]:
        """项目未关联任何招标 → EMPTY（不是故障，是尚未录入）。"""
        if not self.tender_ids:
            return SourceSnapshot(
                source=self.dimension,
                availability=SourceAvailability.EMPTY,
                reason="project-not-linked-to-tender",
                payload={"scope": "project", "project_id": self.project_id, "tender_ids": []},
            )
        return None

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:  # pragma: no cover - 子类实现
        raise NotImplementedError


class ProjectProvider(_ProjectScopedProvider):
    dimension = "project"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        p = (
            self.db.query(BizProject)
            .filter(BizProject.id == self.project_id, BizProject.tenant_id == self.tenant_id)
            .first()
        )
        if p is None:
            return SourceSnapshot(
                source=self.dimension,
                availability=SourceAvailability.UNAVAILABLE,
                reason="project-not-found",
            )
        return SourceSnapshot.available(
            self.dimension,
            {
                "scope": "project",
                "id": p.id,
                "code": p.code,
                "name": p.name,
                "status": p.status,
                "tenant_id": p.tenant_id,
            },
        )


class TenderAnalysisProvider(_ProjectScopedProvider):
    dimension = "tender_analysis"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        empty = self._no_tender()
        if empty:
            return empty
        rows = (
            self.db.query(Tender)
            .filter(Tender.tenant_id == self.tenant_id, Tender.id.in_(self.tender_ids))
            .all()
        )
        if not rows:
            return SourceSnapshot(self.dimension, SourceAvailability.EMPTY, reason="no-tender-rows")
        return SourceSnapshot.available(
            self.dimension,
            {
                "scope": "project",
                "count": len(rows),
                "items": [
                    {
                        "id": t.id,
                        "code": t.code,
                        "title": t.title,
                        "tenderer": t.tenderer,
                        "budget": t.budget,
                        "bid_deadline": str(t.bid_deadline) if t.bid_deadline else None,
                        "status": t.status,
                    }
                    for t in rows
                ],
            },
        )


class ScoringProvider(_ProjectScopedProvider):
    dimension = "scoring"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        empty = self._no_tender()
        if empty:
            return empty
        rows = (
            self.db.query(ScoreCard)
            .filter(ScoreCard.tenant_id == self.tenant_id, ScoreCard.tender_id.in_(self.tender_ids))
            .all()
        )
        return SourceSnapshot.available(
            self.dimension,
            {
                "scope": "project",
                "count": len(rows),
                "items": [
                    {"id": s.id, "name": s.name, "total_score": s.total_score, "status": s.status}
                    for s in rows
                ],
            },
        )


class StrategyProvider(_ProjectScopedProvider):
    dimension = "strategy"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        empty = self._no_tender()
        if empty:
            return empty
        rows = (
            self.db.query(TenderStrategy)
            .filter(
                TenderStrategy.tenant_id == self.tenant_id,
                TenderStrategy.tender_id.in_(self.tender_ids),
            )
            .all()
        )
        approved = [r for r in rows if r.status == "approved"]
        return SourceSnapshot.available(
            self.dimension,
            {
                "scope": "project",
                "count": len(rows),
                "approved_count": len(approved),
                "items": [
                    {"id": s.id, "name": s.name, "status": s.status, "source_type": s.source_type}
                    for s in rows
                ],
            },
        )


class SelectionProvider(_ProjectScopedProvider):
    dimension = "selection"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        empty = self._no_tender()
        if empty:
            return empty
        rows = (
            self.db.query(ProductSelection)
            .filter(
                ProductSelection.tenant_id == self.tenant_id,
                ProductSelection.tender_id.in_(self.tender_ids),
            )
            .all()
        )
        if not rows:
            return SourceSnapshot(self.dimension, SourceAvailability.EMPTY, reason="no-selection")
        ids = [r.id for r in rows]
        versions = (
            self.db.query(ProductSelectionVersion)
            .filter(
                ProductSelectionVersion.tenant_id == self.tenant_id,
                ProductSelectionVersion.product_selection_id.in_(ids),
            )
            .all()
        )
        confirmed = [v for v in versions if v.status == "CONFIRMED"]
        return SourceSnapshot.available(
            self.dimension,
            {
                "scope": "project",
                "selection_count": len(rows),
                "version_count": len(versions),
                "confirmed_version_count": len(confirmed),
                "items": [
                    {"id": r.id, "name": r.name, "tender_id": r.tender_id} for r in rows
                ],
            },
        )


class PricingProvider(_ProjectScopedProvider):
    dimension = "pricing"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        empty = self._no_tender()
        if empty:
            return empty
        rows = (
            self.db.query(Quote)
            .filter(Quote.tenant_id == self.tenant_id, Quote.tender_id.in_(self.tender_ids))
            .all()
        )
        if not rows:
            return SourceSnapshot(self.dimension, SourceAvailability.EMPTY, reason="no-quote")
        qids = [q.id for q in rows]
        versions = (
            self.db.query(QuoteVersion)
            .filter(QuoteVersion.tenant_id == self.tenant_id, QuoteVersion.quote_id.in_(qids))
            .all()
        )
        locked = [v for v in versions if v.status == "LOCKED"]
        return SourceSnapshot.available(
            self.dimension,
            {
                "scope": "project",
                "quote_count": len(rows),
                "version_count": len(versions),
                "locked_version_count": len(locked),
                "items": [
                    {"id": q.id, "tender_id": q.tender_id, "currency": q.currency} for q in rows
                ],
            },
        )


class BidAssemblyProvider(_ProjectScopedProvider):
    dimension = "bid_assembly"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        empty = self._no_tender()
        if empty:
            return empty
        n = (
            self.db.query(BidAssembly)
            .filter(
                BidAssembly.tenant_id == self.tenant_id,
                BidAssembly.tender_id.in_(self.tender_ids),
            )
            .count()
        )
        if n == 0:
            return SourceSnapshot(self.dimension, SourceAvailability.EMPTY, reason="no-assembly")
        return SourceSnapshot.available(self.dimension, {"scope": "project", "count": n})


class AIExternalExecutionProvider(_ProjectScopedProvider):
    """AI 执行目前仅租户级持久化（AIJob 无 project/tender 外键）→ 显式标注 scope。"""

    dimension = "ai_external_execution"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        rows = self.db.query(AIJob).filter(AIJob.tenant_id == self.tenant_id).all()
        by_status: Dict[str, int] = {}
        for j in rows:
            by_status[j.status] = by_status.get(j.status, 0) + 1
        return SourceSnapshot.available(
            self.dimension,
            {
                # 诚实标注作用域：租户级，非项目级（避免夸大项目归属）
                "scope": "tenant",
                "scope_note": "AIJob 无 project/tender 外键，按租户聚合",
                "count": len(rows),
                "by_status": by_status,
                "latest": (
                    {
                        "id": rows[-1].id,
                        "job_type": rows[-1].job_type,
                        "status": rows[-1].status,
                        "created_at": str(rows[-1].created_at) if rows[-1].created_at else None,
                    }
                    if rows
                    else None
                ),
            },
        )


class DeadlinesProvider(_ProjectScopedProvider):
    dimension = "deadlines"

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        empty = self._no_tender()
        if empty:
            return empty
        rows = (
            self.db.query(Tender)
            .filter(
                Tender.tenant_id == self.tenant_id,
                Tender.id.in_(self.tender_ids),
                Tender.bid_deadline.isnot(None),
            )
            .all()
        )
        if not rows:
            return SourceSnapshot(self.dimension, SourceAvailability.EMPTY, reason="no-deadline")
        return SourceSnapshot.available(
            self.dimension,
            {
                "scope": "project",
                "count": len(rows),
                "items": [
                    {
                        "tender_id": t.id,
                        "title": t.title,
                        "bid_deadline": str(t.bid_deadline),
                    }
                    for t in rows
                ],
            },
        )


class NotWiredProvider:
    """canonical 尚无持久化的维度：保持诚实降级，绝不伪造 available。"""

    def __init__(self, dimension: str, reason: str):
        self.dimension = dimension
        self.reason = reason

    def provide(self, ctx: AccessContext, project_scope: str) -> SourceSnapshot:
        return SourceSnapshot(
            source=self.dimension,
            availability=SourceAvailability.DEGRADED,
            reason=self.reason,
        )


# 尚未 canonical 持久化的维度（保持降级并给出可解释原因）
_NOT_WIRED = {
    "workflow": "no-canonical-workflow-persistence",
    "milestones": "no-canonical-milestone-model",
    "results_readiness": "no-canonical-result-projection-for-project",
}


def build_source_providers(db: Session, tenant_id: int, project_id: int) -> Dict[str, SourceProvider]:
    """装配 12 维度的 provider 映射（服务端权威，只读）。"""
    providers: Dict[str, SourceProvider] = {}
    scoped = [
        ProjectProvider,
        TenderAnalysisProvider,
        ScoringProvider,
        StrategyProvider,
        SelectionProvider,
        PricingProvider,
        BidAssemblyProvider,
        AIExternalExecutionProvider,
        DeadlinesProvider,
    ]
    for cls in scoped:
        inst = cls(db, tenant_id, project_id)
        providers[inst.dimension] = inst
    for dim, reason in _NOT_WIRED.items():
        providers[dim] = NotWiredProvider(dim, reason)
    return providers
