"""W2-C02: Knowledge Quality Evaluation Runtime (Citation Traceability & RAG Retrieval) Tests
Charter: RAG retrieval enhancement + citation traceability (use existing canonical authority, no second knowledge authority)
Test coverage: 1. Citation trace retrieval 2. Chunk tenancy fail-closed 3. Retrieval quality evaluation interface 4. Reference consistency
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.models import Base, Tenant, KnowledgeDocument, KnowledgeChunk, external_execution_attempts, KnowledgeTrace
from backend.knowledge_quality_evaluation import KnowledgeQualityEvaluation
from backend.knowledge_traceability import create_knowledge_trace

@pytest.fixture(scope="function")
def db_session():
    """In-memory SQLite session for C02 tests"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Seed base tenant and execution to avoid cross-tenant issues
    tenant = Tenant(name="TEST-TENANT-C02", code="t_c02")
    session.add(tenant)
    session.commit()
    yield session
    session.rollback()
    session.close()
    Base.metadata.drop_all(engine)

def test_citation_trace_retrieval(db_session):
    """Test core: retrieve citation trace from KnowledgeTrace entry"""
    tenant = db_session.query(Tenant).first()
    
    # Create mock execution and knowledge document + chunk (canonical, not created new)
    exec_entry = external_execution_attempts(tenant_id=tenant.id, status="RUNNING")
    db_session.add(exec_entry)
    doc = KnowledgeDocument(tenant_id=tenant.id, title="C02 Citation Doc", content="Test citation")
    db_session.add(doc)
    db_session.commit()

    # Create KnowledgeTrace (C01 base) linked to doc/execution
    trace = create_knowledge_trace(
        db_session, tenant.id,
        source_execution_id=exec_entry.id,
        provider="test",
        model="test-model",
        capability="rag.suggest",
        knowledge_document_id=doc.id,
        business_context_reference="C02 Test Citation"
    )

    # C02: Use KnowledgeQualityEvaluation to retrieve citation trace
    evaluator = KnowledgeQualityEvaluation(db_session, tenant.id)
    citation = evaluator.get_citation_trace(trace.id)
    
    assert citation is not None
    assert citation["source_execution_id"] == exec_entry.id
    assert citation["knowledge_document_id"] == doc.id
    assert citation["document_title"] == doc.title
    assert citation["human_approval_state"] == "PENDING"

def test_citation_trace_not_found_fail_closed(db_session):
    """Fail closed: citation trace for non-existent/non-owned trace returns None immediately"""
    tenant = db_session.query(Tenant).first()
    evaluator = KnowledgeQualityEvaluation(db_session, tenant.id)
    
    # Non-existent trace_id in tenant
    citation = evaluator.get_citation_trace(999999)
    assert citation is None

def test_chunk_tenancy_fail_closed(db_session):
    """Critical RAG security: cross-tenant chunk reference must be rejected (fail closed)"""
    tenant1 = db_session.query(Tenant).first()
    tenant2 = Tenant(name="OTHER-TENANT", code="t_other")
    db_session.add(tenant2)
    db_session.commit()

    # Create a chunk in tenant1 only
    doc1 = KnowledgeDocument(tenant_id=tenant1.id, title="Tenant1 Doc")
    db_session.add(doc1)
    db_session.commit()
    chunk = KnowledgeChunk(tenant_id=tenant1.id, knowledge_document_id=doc1.id, content="Tenant1 chunk")
    db_session.add(chunk)
    db_session.commit()

    # Attempt evaluation from tenant2 referencing chunk from tenant1 → should fail
    evaluator_tenant2 = KnowledgeQualityEvaluation(db_session, tenant2.id)
    with pytest.raises(Exception, match="Chunk.*not found in tenant"):
        evaluator_tenant2.evaluate_retrieval_quality(999, [chunk.id])

def test_retrieval_quality_evaluation_interface(db_session):
    """C02 API contract: retrieval quality evaluation returns standard metadata (with quality metrics)"""
    tenant = db_session.query(Tenant).first()
    evaluator = KnowledgeQualityEvaluation(db_session, tenant.id)
    
    result = evaluator.evaluate_retrieval_quality(source_execution_id=123, retrieved_chunk_ids=[1,2,3])
    assert result["source_execution_id"] == 123
    assert result["retrieved_chunk_count"] == 3
    assert result["precision"] == 0.0
    assert result["recall"] == 0.0
    assert result["f1_score"] == 0.0
    assert result["evaluation_status"] == "pending"

def test_retrieval_quality_metrics_calculation(db_session):
    """C02 core: retrieval quality metrics (precision/recall/f1) calculation"""
    tenant = db_session.query(Tenant).first()
    
    # Create test chunks
    doc = KnowledgeDocument(tenant_id=tenant.id, title="Test Doc")
    db_session.add(doc)
    db_session.commit()
    chunk1 = KnowledgeChunk(tenant_id=tenant.id, knowledge_document_id=doc.id, content="Chunk 1")
    chunk2 = KnowledgeChunk(tenant_id=tenant.id, knowledge_document_id=doc.id, content="Chunk 2")
    chunk3 = KnowledgeChunk(tenant_id=tenant.id, knowledge_document_id=doc.id, content="Chunk 3")
    chunk4 = KnowledgeChunk(tenant_id=tenant.id, knowledge_document_id=doc.id, content="Chunk 4")
    db_session.add_all([chunk1,chunk2,chunk3,chunk4])
    db_session.commit()
    
    evaluator = KnowledgeQualityEvaluation(db_session, tenant.id)
    
    # Partial retrieval, partial expected → precision/recall/f1
    result = evaluator.evaluate_retrieval_quality(
        source_execution_id=456,
        retrieved_chunk_ids=[chunk1.id, chunk2.id, chunk3.id],
        expected_chunk_ids=[chunk2.id, chunk3.id, chunk4.id]
    )
    assert result["retrieved_chunk_count"] == 3
    assert result["expected_chunk_count"] == 3
    assert result["intersection_count"] == 2
    assert result["precision"] == (2/3)
    assert result["recall"] == (2/3)
    assert abs(result["f1_score"] - 0.6667) < 0.0001
    assert result["evaluation_status"] == "completed"
