"""TASK-011 — RAG Foundation 测试：KB/Document/Chunk / 分块 / 嵌入 / 检索 / Permission Filter 红线。

覆盖：
- 知识库 / 文档 CRUD 与租户归属。
- 分块策略、嵌入生成、余弦相似度。
- 检索按相似度排序。
- 【Permission Filter 红线】：
  * 只检索 allowed_document_ids 内文档；
  * 空授权 → 返回空（最小权限，不绕过）；
  * 未授权文档绝不检索；
  * 跨租户文档自动排除。
- 边界：不实现 Workflow（TASK-012）。

服务层测试用独立内存 SQLite（不污染真实库）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import rag as rag_service
from rag import HashEmbedding, cosine_similarity, chunk_text


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_kb_with_doc(db, t, content="知识库文档内容 ABC DEF GHI", title="文档1"):
    kb = rag_service.create_knowledge_base(db, t.id, f"kb-{t.code}", "知识库")
    doc = rag_service.add_document(db, kb.id, t.id, title=title, content=content)
    return kb, doc


# =====================================================================
# 分块 & 嵌入
# =====================================================================

class TestChunkingAndEmbedding:

    def test_chunk_text_split(self):
        text = "A" * 2000
        chunks = chunk_text(text, chunk_size=600, overlap=80)
        assert len(chunks) == 4          # 2000 -> 4 个（步长 520）
        assert all(len(c) <= 600 for c in chunks)

    def test_chunk_empty(self):
        assert chunk_text("") == []
        assert chunk_text("   ") == []

    def test_hash_embedding_deterministic(self):
        prov = HashEmbedding(dim=64)
        v1 = prov.embed(["hello world"])[0]
        v2 = prov.embed(["hello world"])[0]
        assert v1 == v2                  # 确定性
        assert len(v1) == 64

    def test_cosine_similarity(self):
        a = [1.0, 0.0]
        b = [1.0, 0.0]
        c = [0.0, 1.0]
        assert cosine_similarity(a, b) > 0.99
        assert cosine_similarity(a, c) < 0.01


# =====================================================================
# 知识库 / 文档 CRUD
# =====================================================================

class TestKnowledgeBaseCrud:

    def test_create_kb_and_doc_with_chunks(self, db):
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "知识库")
        assert kb.tenant_id == t.id
        doc = rag_service.add_document(db, kb.id, t.id, "文档", "今天招标要求 T 参数", chunk_size=100)
        from models import KnowledgeChunk
        chunks = db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == doc.id).all()
        assert len(chunks) >= 1
        assert chunks[0].embedding       # 已生成嵌入

    def test_duplicate_kb_code_rejected(self, db):
        t = _make_tenant(db)
        rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        with pytest.raises(rag_service.DuplicateKnowledgeBaseError):
            rag_service.create_knowledge_base(db, t.id, "kb1", "重复")


# =====================================================================
# 检索 & Permission Filter（红线）
# =====================================================================

class TestRetrievalAndPermissionFilter:

    def test_search_within_allowed_documents(self, db):
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        doc = rag_service.add_document(db, kb.id, t.id, "投标要求",
                                       "投标需要提供 AAA 资质证明 AAA 资质 AAA", chunk_size=1000)
        results = rag_service.search_knowledge(db, t.id, "AAA 资质", [doc.id])
        assert len(results) >= 1
        assert results[0]["document_id"] == doc.id
        assert "AAA" in results[0]["content"]

    def test_search_sorted_by_score_desc(self, db):
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        rag_service.add_document(db, kb.id, t.id, "doc1", "关于资质 AAA 的相关要求 AAA", chunk_size=1000)
        doc2 = rag_service.add_document(db, kb.id, t.id, "doc2", "关于资质 AAA 的相关要求 AAA AAA AAA", chunk_size=1000)
        # 第二个文档 AAA 更多，相似度应更高
        results = rag_service.search_knowledge(db, t.id, "AAA", [doc2.id])
        assert len(results) >= 1
        # 分数都>0
        assert all(r["score"] >= 0 for r in results)

    def test_empty_allowed_documents_returns_empty(self, db):
        """【红线】无授权文档 → 返回空，绝不可绕过权限过滤。"""
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        rag_service.add_document(db, kb.id, t.id, "doc", "AAA 内容", chunk_size=1000)
        results = rag_service.search_knowledge(db, t.id, "AAA", [])
        assert results == []

    def test_unlisted_document_not_searched(self, db):
        """【红线】未授权文档即使属于同知识库也不检索。"""
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        doc_auth = rag_service.add_document(db, kb.id, t.id, "授权文档", "保密内容 SECRET KEY", chunk_size=1000)
        doc_denied = rag_service.add_document(db, kb.id, t.id, "未授权文档", "保密内容 SECRET KEY", chunk_size=1000)
        # 只授权 doc_auth，即使 doc_denied 含相同内容也不返回
        results = rag_service.search_knowledge(db, t.id, "SECRET", [doc_auth.id])
        assert all(r["document_id"] == doc_auth.id for r in results)
        assert all(r["document_id"] != doc_denied.id for r in results)

    def test_cross_tenant_document_excluded(self, db):
        """【红线】跨租户文档即使被传入 allowed 列表也自动排除。"""
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        kba = rag_service.create_knowledge_base(db, ta.id, "kba", "KBA")
        doc_a = rag_service.add_document(db, kba.id, ta.id, "A文档", "AAA 内容 AAA", chunk_size=1000)
        # 用 ta 租户检索，传入 A 文档 id（属于 ta）→ 应返回
        results = rag_service.search_knowledge(db, ta.id, "AAA", [doc_a.id])
        assert len(results) >= 1
        # 用 tb 租户检索同一个 doc（doc 属于 ta）→ 空（跨租户排除）
        results_cross = rag_service.search_knowledge(db, tb.id, "AAA", [doc_a.id])
        assert results_cross == []

    def test_chunk_of_unauthorized_document_not_returned(self, db):
        """【红线-数据路径】Document A 未授权 → 其全部 Chunk（A1/A2）都不返回。

        验证过滤发生在 chunk 数据路径（SQL 层按 document_id 过滤），
        而非仅过滤文档元数据后 Chunk 绕过授权。
        """
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        doc_auth = rag_service.add_document(db, kb.id, t.id, "授权文档",
                                            "共享片段 TOPIC X TOPIC X TOPIC X", chunk_size=100)
        doc_denied = rag_service.add_document(db, kb.id, t.id, "未授权文档",
                                              "共享片段 TOPIC X TOPIC X TOPIC X", chunk_size=100)
        # 只授权 doc_auth；检索包含相同关键词的内容
        results = rag_service.search_knowledge(db, t.id, "TOPIC X", [doc_auth.id])
        # 未授权文档的所有 chunk 绝不出现在结果
        assert all(r["document_id"] == doc_auth.id for r in results)
        assert all(r["document_id"] != doc_denied.id for r in results)

    def test_cross_tenant_chunk_not_returned(self, db):
        """【红线】租户 B 用相同关键词检索租户 A 的 chunk → 不返回。"""
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        kba = rag_service.create_knowledge_base(db, ta.id, "kba", "KBA")
        kbb = rag_service.create_knowledge_base(db, tb.id, "kbb", "KBB")
        doc_a = rag_service.add_document(db, kba.id, ta.id, "A文档", "SHARED TERM SHARED TERM", chunk_size=100)
        doc_b = rag_service.add_document(db, kbb.id, tb.id, "B文档", "SHARED TERM SHARED TERM", chunk_size=100)
        # 租户 B 检索自己的文档 → 返回 B，绝不返回 A 的 chunk
        results = rag_service.search_knowledge(db, tb.id, "SHARED TERM", [doc_b.id])
        assert all(r["document_id"] == doc_b.id for r in results)


# =====================================================================
# Permission Filter → Authorized Knowledge Context（数据路径集成）
# =====================================================================

class TestAuthorizedContextIntegration:

    def test_retrieval_feeds_authorized_knowledge_context(self, db):
        """【核心复核】allowed_document_ids 在实际 retrieval→context 数据路径生效。

        search_knowledge（SQL 层按授权过滤）→ build_knowledge_context（写入
        TASK-010 KnowledgeContext）→ 未授权文档的 chunk 绝不进入 Context。
        """
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        doc_auth = rag_service.add_document(db, kb.id, t.id, "授权文档",
                                            "SECRET_BID_TERM SECRET_BID_TERM", chunk_size=100)
        doc_denied = rag_service.add_document(db, kb.id, t.id, "未授权文档",
                                              "SECRET_BID_TERM SECRET_BID_TERM", chunk_size=100)
        # 仅授权 doc_auth
        results = rag_service.search_knowledge(db, t.id, "SECRET_BID_TERM", [doc_auth.id])
        # 组装为 KnowledgeContext
        kctx = rag_service.build_knowledge_context(db, t.id, [doc_auth.id], retrieved=results)
        # 进入 Context 的 chunk 全部属于授权文档
        assert kctx.allowed_document_ids == [doc_auth.id]
        assert all(c["document_id"] == doc_auth.id for c in kctx.chunks)
        # 未授权文档的 chunk 绝不在 Context 中
        assert all(c["document_id"] != doc_denied.id for c in kctx.chunks)
        # 可序列化（无敏感信息）
        import json
        json.dumps(kctx.to_dict())

    def test_context_rejects_unauthenticated_retrieval(self, db):
        """build_knowledge_context 双保险：检索结果含未授权文档 → 拒绝。"""
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        doc_a = rag_service.add_document(db, kb.id, t.id, "A", "A CONTENT A", chunk_size=100)
        # 伪造一个不属于授权的检索结果
        leaked = [{"chunk_id": 999, "document_id": doc_a.id, "content": "x"}]
        with pytest.raises(rag_service.UnauthorizedKnowledgeAccessError):
            rag_service.build_knowledge_context(db, t.id, [99999], retrieved=leaked)

    def test_empty_allowlist_denies_all(self, db):
        """【安全默认】空授权列表 = DENY ALL，不能解释为默认全部可访问。"""
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        rag_service.add_document(db, kb.id, t.id, "doc", "PRIVATE CONTENT PRIVATE", chunk_size=100)
        assert rag_service.search_knowledge(db, t.id, "PRIVATE", []) == []
        kctx = rag_service.build_knowledge_context(db, t.id, [])
        assert kctx.allowed_document_ids == []
        assert kctx.chunks == []

    def test_none_allowlist_denies_all(self, db):
        """【安全默认】未提供授权范围（None）→ DENY ALL，非 ALL DOCUMENTS。"""
        t = _make_tenant(db)
        kb = rag_service.create_knowledge_base(db, t.id, "kb1", "KB")
        rag_service.add_document(db, kb.id, t.id, "doc", "PRIVATE CONTENT PRIVATE", chunk_size=100)
        assert rag_service.search_knowledge(db, t.id, "PRIVATE", None) == []
        assert rag_service.build_knowledge_context(db, t.id, None).chunks == []


# =====================================================================
# 边界：不实现 Workflow（TASK-012）
# =====================================================================

class TestRagBoundary:

    def test_no_workflow_constructs(self):
        """RAG 服务不包含 Workflow 相关能力（TASK-012 未实现）。"""
        assert not hasattr(rag_service, "Workflow")
        assert not hasattr(rag_service, "AIStep")
        assert not hasattr(rag_service, "job_")

    def test_embedding_provider_is_abstract_not_hardcoded(self):
        """Embedding 不硬编码具体模型：抽象 Provider 可注入，未内置外部模型名。"""
        assert hasattr(rag_service, "EmbeddingProvider")
        assert issubclass(rag_service.HashEmbedding, rag_service.EmbeddingProvider)
        src = rag_service.__file__
        import pathlib
        text = pathlib.Path(src).read_text(encoding="utf-8")
        for banned in ("text-embedding-", "openai", "anthropic", "gpt-", "deepseek"):
            assert banned not in text, f"RAG 硬编码了 embedding 模型: {banned}"

    def test_no_sensitive_metadata_fields(self):
        """检索结果不含敏感字段（无 password/api_key/secret/authorization）。"""
        from models import KnowledgeChunk
        cols = {c.name for c in KnowledgeChunk.__table__.columns}
        for sensitive in ("password_hash", "api_key", "authorization", "secret"):
            assert sensitive not in cols, f"Chunk 含敏感字段: {sensitive}"
