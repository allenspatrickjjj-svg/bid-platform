"""Phase 8.1 legacy knowledge-source indexing acceptance tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rag as rag_service
import tenant as tenant_service
from auth import create_session, hash_password
from database import Base, get_db
from legacy_rag import (
    SOURCE_BID_DOCUMENT,
    SOURCE_PRODUCT,
    SOURCE_SCHEME_MODULE,
    sync_legacy_sources,
)
from models import (
    BidDocument,
    KnowledgeChunk,
    KnowledgeDocument,
    LegacyUserMembership,
    Product,
    ProductSpec,
    Project,
    SchemeModule,
    User,
)


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    session = Session()
    yield session
    session.close()
    tmp_engine.dispose()


def _seed_sources(db):
    t1 = tenant_service.create_tenant(db, "rag-t1", "RAG Tenant 1")
    t2 = tenant_service.create_tenant(db, "rag-t2", "RAG Tenant 2")
    p1 = Project(name="项目一", tenant_id=t1.id)
    p2 = Project(name="项目二", tenant_id=t2.id)
    db.add_all([p1, p2])
    db.commit()
    doc = BidDocument(
        project_id=p1.id,
        tenant_id=t1.id,
        filename="招标文件.txt",
        content="核心要求：支持国产化平台",
        parsed_json='{"deadline":"2026-10-01"}',
    )
    scheme = SchemeModule(
        project_id=p1.id, tenant_id=t1.id,
        name="总体技术方案", category="技术", progress=30,
    )
    product = Product(
        project_id=p1.id, tenant_id=t1.id,
        name="核心交换机", category="网络", brand="甲牌", model="X1",
    )
    other = Product(
        project_id=p2.id, tenant_id=t2.id,
        name="跨租户产品", category="保密", brand="乙牌", model="Y1",
    )
    db.add_all([doc, scheme, product, other])
    db.commit()
    db.add(ProductSpec(
        product_id=product.id,
        tenant_id=t1.id,
        spec_type="性能",
        spec_name="交换容量",
        requirement_value="≥ 2Tbps",
        our_value="2.4Tbps",
        match_status="满足",
    ))
    db.commit()
    return t1, t2, doc, scheme, product, other


def test_hash_embedding_is_stable_across_process_hash_seeds(tmp_path):
    code = "import json; from rag import HashEmbedding; print(json.dumps(HashEmbedding(32).embed(['稳定向量 abc'])[0]))"
    outputs = []
    for seed in ("1", "999"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = seed
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=os.path.dirname(rag_service.__file__),
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        outputs.append(json.loads(result.stdout))
    assert outputs[0] == outputs[1]


def test_add_document_rejects_cross_tenant_knowledge_base(db):
    t1 = tenant_service.create_tenant(db, "kb-t1", "Tenant 1")
    t2 = tenant_service.create_tenant(db, "kb-t2", "Tenant 2")
    kb = rag_service.create_knowledge_base(db, t1.id, "private-kb", "Private")
    with pytest.raises(rag_service.UnauthorizedKnowledgeAccessError):
        rag_service.add_document(db, kb.id, t2.id, "cross", "must not write")


def test_sync_is_tenant_safe_idempotent_and_updates_only_changed_source(db):
    t1, _t2, _bid_doc, scheme, product, other = _seed_sources(db)
    first = sync_legacy_sources(db, t1.id, chunk_size=80, overlap=10)
    assert first["sources_seen"] == 3
    assert first["created"] == 3
    assert first["updated"] == 0

    docs = db.query(KnowledgeDocument).filter_by(tenant_id=t1.id).all()
    assert {(doc.source_type, doc.source_id) for doc in docs} == {
        (SOURCE_BID_DOCUMENT, _bid_doc.id),
        (SOURCE_SCHEME_MODULE, scheme.id),
        (SOURCE_PRODUCT, product.id),
    }
    assert all(doc.content_hash for doc in docs)
    assert not any(doc.source_id == other.id and doc.source_type == SOURCE_PRODUCT
                   for doc in docs)
    chunks = db.query(KnowledgeChunk).filter_by(tenant_id=t1.id).all()
    assert chunks
    assert all(chunk.embedding and chunk.metadata_json for chunk in chunks)
    document_ids = {doc.id for doc in docs}
    chunk_ids = {chunk.id for chunk in chunks}

    second = sync_legacy_sources(db, t1.id, chunk_size=80, overlap=10)
    assert second["created"] == second["updated"] == second["deleted"] == 0
    assert second["unchanged"] == 3
    assert {doc.id for doc in db.query(KnowledgeDocument).filter_by(
        tenant_id=t1.id)} == document_ids
    assert {chunk.id for chunk in db.query(KnowledgeChunk).filter_by(
        tenant_id=t1.id)} == chunk_ids

    reconfigured = sync_legacy_sources(db, t1.id, chunk_size=40, overlap=5)
    assert reconfigured["updated"] == 3
    assert reconfigured["unchanged"] == 0

    product.brand = "新品牌"
    db.commit()
    changed = sync_legacy_sources(db, t1.id, chunk_size=40, overlap=5)
    assert changed["updated"] == 1
    assert changed["unchanged"] == 2
    product_doc = db.query(KnowledgeDocument).filter_by(
        tenant_id=t1.id, source_type=SOURCE_PRODUCT, source_id=product.id).one()
    assert any("新品牌" in chunk.content for chunk in product_doc.chunks)

    db.delete(scheme)
    db.commit()
    pruned = sync_legacy_sources(db, t1.id, chunk_size=40, overlap=5)
    assert pruned["deleted"] == 1
    assert db.query(KnowledgeDocument).filter_by(
        tenant_id=t1.id,
        source_type=SOURCE_SCHEME_MODULE,
        source_id=scheme.id,
    ).count() == 0


def test_sync_endpoint_uses_authenticated_membership_scope(db):
    t1, t2, _doc, _scheme, _product, _other = _seed_sources(db)
    user = User(username="rag-admin", password_hash=hash_password("password"), role="admin")
    db.add_all([user, LegacyUserMembership(user=user, tenant_id=t1.id, role_code="member")])
    db.commit()
    token = create_session(db, user.id)
    app_main.app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app_main.app)
        headers = {"Authorization": f"Bearer {token}"}
        response = client.post("/api/knowledge/rag/sync", headers=headers, json={})
        assert response.status_code == 200, response.text
        assert response.json()["tenant_id"] == t1.id
        assert response.json()["sources_seen"] == 3

        denied = client.post(
            "/api/knowledge/rag/sync",
            headers={**headers, "X-Tenant-ID": str(t2.id)},
            json={},
        )
        assert denied.status_code == 404
        assert db.query(KnowledgeDocument).filter_by(tenant_id=t2.id).count() == 0
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)
