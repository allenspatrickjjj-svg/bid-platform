"""Phase 12.5a — 策略版本快照表（Strategy Versioning / Human Approval）。

Revision ID: 125001
Revises: 124001
Create Date: 2026-09-14

新增 ``tender_strategy_versions``：策略版本快照（**append-only，永不覆盖**），
对齐 SolutionVersion（方案域既有版本化范式）。

语义红线：**AI Recommendation ≠ Approved Strategy**
—— ``status='approved'`` 的快照只能由显式人工批准产生（服务层强制要求
``created_by``），AI 侧任何内容都停留在 draft/推荐态。

本迁移使业务表数 57 → **58**（pg_smoke / 迁移守卫基线需同步）。

幂等：建表前 inspect 表集合；downgrade 对称删表 + 删索引/唯一约束。
"""
from alembic import op
import sqlalchemy as sa


revision = "125001"
down_revision = "124001"
branch_labels = depends_on = None


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    if "tender_strategy_versions" in _existing_tables(bind):
        return
    op.create_table(
        "tender_strategy_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("strategy_id", sa.Integer(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["strategy_id"], ["tender_strategies.id"]),
        sa.UniqueConstraint("strategy_id", "version_no",
                            name="uq_strategy_version_no"),
    )
    op.create_index(
        "ix_strategy_version_scope", "tender_strategy_versions",
        ["tenant_id", "strategy_id"])
    op.create_index(
        "ix_strategy_version_status", "tender_strategy_versions",
        ["tenant_id", "status"])


def downgrade():
    bind = op.get_bind()
    if "tender_strategy_versions" not in _existing_tables(bind):
        return
    op.drop_index("ix_strategy_version_status", table_name="tender_strategy_versions")
    op.drop_index("ix_strategy_version_scope", table_name="tender_strategy_versions")
    op.drop_table("tender_strategy_versions")
