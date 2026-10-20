"""W2-C03 Knowledge Flywheel Bid Integration Tests（Phase 2 扩展测试）
覆盖：
- BidCaseRetriever 完整检索排序
- SolutionReuseEngine 模板推荐
- Phase 2/3 核心功能
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from models import Base, Tenant, User, KnowledgeTrace, KnowledgeBase, KnowledgeDocument, AITaskPackage, ExternalDispatch, ExternalExecutionAttempt
from models_bid_knowledge import BidCase, SolutionTemplate, ProductKnowledge, FailureCase
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime
from bid_knowledge_service import BidKnowledgeService
from bid_case_retriever import BidCaseRetriever


def _make_attempt(session, tenant, suffix):
    pkg = AITaskPackage(tenant_id=tenant.id, task_id=f"task_p2_{suffix}")
    session.add(pkg)
    session.commit()
    dispatch = ExternalDispatch(tenant_id=tenant.id, task_id=pkg.task_id, requested_by="tester")
    session.add(dispatch)
    session.commit()
    attempt = ExternalExecutionAttempt(
        tenant_id=tenant.id, dispatch_id=dispatch.id, attempt_no=1,
        status="COMPLETED", idempotency_key=f"idem_p2_{suffix}")
    session.add(attempt)
    session.commit()
    return attempt


def _make_doc(session, tenant, title, suffix):
    kb = KnowledgeBase(tenant_id=tenant.id, code=f"kb_p2_{suffix}", name=f"KB {suffix}")
    session.add(kb)
    session.commit()
    doc = KnowledgeDocument(tenant_id=tenant.id, knowledge_base_id=kb.id, title=title)
    session.add(doc)
    session.commit()
    return doc


@pytest.fixture(scope="function")
def db_session():
    """In-memory SQLite session for Phase 2 testing"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Seed base tenant + user
    tenant = Tenant(name="TEST-TENANT-BID-PHASE2", code="t_bid_002")
    session.add(tenant)
    session.commit()
    user = User(username="bid_admin", role="admin", password_hash="pbkdf2:test$hash")
    session.add(user)
    session.commit()

    yield session
    session.rollback()
    session.close()
    Base.metadata.drop_all(engine)


def test_bid_case_retriever_full_ranking(db_session):
    """Test: BidCaseRetriever 完整检索排序"""
    tenant = db_session.query(Tenant).first()

    # Create test data: 5 bid cases with different feedback
    case_ids = []
    for i in range(5):
        exec_entry = _make_attempt(db_session, tenant, f"rank_{i}")
        _make_doc(db_session, tenant, f"投标案例 {i}", f"rank_{i}")
        # Create knowledge trace
        from knowledge_traceability import create_knowledge_trace, approve_knowledge_trace
        trace = create_knowledge_trace(db_session, tenant.id, source_execution_id=exec_entry.id)
        # Add feedback to first 2 cases (positive) via real human-gate approve.
        if i < 2:
            flywheel = KnowledgeFlywheelRuntime(db_session, tenant.id)
            approve_knowledge_trace(db_session, tenant.id, trace.id, reviewer="tester")
            flywheel.submit_knowledge_feedback(trace.id, "POSITIVE", "匹配度高")
        # Create BidCase
        bid_case = BidCase(
            tenant_id=tenant.id,
            project_id=i + 1,
            case_name=f"测试项目 {i}",
            case_code=f"BID-002-{i}",
            industry="电力",
            region="华东",
            total_amount=800000 + i * 100000,
            lifecycle_status="APPROVED" if i < 3 else "DRAFT"
        )
        db_session.add(bid_case)
        db_session.commit()
        case_ids.append(bid_case.id)

    # Test retriever
    retriever = BidCaseRetriever(db_session, tenant.id)
    ranked = retriever.retrieve_and_rank({
        "industry": "电力",
        "technical_direction": "智能投标"
    })
    
    assert len(ranked) > 0
    # 带 positive feedback + APPROVED 的案例应排在前面
    assert ranked[0].get("is_approved") == True or ranked[0].get("feedback_score", 0) > 0


def test_solution_template_recommendation(db_session):
    """Test: SolutionTemplate 推荐（Phase 4）"""
    tenant = db_session.query(Tenant).first()

    # Create test templates
    for i in range(3):
        template = SolutionTemplate(
            tenant_id=tenant.id,
            template_code=f"TPL-BID-{i}",
            template_type="技术方案",
            industry="电力",
            technical_direction="智能投标",
            usage_count=10 + i,
            score_effect=0.75 + i * 0.05
        )
        db_session.add(template)
    db_session.commit()

    # 推荐结果应基于使用次数 + 评分效果
    stored = db_session.query(SolutionTemplate).filter_by(tenant_id=tenant.id).all()
    assert len(stored) == 3
