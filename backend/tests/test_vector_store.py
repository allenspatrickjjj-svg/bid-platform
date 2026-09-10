"""Phase 8.2 vector-store selection and authorization boundary tests."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import rag as rag_service
import tenant as tenant_service
from config import reload_settings
from database import Base
from vector_store import (
    JsonExactVectorStore,
    VectorBackendUnavailableError,
    VectorStore,
    get_vector_store,
)


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    session = Session()
    yield session
    session.close()
    tmp_engine.dispose()


def test_default_backend_is_explicit_json_exact(monkeypatch):
    monkeypatch.delenv("RAG_VECTOR_BACKEND", raising=False)
    reload_settings()
    store = get_vector_store()
    assert isinstance(store, JsonExactVectorStore)
    assert isinstance(store, VectorStore)


def test_environment_selects_backend_and_unknown_fails_closed(monkeypatch):
    monkeypatch.setenv("RAG_VECTOR_BACKEND", "json_exact")
    reload_settings()
    assert isinstance(get_vector_store(), JsonExactVectorStore)

    monkeypatch.setenv("RAG_VECTOR_BACKEND", "sqlite_vec")
    reload_settings()
    with pytest.raises(VectorBackendUnavailableError, match="不可用"):
        get_vector_store()


def test_exact_backend_filters_tenant_and_allowlist_before_scoring(db):
    tenant_a = tenant_service.create_tenant(db, "vec-a", "Vector A")
    tenant_b = tenant_service.create_tenant(db, "vec-b", "Vector B")
    kb_a = rag_service.create_knowledge_base(db, tenant_a.id, "vec-kba", "A")
    kb_b = rag_service.create_knowledge_base(db, tenant_b.id, "vec-kbb", "B")
    allowed = rag_service.add_document(
        db, kb_a.id, tenant_a.id, "allowed", "MATCH MATCH alpha", chunk_size=1000)
    denied = rag_service.add_document(
        db, kb_a.id, tenant_a.id, "denied", "MATCH MATCH MATCH beta", chunk_size=1000)
    cross = rag_service.add_document(
        db, kb_b.id, tenant_b.id, "cross", "MATCH MATCH MATCH gamma", chunk_size=1000)

    results = rag_service.search_knowledge(
        db,
        tenant_a.id,
        "MATCH",
        [allowed.id, cross.id],
        vector_store=JsonExactVectorStore(),
    )
    assert results
    assert {result["document_id"] for result in results} == {allowed.id}
    assert denied.id not in {result["document_id"] for result in results}
    assert cross.id not in {result["document_id"] for result in results}


def test_injected_store_preserves_rag_abstraction(db):
    tenant = tenant_service.create_tenant(db, "vec-injected", "Injected")
    kb = rag_service.create_knowledge_base(db, tenant.id, "vec-injected-kb", "KB")
    doc = rag_service.add_document(db, kb.id, tenant.id, "doc", "hello", chunk_size=1000)

    class RecordingStore(VectorStore):
        def __init__(self):
            self.allowed = None

        def search(self, db, tenant_id, query_vector, allowed_document_ids,
                   *, kb_ids=None, top_k=5, min_score=0.0):
            self.allowed = list(allowed_document_ids)
            return []

    store = RecordingStore()
    assert rag_service.search_knowledge(
        db, tenant.id, "hello", [doc.id], vector_store=store) == []
    assert store.allowed == [doc.id]
