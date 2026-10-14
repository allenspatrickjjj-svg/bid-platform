"""W2-C01 — Knowledge Traceability 溯源追踪层建表。

Revision ID: 139002
Revises: 139001
Create Date: 2026-10-14

- ``knowledge_traces``：AI 执行结果 → 人工确认 → 业务结果 → 知识溯源追踪。
  以【只读外键】引用 canonical 业务实体（external_execution_attempts /
  result_reviews / knowledge_documents），不复制业务数据，不构成第二
  知识权威。
- 人工门禁：human_approval_state 经 ACCEPTED 前 knowledge_document_id 为 NULL。
- 租户隔离：tenant_id NOT NULL + FK，跨租户默认拒绝。
- 去重/幂等：同一租户内同一 source_execution_id 只许一条（UniqueConstraint）。

幂等：建表前 inspect 表集合；downgrade 对称删表（干净 checkout 可完整回滚）。
跨方言：SQLite 用 op.create_table 建表 + 内联外键/约束；PostgreSQL 同样适用。
"""
from alembic import op
import sqlalchemy as sa


revision = "139002"
down_revision = "139001"
branch_labels = depends_on = None


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "knowledge_traces" not in tables:
        op.create_table(
            "knowledge_traces",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("source_execution_id", sa.Integer(),
                      sa.ForeignKey("external_execution_attempts.id"), nullable=False),
            sa.Column("review_id", sa.Integer(),
                      sa.ForeignKey("result_reviews.id"), nullable=True),
            sa.Column("knowledge_document_id", sa.Integer(),
                      sa.ForeignKey("knowledge_documents.id"), nullable=True),
            sa.Column("provider", sa.String(), nullable=True),
            sa.Column("model", sa.String(), nullable=True),
            sa.Column("capability", sa.String(), nullable=True),
            sa.Column("human_approval_state", sa.String(), nullable=False,
                      server_default="PENDING"),
            sa.Column("business_context_reference", sa.Text(), nullable=True),
            sa.Column("knowledge_lineage", sa.Text(), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("review_status", sa.String(), nullable=False,
                      server_default="PENDING"),
            sa.Column("created_at", sa.String(), nullable=True),
            sa.Column("created_by", sa.String(), nullable=True),
            sa.Column("updated_at", sa.String(), nullable=True),
            sa.UniqueConstraint(
                "tenant_id", "source_execution_id",
                name="uq_knowledge_trace_execution"),
            sa.CheckConstraint(
                "human_approval_state IN ('PENDING', 'ACCEPTED', 'REJECTED')",
                name="ck_knowledge_trace_approval_state"),
            sa.CheckConstraint(
                "review_status IN ('PENDING', 'APPROVED', 'REJECTED')",
                name="ck_knowledge_trace_review_status"),
        )
        op.create_index(
            "ix_knowledge_trace_tenant_exec", "knowledge_traces",
            ["tenant_id", "source_execution_id"])
        op.create_index(
            "ix_knowledge_trace_tenant_state", "knowledge_traces",
            ["tenant_id", "human_approval_state"])


def downgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "knowledge_traces" in tables:
        op.drop_index("ix_knowledge_trace_tenant_state",
                      table_name="knowledge_traces")
        op.drop_index("ix_knowledge_trace_tenant_exec",
                      table_name="knowledge_traces")
        op.drop_table("knowledge_traces")
