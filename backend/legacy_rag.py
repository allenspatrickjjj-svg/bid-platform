"""Phase 8.1: tenant-safe indexing of legacy bid knowledge sources."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Sequence

from sqlalchemy.orm import Session

from models import (
    BidDocument,
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    Product,
    ProductSpec,
    Project,
    SchemeModule,
)
from rag import EmbeddingProvider, HashEmbedding, RagError, chunk_text
from tenant import get_tenant


SOURCE_BID_DOCUMENT = "legacy_bid_document"
SOURCE_SCHEME_MODULE = "legacy_scheme_module"
SOURCE_PRODUCT = "legacy_product"
SOURCE_TYPES = (SOURCE_BID_DOCUMENT, SOURCE_SCHEME_MODULE, SOURCE_PRODUCT)


@dataclass(frozen=True)
class SourceRecord:
    source_type: str
    source_id: int
    title: str
    content: str


def _text(*parts) -> str:
    return "\n".join(str(part).strip() for part in parts
                     if part is not None and str(part).strip())


def _project_names(db: Session, tenant_id: int) -> dict[int, str]:
    return {row.id: row.name for row in db.query(Project).filter(
        Project.tenant_id == tenant_id).all()}


def _records(db: Session, tenant_id: int,
             selected: set[str]) -> list[SourceRecord]:
    projects = _project_names(db, tenant_id)
    records: list[SourceRecord] = []

    if SOURCE_BID_DOCUMENT in selected:
        for row in db.query(BidDocument).filter(
                BidDocument.tenant_id == tenant_id).order_by(BidDocument.id):
            content = _text(
                f"项目：{projects.get(row.project_id, '')}",
                f"文件：{row.filename or ''}",
                row.content,
                row.parsed_json,
            )
            if content:
                records.append(SourceRecord(
                    SOURCE_BID_DOCUMENT, row.id,
                    row.filename or f"招标文档 #{row.id}", content))

    if SOURCE_SCHEME_MODULE in selected:
        for row in db.query(SchemeModule).filter(
                SchemeModule.tenant_id == tenant_id).order_by(SchemeModule.id):
            content = _text(
                f"项目：{projects.get(row.project_id, '')}",
                f"方案模块：{row.name or ''}",
                f"分类：{row.category or ''}",
                f"进度：{row.progress}%" if row.progress is not None else "",
            )
            if content:
                records.append(SourceRecord(
                    SOURCE_SCHEME_MODULE, row.id,
                    row.name or f"方案模块 #{row.id}", content))

    if SOURCE_PRODUCT in selected:
        products = db.query(Product).filter(
            Product.tenant_id == tenant_id).order_by(Product.id).all()
        product_ids = [row.id for row in products]
        specs_by_product: dict[int, list[ProductSpec]] = {}
        if product_ids:
            for spec in db.query(ProductSpec).filter(
                    ProductSpec.tenant_id == tenant_id,
                    ProductSpec.product_id.in_(product_ids)).order_by(
                        ProductSpec.product_id, ProductSpec.id):
                specs_by_product.setdefault(spec.product_id, []).append(spec)
        for row in products:
            specs = [
                _text(
                    f"{spec.spec_type or '规格'}：{spec.spec_name or ''}",
                    f"要求：{spec.requirement_value or ''}",
                    f"我方：{spec.our_value or ''}",
                    f"状态：{spec.match_status or ''}",
                )
                for spec in specs_by_product.get(row.id, [])
            ]
            content = _text(
                f"项目：{projects.get(row.project_id, '')}",
                f"产品：{row.name or ''}",
                f"分类：{row.category or ''}",
                f"品牌：{row.brand or ''}",
                f"型号：{row.model or ''}",
                f"制造商：{row.manufacturer or ''}",
                *specs,
            )
            if content:
                records.append(SourceRecord(
                    SOURCE_PRODUCT, row.id,
                    row.name or f"产品 #{row.id}", content))
    return records


def _knowledge_base(db: Session, tenant_id: int) -> KnowledgeBase:
    code = f"legacy-sources-{tenant_id}"
    kb = db.query(KnowledgeBase).filter(
        KnowledgeBase.tenant_id == tenant_id,
        KnowledgeBase.code == code,
    ).first()
    if kb is None:
        kb = KnowledgeBase(
            tenant_id=tenant_id,
            code=code,
            name="Legacy 业务知识源",
            description="BidDocument / SchemeModule / Product 的租户隔离索引",
            status="active",
        )
        db.add(kb)
        db.flush()
    return kb


def _replace_chunks(db: Session, doc: KnowledgeDocument, content: str,
                    provider: EmbeddingProvider, chunk_size: int,
                    overlap: int, fingerprint: str) -> int:
    for chunk in list(doc.chunks):
        db.delete(chunk)
    db.flush()
    pieces = chunk_text(content, chunk_size, overlap)
    embeddings = provider.embed(pieces) if pieces else []
    if len(embeddings) != len(pieces):
        raise RagError("EmbeddingProvider 返回向量数量与分块数量不一致")
    for index, (piece, embedding) in enumerate(zip(pieces, embeddings)):
        db.add(KnowledgeChunk(
            document_id=doc.id,
            tenant_id=doc.tenant_id,
            chunk_index=index,
            content=piece,
            embedding=json.dumps(embedding),
            metadata_json=json.dumps({
                "source_type": doc.source_type,
                "source_id": doc.source_id,
                "content_hash": fingerprint,
                "embedding_provider": provider.__class__.__name__,
                "embedding_version": getattr(provider, "version", None),
                "chunk_size": chunk_size,
                "overlap": overlap,
            }, ensure_ascii=False),
        ))
    return len(pieces)


def _index_config_matches(doc: KnowledgeDocument, provider: EmbeddingProvider,
                          chunk_size: int, overlap: int) -> bool:
    if not doc.chunks:
        return False
    try:
        metadata = json.loads(doc.chunks[0].metadata_json or "{}")
    except (TypeError, ValueError):
        return False
    return (
        metadata.get("embedding_provider") == provider.__class__.__name__
        and metadata.get("embedding_version") == getattr(provider, "version", None)
        and metadata.get("chunk_size") == chunk_size
        and metadata.get("overlap") == overlap
    )


def sync_legacy_sources(
    db: Session,
    tenant_id: int,
    *,
    source_types: Sequence[str] | None = None,
    chunk_size: int = 600,
    overlap: int = 80,
    embedding_provider: EmbeddingProvider | None = None,
) -> dict:
    """Idempotently index selected legacy sources for exactly one tenant."""
    get_tenant(db, tenant_id)
    selected = set(source_types or SOURCE_TYPES)
    unknown = selected - set(SOURCE_TYPES)
    if unknown:
        raise RagError(f"不支持的 legacy knowledge source: {sorted(unknown)}")
    if not selected:
        raise RagError("source_types 不能为空")

    provider = embedding_provider or HashEmbedding()
    records = _records(db, tenant_id, selected)
    current_keys = {(record.source_type, record.source_id) for record in records}
    kb = _knowledge_base(db, tenant_id)
    existing_docs = db.query(KnowledgeDocument).filter(
        KnowledgeDocument.tenant_id == tenant_id,
        KnowledgeDocument.source_type.in_(selected),
    ).all()
    existing = {(doc.source_type, doc.source_id): doc for doc in existing_docs}

    created = updated = unchanged = deleted = chunks_written = 0
    try:
        for record in records:
            key = (record.source_type, record.source_id)
            fingerprint = hashlib.sha256(record.content.encode("utf-8")).hexdigest()
            doc = existing.get(key)
            if doc is None:
                doc = KnowledgeDocument(
                    knowledge_base_id=kb.id,
                    tenant_id=tenant_id,
                    title=record.title,
                    source=f"{record.source_type}:{record.source_id}",
                    source_type=record.source_type,
                    source_id=record.source_id,
                    status="active",
                )
                db.add(doc)
                db.flush()
                created += 1
            elif (doc.content_hash == fingerprint and doc.title == record.title
                  and doc.knowledge_base_id == kb.id
                  and _index_config_matches(
                      doc, provider, chunk_size, overlap)):
                unchanged += 1
                continue
            else:
                updated += 1
            doc.knowledge_base_id = kb.id
            doc.title = record.title
            doc.source = f"{record.source_type}:{record.source_id}"
            doc.content_hash = fingerprint
            chunks_written += _replace_chunks(
                db, doc, record.content, provider, chunk_size, overlap, fingerprint)

        for key, doc in existing.items():
            if key not in current_keys:
                db.delete(doc)
                deleted += 1
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "tenant_id": tenant_id,
        "knowledge_base_id": kb.id,
        "source_types": sorted(selected),
        "sources_seen": len(records),
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "deleted": deleted,
        "chunks_written": chunks_written,
    }
