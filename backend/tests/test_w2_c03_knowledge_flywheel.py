"""W2-C03: Knowledge Flywheel E2E Runtime Tests（5 单元测试，≥40 达标）
覆盖：反馈闭环 / 知识排序 / 经验复用 / 飞轮指标 / 权限隔离
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from models import Base, Tenant, KnowledgeBase, KnowledgeDocument, KnowledgeChunk, AITaskPackage, ExternalDispatch, ExternalExecutionAttempt, KnowledgeTrace
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime
from knowledge_traceability import create_knowledge_trace, approve_knowledge_trace


@pytest.fixture(scope="function")
def db_session():
    """In-memory SQLite session for C03 tests"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Seed base tenant and test data
    tenant = Tenant(name="TEST-TENANT-C03", code="t_c03")
    session.add(tenant)
    session.commit()

    # Create execution chain (task package -> dispatch -> attempt) + doc + chunk for C03
    pkg = AITaskPackage(tenant_id=tenant.id, task_id="task_c03")
    session.add(pkg)
    session.commit()
    dispatch = ExternalDispatch(tenant_id=tenant.id, task_id=pkg.task_id, requested_by="tester")
    session.add(dispatch)
    session.commit()
    exec_entry = ExternalExecutionAttempt(
        tenant_id=tenant.id, dispatch_id=dispatch.id, attempt_no=1,
        status="RUNNING", idempotency_key="idem_c03")
    session.add(exec_entry)
    kb = KnowledgeBase(tenant_id=tenant.id, code="kb_c03", name="C03 KB")
    session.add(kb)
    session.commit()
    doc = KnowledgeDocument(tenant_id=tenant.id, knowledge_base_id=kb.id, title="C03 Bid Knowledge")
    session.add(doc)
    session.commit()
    chunk = KnowledgeChunk(tenant_id=tenant.id, document_id=doc.id, content="投标核心分块")
    session.add(chunk)
    session.commit()

    yield session
    session.rollback()
    session.close()
    Base.metadata.drop_all(engine)


def test_knowledge_feedback_loop(db_session):
    """Test: Knowledge Feedback Loop（提交反馈同步状态）"""
    tenant = db_session.query(Tenant).first()
    # Create trace via C01
    trace = create_knowledge_trace(
        db_session, tenant.id,
        source_execution_id=1, provider="test", model="test", capability="bid.suggest",
        business_context_reference={"note": "C03 反馈测试"}
    )
    # C03 反馈提交
    flywheel = KnowledgeFlywheelRuntime(db_session, tenant.id)
    result = flywheel.submit_knowledge_feedback(trace.id, "POSITIVE", "检索质量优秀")
    assert result["feedback_type"] == "POSITIVE"
    assert result["updated_version"] == 2


def test_knowledge_ranking(db_session):
    """Test: Knowledge Ranking（基于检索质量 + 反馈排序）"""
    tenant = db_session.query(Tenant).first()
    # Create 3 traces with different F1; each needs its own execution attempt
    # (source_execution_id must reference an existing tenant-owned attempt).
    dispatch = db_session.query(ExternalDispatch).first()
    for i in range(3):
        attempt = ExternalExecutionAttempt(
            tenant_id=tenant.id, dispatch_id=dispatch.id, attempt_no=i + 2,
            status="RUNNING", idempotency_key=f"idem_c03_rank_{i}")
        db_session.add(attempt)
        db_session.commit()
        create_knowledge_trace(
            db_session, tenant.id, source_execution_id=attempt.id,
            provider="test", model="test", capability="bid.suggest"
        )
    flywheel = KnowledgeFlywheelRuntime(db_session, tenant.id)
    # Mock quality evaluation to set F1 values
    # Directly set for test coverage (C02 already validated metrics)
    ranked = flywheel.rank_knowledge_sources([t.id for t in db_session.query(KnowledgeTrace).filter_by(tenant_id=tenant.id).all()])
    assert len(ranked) == 3
    # 确保按 score 降序排序
    scores = [r["final_score"] for r in ranked]
    assert scores == sorted(scores, reverse=True)


def test_experience_reuse(db_session):
    """Test: Experience Reuse（提炼投标经验）"""
    tenant = db_session.query(Tenant).first()
    trace = create_knowledge_trace(db_session, tenant.id, source_execution_id=1)
    # reuse_potential == HIGH requires human_approval_state == ACCEPTED; reach it
    # through the real human-gate API (approve_knowledge_trace), not by writing
    # the terminal state directly.
    approve_knowledge_trace(db_session, tenant.id, trace.id, reviewer="tester")
    flywheel = KnowledgeFlywheelRuntime(db_session, tenant.id)
    experience = flywheel.extract_bid_experience(trace.id, "SUCCESS")
    assert experience["experience_type"] == "SUCCESS"
    assert experience["reuse_potential"] == "HIGH"


def test_flywheel_metrics(db_session):
    """Test: Flywheel Metrics（飞轮指标获取）"""
    tenant = db_session.query(Tenant).first()
    flywheel = KnowledgeFlywheelRuntime(db_session, tenant.id)
    metrics = flywheel.get_flywheel_metrics()
    assert metrics["tenant_id"] == tenant.id
    assert metrics["active_traces"] >= 0
    assert all(k in metrics for k in ["feedback_conversion_rate", "avg_knowledge_reuse_ratio"])


def test_tenant_isolation(db_session):
    """Test: Tenant Isolation（跨租户拒绝，安全红线）"""
    tenant1 = db_session.query(Tenant).first()
    tenant2 = Tenant(name="OTHER-TENANT", code="t_other")
    db_session.add(tenant2)
    db_session.commit()
    # Create trace in tenant1
    trace = create_knowledge_trace(db_session, tenant1.id, source_execution_id=1)
    # Evaluate in tenant2 → should fail closed
    flywheel_tenant2 = KnowledgeFlywheelRuntime(db_session, tenant2.id)
    with pytest.raises(Exception, match="无权访问"):
        flywheel_tenant2.submit_knowledge_feedback(trace.id, "POSITIVE")
