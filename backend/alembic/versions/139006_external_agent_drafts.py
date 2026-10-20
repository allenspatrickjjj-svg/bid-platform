"""TASK-E（三）— External Agent Import as Draft 持久化建表补遗。

Revision ID: 139006
Revises: 139005
Create Date: 2026-10-15

补登 ``external_agent_drafts``（models_agent_collaboration.ExternalAgentDraft），
消除 test_migration_matches_metadata_zero_drift 漂移（120 vs 119）。

承载 TASK-E 缺口三「Import as Draft 真实语义」的最小持久化标记对象：
- 与 task/result/bid/context 全链外键关联，保存 citation_trace（JSON 文本）；
- 强制 generation_flags（AI_GENERATED/EXTERNAL_AGENT_GENERATED/
  HUMAN_REVIEW_REQUIRED）；status 默认 DRAFT（不进入正式 Proposal）；
- idempotency_key 唯一（import-draft-{task_id}-{result_id}），保证幂等。

幂等：建表前 inspect 表集合；downgrade 对称删表。
"""
from alembic import op
import sqlalchemy as sa


revision = "139006"
down_revision = "139005"
branch_labels = depends_on = None


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "external_agent_drafts" not in tables:
        op.create_table(
            "external_agent_drafts",
            sa.Column("draft_id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("task_id", sa.Integer(),
                      sa.ForeignKey("external_agent_tasks.task_id"),
                      nullable=False),
            sa.Column("result_id", sa.Integer(),
                      sa.ForeignKey("external_agent_results.result_id"),
                      nullable=False),
            sa.Column("bid_id", sa.Integer(), nullable=False),
            sa.Column("context_package_id", sa.Integer(),
                      sa.ForeignKey("bid_context_packages.context_package_id"),
                      nullable=False),
            sa.Column("chapter_id", sa.Integer(), nullable=True),
            sa.Column("content", sa.Text(), nullable=True),
            sa.Column("proposed_sections", sa.JSON(), nullable=True),
            sa.Column("citation_trace", sa.Text(), nullable=True),
            sa.Column("generation_flags", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(), server_default="DRAFT"),
            sa.Column("idempotency_key", sa.String(), nullable=True,
                      unique=True),
            sa.Column("imported_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("imported_at", sa.DateTime(), nullable=True),
        )


def downgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)
    if "external_agent_drafts" in tables:
        op.drop_table("external_agent_drafts")
