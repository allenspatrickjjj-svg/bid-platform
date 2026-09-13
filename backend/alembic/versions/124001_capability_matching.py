"""Phase 12.4 — 企业能力（Capability Matching）表。

Revision ID: 124001
Revises: 122001
Create Date: 2026-09-13

新增 ``enterprise_capabilities``：企业能力（资质 / 业绩 / 技术 / 服务 / 人力 / 财务），
作为「企业能力 → 策略」的可信输入源。

**红线（AI 推断 ≠ 企业事实）**：
- ``evidence_type=human_fact``（默认）须携带核实人 ``verified_by``；
- ``evidence_type=ai_inference`` 仅作记录，**永不作为企业事实进入策略**（服务层跳过）。

本迁移使业务表数 56 → **57**（pg_smoke / 迁移守卫基线需同步，见测试改动）。

幂等：建表前 inspect 表集合；downgrade 对称删表 + 删索引。
"""
from alembic import op
import sqlalchemy as sa


revision = "124001"
down_revision = "122001"
branch_labels = depends_on = None


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    if "enterprise_capabilities" in _existing_tables(bind):
        return
    op.create_table(
        "enterprise_capabilities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("enterprise_id", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("level", sa.String(), nullable=True),
        sa.Column("valid_until", sa.String(), nullable=True),
        sa.Column("evidence_ref", sa.String(), nullable=True),
        sa.Column("evidence_type", sa.String(), nullable=False,
                  server_default="human_fact"),
        sa.Column("verified_by", sa.String(), nullable=True),
        sa.Column("verified_at", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["enterprise_id"], ["enterprises.id"]),
    )
    op.create_index(
        "ix_enterprise_capability_scope", "enterprise_capabilities",
        ["tenant_id", "enterprise_id"])
    op.create_index(
        "ix_enterprise_capability_evidence", "enterprise_capabilities",
        ["tenant_id", "evidence_type"])


def downgrade():
    bind = op.get_bind()
    if "enterprise_capabilities" not in _existing_tables(bind):
        return
    op.drop_index("ix_enterprise_capability_evidence",
                  table_name="enterprise_capabilities")
    op.drop_index("ix_enterprise_capability_scope",
                  table_name="enterprise_capabilities")
    op.drop_table("enterprise_capabilities")
