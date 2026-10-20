"""006C-R — Commander canonical 数据源适配器（commander_sources）专项测试。

重点：权威收敛与隔离语义（与 canonical_project.py §3/§5 一致）。
- 12 维度齐备；已接线维度读 canonical，未接线维度诚实 DEGRADED。
- 跨租户 / 跨项目隔离：他租户、他项目的数据绝不进入快照。
- 作用域诚实：AIJob 无项目外键 → 显式标注 scope=tenant，不伪装成项目级。
- 只读语义：provider 不写入、不改状态。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from commander.contracts import AccessContext, SourceAvailability
from commander_sources import build_source_providers
from database import Base
from models import (
    AIJob,
    BizProject,
    ScoreCard,
    Tender,
    TenderStrategy,
)


@pytest.fixture()
def db():
    # 测试隔离：内存 SQLite + StaticPool，绝不触碰真实库（引擎变量必须叫 tmp_engine 之外
    # 的场景不受限，此处为独立 fixture）。
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()
    engine.dispose()


def _ctx(tenant_id: int = 1, project_id: int = 1) -> AccessContext:
    return AccessContext(
        tenant_id=str(tenant_id),
        project_tenant_id=str(tenant_id),
        project_id=str(project_id),
        user_id="1",
        tenant_user_id="1",
        permissions=frozenset({"project.read"}),
    )


def _mk(db, tenant_id, project_id, with_tender=True):
    p = BizProject(tenant_id=tenant_id, name=f"P{project_id}", code=f"C{project_id}",
                   status="active")
    db.add(p)
    db.commit()
    db.refresh(p)
    if with_tender:
        t = Tender(tenant_id=tenant_id, biz_project_id=p.id, title="T", code="T1",
                   status="draft")
        db.add(t)
        db.commit()
    return p


def test_providers_cover_all_twelve_dimensions(db):
    p = _mk(db, 1, 1)
    providers = build_source_providers(db, 1, p.id)
    assert len(providers) == 12


def test_project_dimension_reads_canonical_biz_project(db):
    p = _mk(db, 1, 1)
    snap = build_source_providers(db, 1, p.id)["project"].provide(_ctx(), "1")
    assert snap.availability == SourceAvailability.AVAILABLE
    assert snap.payload["id"] == p.id
    assert snap.payload["name"] == p.name


def test_cross_tenant_project_not_visible(db):
    """他租户项目不得出现在本租户快照中（fail closed，不泄露存在性）。"""
    p = _mk(db, 1, 1)
    other = _mk(db, 2, 2)
    snap = build_source_providers(db, 1, p.id)["project"].provide(_ctx(), "1")
    assert snap.payload["id"] == p.id != other.id


def test_cross_project_tender_not_counted(db):
    """他项目的招标不得计入本项目维度（项目作用域收敛）。"""
    p1 = _mk(db, 1, 1)
    _mk(db, 1, 2)  # 同租户另一项目（自带一条招标）
    snap = build_source_providers(db, 1, p1.id)["tender_analysis"].provide(_ctx(), "1")
    assert snap.availability == SourceAvailability.AVAILABLE
    assert snap.payload["count"] == 1, snap.payload


def test_scoring_and_strategy_available_via_tender_chain(db):
    p = _mk(db, 1, 1)
    t = db.query(Tender).filter(Tender.biz_project_id == p.id).one()
    db.add(ScoreCard(tenant_id=1, tender_id=t.id, name="SC", status="draft"))
    db.add(TenderStrategy(tenant_id=1, tender_id=t.id, name="TS", status="approved"))
    db.commit()

    providers = build_source_providers(db, 1, p.id)
    sc = providers["scoring"].provide(_ctx(), "1")
    st = providers["strategy"].provide(_ctx(), "1")
    assert sc.availability == SourceAvailability.AVAILABLE and sc.payload["count"] == 1
    assert st.availability == SourceAvailability.AVAILABLE
    assert st.payload["approved_count"] == 1


def test_project_without_tender_is_empty_not_fabricated(db):
    """未关联招标 → EMPTY（未录入），绝不伪造 available 或计数 0 伪装成功。"""
    p = _mk(db, 1, 1, with_tender=False)
    for dim in ("tender_analysis", "scoring", "strategy", "pricing", "deadlines"):
        snap = build_source_providers(db, 1, p.id)[dim].provide(_ctx(), "1")
        assert snap.availability == SourceAvailability.EMPTY, (dim, snap)
        assert snap.reason == "project-not-linked-to-tender"


def test_ai_dimension_declares_tenant_scope(db):
    """AIJob 无项目外键 → 必须显式标注 scope=tenant，不伪装为项目级。"""
    p = _mk(db, 1, 1)
    db.add(AIJob(tenant_id=1, job_type="selection.match_assist", status="awaiting_review"))
    db.commit()
    snap = build_source_providers(db, 1, p.id)["ai_external_execution"].provide(_ctx(), "1")
    assert snap.availability == SourceAvailability.AVAILABLE
    assert snap.payload["scope"] == "tenant"
    assert snap.payload["count"] == 1
    assert snap.payload["by_status"] == {"awaiting_review": 1}


def test_not_wired_dimensions_stay_degraded_with_reason(db):
    """canonical 尚无持久化的维度必须保持降级并给出可解释原因。"""
    p = _mk(db, 1, 1)
    providers = build_source_providers(db, 1, p.id)
    for dim, reason in (
        ("workflow", "no-canonical-workflow-persistence"),
        ("milestones", "no-canonical-milestone-model"),
        ("results_readiness", "no-canonical-result-projection-for-project"),
    ):
        snap = providers[dim].provide(_ctx(), "1")
        assert snap.availability == SourceAvailability.DEGRADED, (dim, snap)
        assert snap.reason == reason
        assert snap.payload is None


def test_providers_are_read_only(db):
    """provider 只读：调用后不得产生任何写入（行数不变）。"""
    p = _mk(db, 1, 1)
    before = db.query(Tender).count()
    providers = build_source_providers(db, 1, p.id)
    for provider in providers.values():
        provider.provide(_ctx(), "1")
    assert db.query(Tender).count() == before
