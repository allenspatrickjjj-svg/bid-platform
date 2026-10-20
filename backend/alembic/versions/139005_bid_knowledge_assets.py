"""TASK-AI-BID-003 — Bid Knowledge Asset Center 建表补遗。

Revision ID: 139005
Revises: 139004
Create Date: 2026-10-15

补登 TASK-AI-BID-003（models_bid_knowledge.py）4 张表，消除
test_migration_matches_metadata_zero_drift 漂移：
- ``bid_cases``：投标案例（仅 canonical reference，不创建副本）。
- ``failure_cases``：未中标案例（失败经验 + 人工审核边界）。
- ``solution_templates``：方案模板。
- ``product_knowledges``：产品指标资产。
全部 tenant_id NOT NULL + FK（租户隔离），human_approval_state 默认
PENDING（人工门禁边界）。

幂等：建表前 inspect 表集合；downgrade 对称删表。
"""
from alembic import op
import sqlalchemy as sa


revision = "139005"
down_revision = "139004"
branch_labels = depends_on = None


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "bid_cases" not in tables:
        op.create_table(
            "bid_cases",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("case_code", sa.String(), nullable=False),
            sa.Column("case_name", sa.String(), nullable=False),
            sa.Column("industry", sa.String(), nullable=True),
            sa.Column("region", sa.String(), nullable=True),
            sa.Column("total_amount", sa.Float(), nullable=True),
            sa.Column("bidding_unit", sa.String(), nullable=True),
            sa.Column("winning_rate", sa.Float(), nullable=True),
            sa.Column("lifecycle_status", sa.String(), server_default="DRAFT"),
            sa.Column("human_approval_state", sa.String(),
                      server_default="PENDING"),
            sa.Column("approved_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=True),
            sa.Column("approved_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("tenant_id", "case_code",
                                name="uq_bid_case_code"),
        )

    if "failure_cases" not in tables:
        op.create_table(
            "failure_cases",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("source_execution_id", sa.Integer(), nullable=True),
            sa.Column("project_name", sa.String(), nullable=False),
            sa.Column("competition_analysis", sa.Text(), nullable=True),
            sa.Column("failure_reasons", sa.Text(), nullable=True),
            sa.Column("scoring_details", sa.Text(), nullable=True),
            sa.Column("improvement_suggestions", sa.Text(), nullable=True),
            sa.Column("human_approval_state", sa.String(),
                      server_default="PENDING"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("tenant_id", "source_execution_id",
                                name="uq_failure_case_execution"),
        )

    if "solution_templates" not in tables:
        op.create_table(
            "solution_templates",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("template_code", sa.String(), nullable=False),
            sa.Column("template_type", sa.String(), nullable=True),
            sa.Column("industry", sa.String(), nullable=True),
            sa.Column("technical_direction", sa.String(), nullable=True),
            sa.Column("chapter_structure", sa.Text(), nullable=True),
            sa.Column("usage_count", sa.Integer(), server_default="0"),
            sa.Column("score_effect", sa.Float(), nullable=True),
            sa.Column("human_approval_state", sa.String(),
                      server_default="PENDING"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )

    if "product_knowledges" not in tables:
        op.create_table(
            "product_knowledges",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("product_name", sa.String(), nullable=False),
            sa.Column("brand", sa.String(), nullable=True),
            sa.Column("model", sa.String(), nullable=True),
            sa.Column("technical_specs", sa.Text(), nullable=True),
            sa.Column("certification_info", sa.Text(), nullable=True),
            sa.Column("application_cases", sa.Text(), nullable=True),
            sa.Column("human_approval_state", sa.String(),
                      server_default="PENDING"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )

    # W2-C02 补列：knowledge_traces.source_snapshot（RAG retrieval snapshot，
    # Citation Traceability 用）。models.py 早已声明但 139002 建表时未包含。
    if "knowledge_traces" in tables or "knowledge_traces" in _existing_tables(bind):
        cols = {c["name"] for c in sa.inspect(bind).get_columns("knowledge_traces")}
        if "source_snapshot" not in cols:
            op.add_column("knowledge_traces",
                          sa.Column("source_snapshot", sa.Text(), nullable=True))


def downgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    for name in ("product_knowledges", "solution_templates",
                 "failure_cases", "bid_cases"):
        if name in tables:
            op.drop_table(name)
