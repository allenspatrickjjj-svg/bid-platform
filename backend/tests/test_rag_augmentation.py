"""Phase 8.3 authorized retrieval integration for parsing and generation."""
from __future__ import annotations

import json
import re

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
from rag_augmentation import (
    CitationSource,
    RagAugmentation,
    parse_allowed_document_ids,
    retrieve_authorized_context,
    validate_generated_citations,
)
from routers import ai as ai_router
from routers import biddoc as biddoc_router


class FakeAIService:
    def __init__(self):
        self.calls = []

    def is_available(self, capability):
        return True

    def generate_with_fallback(self, capability, **kwargs):
        self.calls.append((capability, kwargs))
        match = re.search(r"chunk #(\d+)", kwargs["user_prompt"])
        valid = int(match.group(1)) if match else 999998
        if capability == "bid_doc_parse":
            return {
                "project_info": {"project_name": "测试招标"},
                "score_items": [],
                "abolishments": [],
                "risks": [],
                "tasks": [],
                "reference_summary": (
                    f"术语参考 [cite:{valid}]，伪造来源 [cite:999999]"
                ),
            }
        return {
            "title": "增强方案",
            "outline": ["一、方案"],
            "content": f"已使用授权知识生成 [cite:{valid}]，伪造 [cite:999999]",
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


def test_knowledge_source_picker_endpoint_is_tenant_scoped(client):
    http, _db, _fake, _tenant, _project, allowed, denied, cross, headers = client
    response = http.get("/api/ai/knowledge-sources", headers=headers)
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert ids == {allowed.id, denied.id}
    assert cross.id not in ids


def test_citation_validator_keeps_retrieved_chunks_and_indexes_each_occurrence():
    rag = RagAugmentation(
        text="context",
        allowed_document_ids=(7,),
        document_ids=(7,),
        chunk_ids=(11,),
        sources=(CitationSource(7, 11, "授权标题", "授权片段正文"),),
    )
    raw = {"content": "甲 [cite:11] 乙 [cite:999]", "items": ["丙 [cite:11]"]}
    result = validate_generated_citations(raw, rag)

    assert result.content == {"content": "甲 [cite:11] 乙 ", "items": ["丙 [cite:11]"]}
    assert [item["field_path"] for item in result.citations] == [
        "$.content", "$.items[0]"]
    assert result.citations[0] == {
        "document_id": 7,
        "chunk_id": 11,
        "title": "授权标题",
        "excerpt": "授权片段正文",
        "field_path": "$.content",
        "start": 2,
        "end": 11,
    }


def test_citation_validator_removes_all_cites_when_retrieval_is_empty():
    result = validate_generated_citations(
        {"content": "无来源 [cite:1] / [cite:not-an-id]"},
        RagAugmentation("", (), (), ()),
    )
    assert result.content["content"] == "无来源  / "
    assert result.citations == ()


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
    assert payload["content"].count(f"[cite:{payload['rag']['chunk_ids'][0]}]") == 1
    assert "[cite:999999]" not in payload["content"]
    assert payload["citations"][0]["document_id"] == allowed.id
    assert payload["citations"][0]["field_path"] == "$.content"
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
    assert response.json()["citations"] == []
    assert "[cite:" not in response.json()["content"]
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
    payload = response.json()
    assert payload["reference_summary"].endswith(
        f"[cite:{payload['rag']['chunk_ids'][0]}]，伪造来源 ")
    assert payload["citations"][0]["field_path"] == "$.reference_summary"
    assert payload["citations"][0]["document_id"] == allowed.id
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
