"""质量快照与人工放行（AI_QUALITY_GOVERNANCE_02）。"""
from alembic import op
import sqlalchemy as sa

revision = "144025"
down_revision = "144024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    names = insp.get_table_names()
    if "quality_snapshots" not in names:
        op.create_table(
            "quality_snapshots",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("task_id", sa.Integer(), nullable=False),
            sa.Column("task_version", sa.Integer(), server_default="0"),
            sa.Column("content_hash", sa.String()),
            sa.Column("score", sa.Float(), server_default="0"),
            sa.Column("grade", sa.String()),
            sa.Column("rules_version", sa.String()),
            sa.Column("dimensions_json", sa.Text()),
            sa.Column("issues_json", sa.Text()),
            sa.Column("created_by", sa.String()),
            sa.Column("created_at", sa.String()))
        op.create_index("ix_q_snap_task", "quality_snapshots", ["task_id", "created_at"])

    if "quality_overrides" not in names:
        op.create_table(
            "quality_overrides",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("task_id", sa.Integer(), nullable=False),
            sa.Column("task_version", sa.Integer(), server_default="0"),
            sa.Column("score", sa.Float()),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("approved_by", sa.String()),
            sa.Column("approved_at", sa.String()))
        op.create_index("ix_q_ovr_task", "quality_overrides", ["task_id"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    names = insp.get_table_names()
    for t in ("quality_overrides", "quality_snapshots"):
        if t in names:
            op.drop_table(t)
