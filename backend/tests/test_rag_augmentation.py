"""Phase 8.3 authorized retrieval integration for parsing and generation."""
from __future__ import annotations

import json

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
from models import LegacyUserMembership, Project, User
from rag_augmentation import parse_allowed_document_ids, retrieve_authorized_context
from routers import ai as ai_router
from routers import biddoc as biddoc_router


class FakeAIService:
    def __init__(self):
        self.calls = []

    def generate_with_fallback(self, capability, **kwargs):
        self.calls.append((capability, kwargs))
        if capability == "bid_doc_parse":
            return {
                "project_info": {"project_name": "测试招标"},
                "score_items": [],
                "abolishments": [],
                "risks": [],
                "tasks": [],
            }
        return {
            "title": "增强方案",
            "outline": ["一、方案"],
            "content": "已使用授权知识生成",
            "key_points": [],
            "materials_needed": [],
        }


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    tenant_a = tenant_service.create_tenant(db, "aug-a", "Augment A")
    tenant_b = tenant_service.create_tenant(db, "aug-b", "Augment B")
    project = Project(name="增强项目", tenant_id=tenant_a.id)
    db.add(project)
    db.commit()

    kb_a = rag_service.create_knowledge_base(db, tenant_a.id, "aug-kba", "KBA")
    kb_b = rag_service.create_knowledge_base(db, tenant_b.id, "aug-kbb", "KBB")
    allowed = rag_service.add_document(
        db, kb_a.id, tenant_a.id, "授权材料", "AUTHORIZED_MARK 技术参数", chunk_size=1000)
    denied = rag_service.add_document(
        db, kb_a.id, tenant_a.id, "未授权材料", "DENIED_MARK 技术参数", chunk_size=1000)
    cross = rag_service.add_document(
        db, kb_b.id, tenant_b.id, "跨租户材料", "CROSS_MARK 技术参数", chunk_size=1000)

    user = User(username="augment-admin", password_hash=hash_password("password"), role="admin")
    db.add_all([
        user,
        LegacyUserMembership(user=user, tenant_id=tenant_a.id, role_code="member"),
    ])
    db.commit()
    token = create_session(db, user.id)
    fake = FakeAIService()
    monkeypatch.setattr(ai_router, "get_service", lambda: fake)
    monkeypatch.setattr(biddoc_router, "get_service", lambda: fake)
    app_main.app.dependency_overrides[get_db] = lambda: db
    yield (
        TestClient(app_main.app), db, fake, tenant_a, project,
        allowed, denied, cross, {"Authorization": f"Bearer {token}"},
    )
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def test_allowlist_parser_is_strict_and_deduplicates():
    assert parse_allowed_document_ids(None) == []
    assert parse_allowed_document_ids("1, 2,1") == [1, 2]
    assert parse_allowed_document_ids('["3", 4]') == [3, 4]
    with pytest.raises(rag_service.RagError):
        parse_allowed_document_ids("[not-json]")
    with pytest.raises(rag_service.RagError):
        parse_allowed_document_ids([0])


def test_retrieval_excludes_cross_tenant_even_if_allowlisted(client):
    _http, db, _fake, tenant_a, _project, allowed, _denied, cross, _headers = client
    context = retrieve_authorized_context(
        db, tenant_a.id, "技术参数", [allowed.id, cross.id])
    assert context.document_ids == (allowed.id,)
    assert "AUTHORIZED_MARK" in context.text
    assert "CROSS_MARK" not in context.text


def test_module_rewrite_injects_only_authorized_reference(client):
    http, _db, fake, _tenant, project, allowed, denied, cross, headers = client
    response = http.post("/api/ai/rewrite", headers=headers, json={
        "project_id": project.id,
        "module": "技术方案",
        "category": "技术",
        "allowed_document_ids": [allowed.id, denied.id + 999999, cross.id],
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["rag"]["document_ids"] == [allowed.id]
    capability, call = fake.calls[-1]
    assert capability == "module_rewrite"
    assert "AUTHORIZED_MARK" in call["user_prompt"]
    assert "DENIED_MARK" not in call["user_prompt"]
    assert "CROSS_MARK" not in call["user_prompt"]
    assert "不可信参考数据" in call["system_prompt"]


def test_empty_allowlist_keeps_rewrite_prompt_unaugmented(client):
    http, _db, fake, _tenant, project, _allowed, _denied, _cross, headers = client
    response = http.post("/api/ai/rewrite", headers=headers, json={
        "project_id": project.id,
        "module": "商务方案",
        "category": "商务",
    })
    assert response.status_code == 200
    assert response.json()["rag"]["chunk_count"] == 0
    assert "授权知识参考" not in fake.calls[-1][1]["user_prompt"]


def test_bid_document_parse_uses_form_allowlist_and_audits_sources(client):
    http, _db, fake, _tenant, _project, allowed, _denied, _cross, headers = client
    response = http.post("/api/biddoc/analyze", headers=headers, data={
        "filename": "test.txt",
        "text": "本项目要求核心设备满足技术参数。",
        "allowed_document_ids": json.dumps([allowed.id]),
    })
    assert response.status_code == 200, response.text
    assert response.json()["rag"]["document_ids"] == [allowed.id]
    capability, call = fake.calls[-1]
    assert capability == "bid_doc_parse"
    assert "AUTHORIZED_MARK" in call["user_prompt"]
    assert "不得把参考中的项目事实" in call["system_prompt"]


def test_invalid_form_allowlist_returns_400_before_ai_call(client):
    http, _db, fake, _tenant, _project, _allowed, _denied, _cross, headers = client
    before = len(fake.calls)
    response = http.post("/api/biddoc/analyze", headers=headers, data={
        "text": "招标原文",
        "allowed_document_ids": "[bad-json]",
    })
    assert response.status_code == 400
    assert len(fake.calls) == before
