"""TASK-025 — Tender Operations Flywheel 测试：编排 / 知识沉淀 / 隔离 / 边界。

覆盖：
- 飞轮 run 编排全生命周期（Ops Loop + AI Review + Score Simulation + Knowledge 沉淀）。
- Retrospective → Knowledge 闭环（沉淀到 RAG KnowledgeBase）。
- 复用 TASK-018 Ops Loop / 019 Review / 020 Simulation。
- 跨租户拒绝。
- 边界：不实现 TASK-026 Observability / Audit / Cost。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import solution as solution_service
import flywheel as fw_service
from enterprise import CrossTenantError


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


class FakeOpsLoop:
    """Fake Ops Loop（避免真实网络）。"""

    def create(self, db, tenant_id, tender_id, solution_id=None):
        return 1

    def run(self, db, tenant_id, job_id):
        return {"status": "completed", "job_id": job_id,
                "step_results": {"tender_analysis": {"engine": "simulated"}}}


# =====================================================================
# 飞轮编排
# =====================================================================

class TestFlywheel:

    def test_run_full_flywheel_with_knowledge_deposit(self, db):
        """飞轮 run 完成全生命周期 + 知识沉淀到 RAG。"""
        t = _make_tenant(db)
        tdr = tender_service.create_tender(db, t.id, "智慧城市招标")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
        ch = solution_service.add_chapter(db, t.id, sol.id, "章")
        sec = solution_service.add_section(db, t.id, ch.id, "节")
        solution_service.write_content(db, t.id, sol.id, sec.id, "方案内容", "ai_draft", source="ai")

        fw = fw_service.TenderFlywheel(ops_loop=FakeOpsLoop())
        out = fw.run(db, t.id, tdr.id, solution_id=sol.id)
        assert out["tender_id"] == tdr.id
        assert out["ops_loop"]["status"] == "completed"
        assert out["review_id"] is not None          # AI Review 已执行
        assert out["simulation_id"] is not None      # Score Simulation 已执行
        assert len(out["knowledge_document_ids"]) == 1  # 知识已沉淀

    def test_knowledge_deposited_to_rag_knowledge_base(self, db):
        """复盘知识沉淀到租户的 'bid-experience' 知识库。"""
        t = _make_tenant(db)
        tdr = tender_service.create_tender(db, t.id, "招标")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
        fw = fw_service.TenderFlywheel(ops_loop=FakeOpsLoop())
        fw.run(db, t.id, tdr.id, solution_id=sol.id)
        from models import KnowledgeBase, KnowledgeDocument
        kb = (db.query(KnowledgeBase)
              .filter(KnowledgeBase.tenant_id == t.id,
                      KnowledgeBase.code == "bid-experience").first())
        assert kb is not None
        docs = db.query(KnowledgeDocument).filter(
            KnowledgeDocument.knowledge_base_id == kb.id).all()
        assert len(docs) >= 1

    def test_knowledge_base_reused_across_runs(self, db):
        """多次飞轮复用同一经验知识库（不重复创建）。"""
        t = _make_tenant(db)
        tdr = tender_service.create_tender(db, t.id, "招标")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
        fw = fw_service.TenderFlywheel(ops_loop=FakeOpsLoop())
        fw.run(db, t.id, tdr.id, solution_id=sol.id)
        fw.run(db, t.id, tdr.id, solution_id=sol.id)
        from models import KnowledgeBase
        count = (db.query(KnowledgeBase)
                 .filter(KnowledgeBase.tenant_id == t.id,
                         KnowledgeBase.code == "bid-experience").count())
        assert count == 1   # 复用，不重复创建


# =====================================================================
# Tenant Isolation & 边界
# =====================================================================

class TestIsolationAndBoundary:

    def test_cross_tenant_flywheel_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = tender_service.create_tender(db, ta.id, "招标A")
        fw = fw_service.TenderFlywheel(ops_loop=FakeOpsLoop())
        with pytest.raises(CrossTenantError):
            fw.run(db, tb.id, tdr_a.id)

    def test_no_observability(self):
        """【边界】不实现 TASK-026 Observability / Audit / Cost。"""
        assert not hasattr(fw_service, "AITrace")
        assert not hasattr(fw_service, "token_usage")
        assert not hasattr(fw_service, "cost_tracking")
        assert not hasattr(fw_service, "audit_log")
