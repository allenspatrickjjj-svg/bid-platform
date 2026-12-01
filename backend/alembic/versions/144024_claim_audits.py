"""方案承诺核验状态（AI_AUTHORING_QUALITY_01 第2项）。"""
from alembic import op
import sqlalchemy as sa

revision = "144024"
down_revision = "144023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "claim_audits" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "claim_audits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("claim_hash", sa.String(), nullable=False),
        sa.Column("claim_text", sa.Text()),
        sa.Column("category", sa.String()),
        sa.Column("status", sa.String(), server_default="pending"),
        sa.Column("note", sa.String()),
        sa.Column("decided_by", sa.String()),
        sa.Column("decided_at", sa.String()),
        sa.UniqueConstraint("tenant_id", "task_id", "claim_hash", name="uq_claim_audit"))
    op.create_index("ix_claim_task", "claim_audits", ["task_id", "status"])


def downgrade() -> None:
    if "claim_audits" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("claim_audits")
