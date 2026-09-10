"""Phase 8.1 stable legacy knowledge-source identity and fingerprint."""
import hashlib
import json
import math
import re

from alembic import op
import sqlalchemy as sa

revision = "81a001"
down_revision = "72a003"
branch_labels = depends_on = None


def _stable_embedding(text, dim=128):
    vector = [0.0] * dim
    tokens = re.findall(r"[\u4e00-\u9fff]|[a-zA-Z0-9_]+", text or "")
    if not tokens:
        return vector
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        vector[int.from_bytes(digest[:8], "big") % dim] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def _reindex_existing_hash_chunks():
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT id, content, metadata_json FROM knowledge_chunks"
    )).mappings()
    for row in rows:
        try:
            metadata = json.loads(row["metadata_json"] or "{}")
            if not isinstance(metadata, dict):
                metadata = {}
        except (TypeError, ValueError):
            metadata = {}
        metadata.update({
            "embedding_provider": "HashEmbedding",
            "embedding_version": "hash-sha256-v1",
        })
        conn.execute(sa.text(
            "UPDATE knowledge_chunks "
            "SET embedding=:embedding, metadata_json=:metadata WHERE id=:id"
        ), {
            "id": row["id"],
            "embedding": json.dumps(_stable_embedding(row["content"])),
            "metadata": json.dumps(metadata, ensure_ascii=False),
        })


def upgrade():
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("knowledge_documents")}
    uniques = {tuple(item["column_names"])
               for item in inspector.get_unique_constraints("knowledge_documents")}
    indexes = {tuple(item["column_names"])
               for item in inspector.get_indexes("knowledge_documents")}
    with op.batch_alter_table("knowledge_documents") as batch:
        if "source_type" not in columns:
            batch.add_column(sa.Column("source_type", sa.String(), nullable=True))
        if "source_id" not in columns:
            batch.add_column(sa.Column("source_id", sa.Integer(), nullable=True))
        if "content_hash" not in columns:
            batch.add_column(sa.Column("content_hash", sa.String(), nullable=True))
        source_key = ("tenant_id", "source_type", "source_id")
        if source_key not in uniques:
            batch.create_unique_constraint(
                "uq_knowledge_document_legacy_source", list(source_key))
        if source_key not in indexes:
            batch.create_index(
                "ix_knowledge_document_legacy_source", list(source_key))
    # All production callers before this revision used the built-in
    # HashEmbedding. Re-index once because Python's former process-randomized
    # hash made persisted vectors incompatible after a restart.
    _reindex_existing_hash_chunks()


def downgrade():
    with op.batch_alter_table("knowledge_documents") as batch:
        batch.drop_index("ix_knowledge_document_legacy_source")
        batch.drop_constraint("uq_knowledge_document_legacy_source", type_="unique")
        batch.drop_column("content_hash")
        batch.drop_column("source_id")
        batch.drop_column("source_type")
