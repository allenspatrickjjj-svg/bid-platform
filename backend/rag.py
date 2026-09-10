"""TASK-011 — RAG Foundation 服务层（Knowledge Base / Document / Chunk / Retrieval / Permission Filter）。

链路（docs/task-roadmap.md）：
    Knowledge Base
    → Document
    → Chunk
    → Embedding
    → Retrieval
    → Permission Filter
    → Context

关键红线：
- 【Permission Filter → Retrieval Context】检索结果必须先在授权文档范围内过滤，
  只返回用户/任务被授权访问的 chunk，绝不让 AI 自行决定访问权。
- Embedding 采用可注入的 EmbeddingProvider（不硬编码具体模型，遵守架构红线）；
  默认提供关键词检索 fallback（零外部依赖），可注入向量 provider 增强。
- 分块策略：按固定字符长度 + 重叠切分（可配置），不依赖外部服务。
- 本阶段不实现 Workflow（TASK-012）；不访问真实向量库（SQLite 存 embedding JSON）。

安全：
- 检索必须显式传入 allowed_document_ids（授权文档集合），跨租户 / 未授权文档
  一律不可检索。
- 分块与检索只处理内容文本，不读写 secret。
"""
from __future__ import annotations

import json
import hashlib
import math
import re
from typing import Optional, Sequence

from sqlalchemy.orm import Session

from database import serialize
from models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
)
from tenant import get_tenant


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class RagError(Exception):
    """RAG 基础错误。"""


class KnowledgeBaseNotFoundError(RagError):
    """知识库不存在。"""


class DocumentNotFoundError(RagError):
    """文档不存在。"""


class DuplicateKnowledgeBaseError(RagError):
    """知识库编码冲突。"""


class UnauthorizedKnowledgeAccessError(RagError):
    """检索触及未授权文档（Permission Filter 红线）。"""


class EmptyEmbeddingError(RagError):
    """无法为查询生成嵌入向量。"""


# ----------------------------------------------------------------------
# 分块
# ----------------------------------------------------------------------

def chunk_text(text: str, chunk_size: int = 600, overlap: int = 80) -> list[str]:
    """把长文本按固定长度 + 重叠切分为分块列表。"""
    text = text or ""
    if not text.strip():
        return []
    if chunk_size <= 0:
        raise RagError("chunk_size 必须为正数")
    step = max(1, chunk_size - overlap)
    chunks = []
    for i in range(0, len(text), step):
        chunks.append(text[i:i + chunk_size])
    return [c for c in chunks if c.strip()]


# ----------------------------------------------------------------------
# 嵌入抽象（不硬编码模型）
# ----------------------------------------------------------------------

class EmbeddingProvider:
    """嵌入向量提供方抽象。

    通过 `embed(texts)` 把文本列表转为向量列表。任何实现可注入：
    - 关键词 HashEmbedding（默认，零外部依赖）
    - 真实模型 Provider（未来接入，遵守 Provider/Model 配置驱动）
    """

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise NotImplementedError


class HashEmbedding(EmbeddingProvider):
    """基于字符哈希 + 词袋的特征向量（零外部依赖，确定性）。

    维度固定 dim；适用于关键词检索与排序，非语义向量。
    生产环境可替换为真实模型 Provider（不硬编码，配置化注入）。
    """

    version = "hash-sha256-v1"

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim

    def _tokenize(self, text: str) -> list[str]:
        # 中文按字符，英文按词，简单切分
        toks = re.findall(r"[\u4e00-\u9fff]|[a-zA-Z0-9_]+", text or "")
        return toks

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        toks = self._tokenize(text)
        if not toks:
            return vec
        for t in toks:
            # Python's built-in hash is randomized per process and cannot be
            # persisted safely. SHA-256 keeps stored/query vectors compatible
            # across restarts and workers.
            digest = hashlib.sha256(t.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:8], "big") % self.dim
            vec[idx] += 1.0
        # L2 归一化（避免长文本权重过高）
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """余弦相似度。"""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return dot / (na * nb)


# ----------------------------------------------------------------------
# 知识库 / 文档 CRUD（租户归属 + 隔离）
# ----------------------------------------------------------------------

def create_knowledge_base(db: Session, tenant_id: int, code: str, name: str,
                          description: str = "") -> KnowledgeBase:
    code = (code or "").strip()
    name = (name or "").strip()
    if not code or not name:
        raise RagError("知识库编码与名称不能为空")
    get_tenant(db, tenant_id)
    if db.query(KnowledgeBase).filter(KnowledgeBase.code == code).first():
        raise DuplicateKnowledgeBaseError(f"知识库编码已存在: {code}")
    kb = KnowledgeBase(tenant_id=tenant_id, code=code, name=name,
                       description=description)
    db.add(kb)
    db.commit()
    db.refresh(kb)
    return kb


def get_knowledge_base(db: Session, kb_id: int) -> KnowledgeBase:
    kb = db.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id).first()
    if not kb:
        raise KnowledgeBaseNotFoundError(f"知识库不存在: {kb_id}")
    return kb


def add_document(db: Session, kb_id: int, tenant_id: int, title: str,
                 content: str, source: str = "",
                 chunk_size: int = 600, overlap: int = 80,
                 embedding_provider: Optional[EmbeddingProvider] = None) -> KnowledgeDocument:
    """新增文档并自动分块 + 生成嵌入。"""
    kb = get_knowledge_base(db, kb_id)
    if kb.tenant_id != tenant_id:
        raise UnauthorizedKnowledgeAccessError(
            "知识库与文档租户不一致，拒绝跨租户写入")
    title = (title or "").strip()
    if not title:
        raise RagError("文档标题不能为空")
    provider = embedding_provider or HashEmbedding()
    doc = KnowledgeDocument(knowledge_base_id=kb_id, tenant_id=tenant_id,
                            title=title, source=source)
    db.add(doc)
    db.flush()
    pieces = chunk_text(content, chunk_size, overlap)
    embeddings = provider.embed(pieces) if pieces else []
    if len(embeddings) != len(pieces):
        db.rollback()
        raise RagError("EmbeddingProvider 返回向量数量与分块数量不一致")
    for i, (piece, emb) in enumerate(zip(pieces, embeddings)):
        db.add(KnowledgeChunk(
            document_id=doc.id, tenant_id=tenant_id, chunk_index=i,
            content=piece, embedding=json.dumps(emb),
            metadata_json=json.dumps({
                "embedding_provider": provider.__class__.__name__,
                "embedding_version": getattr(provider, "version", None),
            }, ensure_ascii=False),
        ))
    db.commit()
    db.refresh(doc)
    return doc


def _parse_embedding(chunk: KnowledgeChunk) -> list[float]:
    try:
        return json.loads(chunk.embedding) if chunk.embedding else []
    except Exception:
        return []


# ----------------------------------------------------------------------
# 检索 + Permission Filter（红线）
# ----------------------------------------------------------------------

def search_knowledge(
    db: Session,
    tenant_id: int,
    query: str,
    allowed_document_ids: Sequence[int],
    *,
    kb_ids: Sequence[int] | None = None,
    top_k: int = 5,
    min_score: float = 0.0,
    embedding_provider: Optional[EmbeddingProvider] = None,
) -> list[dict]:
    """检索授权文档范围内的知识 chunk，返回按相似度降序的结果。

    【Permission Filter 红线】：
    - 只检索 allowed_document_ids 内的文档；
    - 若允许文档列表为空 → 返回空（最小权限，不能因空授权而绕过）；
    - 任何不在授权列表内的文档，即使属于同一知识库，也绝不检索；
    - 跨租户文档（tenant_id != 当前）自动排除。

    返回：[{chunk_id, document_id, content, score, title}]
    """
    query = (query or "").strip()
    if not query:
        raise RagError("检索 query 不能为空")
    if not allowed_document_ids:
        # 最小权限：无授权文档 → 返回空，绝不绕过权限过滤
        return []

    provider = embedding_provider or HashEmbedding()
    q_vec = provider.embed([query])[0]

    allowed = set(int(i) for i in allowed_document_ids)
    q = (db.query(KnowledgeChunk)
         .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
         .filter(KnowledgeChunk.tenant_id == tenant_id,
                 KnowledgeDocument.tenant_id == tenant_id,
                 KnowledgeChunk.document_id.in_(allowed)))
    if kb_ids:
        q = q.filter(KnowledgeDocument.knowledge_base_id.in_(
            int(i) for i in kb_ids))
    candidates = q.all()

    scored = []
    for ch in candidates:
        cvec = _parse_embedding(ch)
        score = cosine_similarity(q_vec, cvec) if cvec else 0.0
        if score >= min_score:
            scored.append((score, ch))
    scored.sort(key=lambda x: x[0], reverse=True)
    scored = scored[:top_k]

    # 补文档标题
    doc_ids = {ch.document_id for _, ch in scored}
    titles = {d.id: d.title for d in db.query(KnowledgeDocument)
              .filter(KnowledgeDocument.id.in_(doc_ids)).all()}
    return [
        {"chunk_id": ch.id, "document_id": ch.document_id,
         "content": ch.content, "score": round(score, 4),
         "title": titles.get(ch.document_id, "")}
        for score, ch in scored
    ]


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _kb_dict(kb: KnowledgeBase) -> dict:
    return serialize(kb)


def _doc_dict(doc: KnowledgeDocument) -> dict:
    return serialize(doc)


# ----------------------------------------------------------------------
# 与 TASK-010 ContextPackage 衔接（Authorized Knowledge Context）
# ----------------------------------------------------------------------

def build_knowledge_context(
    db: Session,
    tenant_id: int,
    allowed_document_ids: Sequence[int],
    *,
    retrieved: Sequence[dict] | None = None,
) -> "KnowledgeContext":
    """把【已授权】的知识范围组装为 TASK-010 的 KnowledgeContext。

    安全语义（最小权限）：
    - allowed_document_ids 是当前任务被授权的文档集合；KnowledgeContext 只
      携带该授权范围，不凭空加入任何未授权文档。
    - 若传入 retrieved（search_knowledge 的结果，本身已按授权过滤），则
      额外将其承载为 KnowledgeContext 的上下文内容，且这些内容必然属于
      授权文档。

    这样 RAG 不是另造一套 Context，而是直接产出上层可用的 KnowledgeContext
    （衔接 TASK-010 ContextPackage.knowledge），供 Agent / AI 使用。
    """
    from ai.context import KnowledgeContext

    allowed = [int(i) for i in (allowed_document_ids or [])]
    # retrieved 中的 document_id 必须 ⊆ allowed（双保险，Permission Filter 不可绕过）
    retrieved_doc_ids = {int(r.get("document_id")) for r in (retrieved or [])}
    if retrieved_doc_ids and not retrieved_doc_ids.issubset(set(allowed)):
        raise UnauthorizedKnowledgeAccessError(
            "检索结果包含未授权文档，拒绝进入知识上下文")

    ctx = KnowledgeContext(
        allowed_document_ids=allowed,
        # 实际进入上下文的授权文档 id（= 检索命中的授权文档）
        document_ids=sorted(retrieved_doc_ids) if retrieved_doc_ids else [],
        # 已授权的检索片段（仅在授权文档范围内）
        chunks=[dict(r) for r in (retrieved or [])],
    )
    return ctx
