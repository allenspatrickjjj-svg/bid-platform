"""Phase 8.2 vector-store boundary with a tenant-safe exact JSON backend."""
from __future__ import annotations

import json
import math
from abc import ABC, abstractmethod
from typing import Sequence

from sqlalchemy.orm import Session

from config import get_settings
from models import KnowledgeChunk, KnowledgeDocument


class VectorStoreError(Exception):
    """Vector storage/retrieval boundary error."""


class VectorBackendUnavailableError(VectorStoreError):
    """Configured backend is unknown or unavailable; never silently downgrade."""


class VectorStore(ABC):
    """Storage-neutral authorized vector candidate search."""

    @abstractmethod
    def search(
        self,
        db: Session,
        tenant_id: int,
        query_vector: Sequence[float],
        allowed_document_ids: Sequence[int],
        *,
        kb_ids: Sequence[int] | None = None,
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> list[tuple[float, KnowledgeChunk]]:
        raise NotImplementedError


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a)) or 1.0
    norm_b = math.sqrt(sum(x * x for x in b)) or 1.0
    return dot / (norm_a * norm_b)


def _parse_embedding(chunk: KnowledgeChunk) -> list[float]:
    try:
        value = json.loads(chunk.embedding) if chunk.embedding else []
        return value if isinstance(value, list) else []
    except (TypeError, ValueError):
        return []


class JsonExactVectorStore(VectorStore):
    """Exact cosine search over JSON vectors after SQL authorization filters.

    This backend is deliberately simple for the current small corpus. Tenant,
    document allowlist, and optional KB filters are applied in SQL before any
    vector is parsed or scored, so denied chunks never enter retrieval memory.
    """

    name = "json_exact"

    def search(
        self,
        db: Session,
        tenant_id: int,
        query_vector: Sequence[float],
        allowed_document_ids: Sequence[int],
        *,
        kb_ids: Sequence[int] | None = None,
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> list[tuple[float, KnowledgeChunk]]:
        allowed = {int(value) for value in allowed_document_ids}
        if not allowed:
            return []
        query = (
            db.query(KnowledgeChunk)
            .join(KnowledgeDocument,
                  KnowledgeChunk.document_id == KnowledgeDocument.id)
            .filter(
                KnowledgeChunk.tenant_id == tenant_id,
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeChunk.document_id.in_(allowed),
            )
        )
        if kb_ids:
            query = query.filter(KnowledgeDocument.knowledge_base_id.in_(
                int(value) for value in kb_ids))

        scored = []
        for chunk in query.all():
            vector = _parse_embedding(chunk)
            score = cosine_similarity(query_vector, vector) if vector else 0.0
            if score >= min_score:
                scored.append((score, chunk))
        scored.sort(key=lambda item: (-item[0], item[1].id))
        return scored[:max(0, int(top_k))]


def get_vector_store(name: str | None = None) -> VectorStore:
    selected = (name or get_settings().rag_vector_backend).strip().lower()
    if selected == JsonExactVectorStore.name:
        return JsonExactVectorStore()
    raise VectorBackendUnavailableError(
        f"RAG vector backend 不可用: {selected or '<empty>'}")
