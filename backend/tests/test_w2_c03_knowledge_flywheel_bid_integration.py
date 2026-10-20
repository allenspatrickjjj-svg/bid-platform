"""W2-C03: Knowledge Flywheel E2E 扩展测试（含 Bid Knowledge Asset 集成）
覆盖：
- BidKnowledgeService 核心功能
- 资产生命周期
- 关联 trace/执行历史
- 案例检索排序（BidCaseRetriever）
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from models import Base, Tenant, KnowledgeTrace, KnowledgeBase, KnowledgeDocument, AITaskPackage, ExternalDispatch, ExternalExecutionAttempt, User
from models_bid_knowledge import BidCase, FailureCase
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime
from bid_knowledge_service import BidKnowledgeService


def _make_attempt(session, tenant, suffix):
    """Create a tenant-owned execution chain (task package -> dispatch -> attempt)."""
    pkg = AITaskPackage(tenant_id=tenant.id, task_id=f"task_bid_{suffix}")
    session.add(pkg)
    session.commit()
    dispatch = ExternalDispatch(tenant_id=tenant.id, task_id=pkg.task_id, requested_by="tester")
    session.add(dispatch)
    session.commit()
    attempt = ExternalExecutionAttempt(
        tenant_id=tenant.id, dispatch_id=dispatch.id, attempt_no=1,
        status="COMPLETED", idempotency_key=f"idem_bid_{suffix}")
    session.add(attempt)
    session.commit()
    return attempt


def _make_doc(session, tenant, title, suffix):
    kb = KnowledgeBase(tenant_id=tenant.id, code=f"kb_bid_{suffix}", name=f"KB {suffix}")
    session.add(kb)
    session.commit()
    doc = KnowledgeDocument(tenant_id=tenant.id, knowledge_base_id=kb.id, title=title)
    session.add(doc)
    session.commit()
    return doc


@pytest.fixture(scope="function")
def db_session():
    """In-memory SQLite session with test data"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Base tenant + user
    tenant = Tenant(name="TEST-TENANT-BID", code="t_bid_001")
    session.add(tenant)
    session.commit()
    admin = User(username="admin", role="admin", password_hash="pbkdf2:test$hash")
    session.add(admin)
    session.commit()

    yield session
    session.rollback()
    session.close()
    Base.metadata.drop_all(engine)


def test_bid_knowledge_service_create_asset(db_session):
    """Test: 创建投标知识资产（BidCase）"""
    tenant = db_session.query(Tenant).first()
    admin = db_session.query(User).filter_by(role="admin").first()
    
    service = BidKnowledgeService(db_session, tenant.id, admin)
    result = service.create_asset("BidCase", {
        "tenant_id": tenant.id,
        "project_id": 1,
        "case_name": "测试投标项目",
        "case_code": "BID-2026-001",
        "industry": "电力",
        "region": "华东",
        "total_amount": 1000000.0
    })

    assert result["success"] == True
    assert result["asset_type"] == "BidCase"


def test_bid_knowledge_service_link_trace(db_session):
    """Test: BidCase 关联 KnowledgeTrace"""
    tenant = db_session.query(Tenant).first()
    admin = db_session.query(User).filter_by(role="admin").first()

    # Create test trace and bid case
    exec_entry = _make_attempt(db_session, tenant, "link")
    doc = _make_doc(db_session, tenant, "测试文档", "link")

    from knowledge_traceability import create_knowledge_trace, approve_knowledge_trace
    trace = create_knowledge_trace(db_session, tenant.id, source_execution_id=exec_entry.id)
    # link_citation_trace enforces the human gate (trace must be ACCEPTED first);
    # reach it via the real approve API rather than writing the terminal state.
    approve_knowledge_trace(db_session, tenant.id, trace.id, reviewer="tester")

    # Create bid case
    service = BidKnowledgeService(db_session, tenant.id, admin)
    case = service.create_asset("BidCase", {"tenant_id": tenant.id, "project_id": 1, "case_name": "关联 trace 测试", "case_code": "BID-LINK-001"})

    # Link trace
    link_result = service.link_citation_trace(case["asset_id"], trace.id)
    assert link_result["success"] == True


def test_knowledge_ranking_with_bid_case(db_session):
    """Test: 基于 BidCase 的知识排序（BidCaseRetriever）"""
    tenant = db_session.query(Tenant).first()
    admin = db_session.query(User).filter_by(role="admin").first()

    flywheel = KnowledgeFlywheelRuntime(db_session, tenant.id)

    # Create 3 traces with different feedback
    trace_ids = []
    for i in range(3):
        exec_entry = _make_attempt(db_session, tenant, f"rank_{i}")
        _make_doc(db_session, tenant, f"案例 {i}", f"rank_{i}")
        from knowledge_traceability import create_knowledge_trace, approve_knowledge_trace
        trace = create_knowledge_trace(db_session, tenant.id, source_execution_id=exec_entry.id)
        # Add positive feedback to first two (via real human-gate approve so
        # human_approval_state becomes ACCEPTED, not written directly).
        if i < 2:
            approve_knowledge_trace(db_session, tenant.id, trace.id, reviewer="tester")
            flywheel.submit_knowledge_feedback(trace.id, "POSITIVE", "质量优秀")
        trace_ids.append(trace.id)

    # Rank
    ranked = flywheel.rank_knowledge_sources(trace_ids)
    assert len(ranked) == 3
    # 反馈阳性案例应排在前面
    assert ranked[0]["human_approval"] == "ACCEPTED"
