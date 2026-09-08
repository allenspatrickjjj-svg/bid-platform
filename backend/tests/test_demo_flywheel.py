"""V1.0-29 — 飞轮评审/仿真示范数据种子测试。

验证 demo_flywheel.build_flywheel_demo()：
- 幂等：首次 created=True，第二次 created=False（不重复造数）；
- 造出的富数据方案经飞轮编排后，AI Review 产出【恰 1 条 medium 改进项】
  （近三年同类项目业绩未在正文体现），无占位/高危/禁限 issue；
- Score Simulation 产出非零预计得分（≈15.0）+ 2 个失分项 + 提升建议；
- Knowledge Gate：编排 knowledge_document_ids 恒空。

隔离：使用独立内存 SQLite，绝不触碰真实库（遵循测试隔离红线）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
import demo_flywheel
import flywheel as fw_service
import review as review_service
import simulation as sim_service


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def test_demo_seed_idempotent(db):
    """种子幂等：首次创建、二次跳过。"""
    first = demo_flywheel.build_flywheel_demo(db)
    assert first["created"] is True
    assert first["tender_id"] and first["solution_id"]

    second = demo_flywheel.build_flywheel_demo(db)
    assert second["created"] is False
    assert second["tender_id"] == first["tender_id"]


def test_demo_review_yields_single_actionable_issue(db):
    """富数据方案评审：恰 1 条 medium（业绩未体现），无 high/critical/占位。"""
    info = demo_flywheel.build_flywheel_demo(db)
    tid = info["tenant_id"]

    # 用真实飞轮编排（FakeOps 避免网络；评审/仿真是确定性规则，真实执行）
    class FakeOps:
        def create(self, db, tenant_id, tender_id, solution_id=None):
            return 1

        def run(self, db, tenant_id, job_id):
            return {"status": "completed", "job_id": job_id, "step_results": {}}

    fw = fw_service.TenderFlywheel(ops_loop=FakeOps())
    out = fw.run(db, tid, info["tender_id"])
    assert out["review_id"] is not None
    assert out["simulation_id"] is not None
    assert out["knowledge_document_ids"] == []   # 编排不沉淀

    detail = review_service.review_detail(db, out["review_id"])
    issues = detail["issues"]
    severities = [i["severity"] for i in issues]
    categories = [i["category"] for i in issues]

    # 恰 1 条问题，且为 parameter/medium（业绩要求未在正文体现）
    assert len(issues) == 1
    assert severities == ["medium"]
    assert categories == ["parameter"]
    assert "业绩" in (issues[0].get("suggestion", "") or "")
    # 无高危/禁限（方案整体健康）
    assert not any(s in ("high", "critical") for s in severities)


def test_demo_simulation_yields_real_score_and_losses(db):
    """富数据方案仿真：非零预计得分（≈15.0）+ 2 失分项 + 提升建议。"""
    info = demo_flywheel.build_flywheel_demo(db)
    tid = info["tenant_id"]

    class FakeOps:
        def create(self, db, tenant_id, tender_id, solution_id=None):
            return 1

        def run(self, db, tenant_id, job_id):
            return {"status": "completed", "job_id": job_id, "step_results": {}}

    fw = fw_service.TenderFlywheel(ops_loop=FakeOps())
    out = fw.run(db, tid, info["tender_id"])

    sim = sim_service.simulation_detail(db, out["simulation_id"])
    # Σ min(cur,max)×weight = 17×.3 + 18×.25 + 6×.15 + 5×.15 + 25×.15 = 15.0
    assert sim["expected_score"] == pytest.approx(15.0, abs=0.5)
    assert sim["score_range_min"] < sim["expected_score"] < sim["score_range_max"]
    loss = sim.get("loss_items") or []
    # 自主可控、售后服务两个低分评分项 → 2 失分项
    assert len(loss) == 2
    loss_names = " ".join(str(x.get("item", "")) for x in loss)
    assert "自主可控" in loss_names and "售后" in loss_names
    assert len(sim.get("improvements") or []) == 2
