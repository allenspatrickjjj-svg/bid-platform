"""质量整改任务（AI_QUALITY_DASHBOARD_02）。"""
from alembic import op
import sqlalchemy as sa

revision = "144026"
down_revision = "144025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "remediation_tasks" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "remediation_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("alert_key", sa.String(), nullable=False),
        sa.Column("category", sa.String()),
        sa.Column("level", sa.String()),
        sa.Column("title", sa.String()),
        sa.Column("detail", sa.Text()),
        sa.Column("suggestion", sa.Text()),
        sa.Column("status", sa.String(), server_default="pending"),
        sa.Column("note", sa.Text()),
        sa.Column("assignee", sa.String()),
        sa.Column("created_by", sa.String()),
        sa.Column("created_at", sa.String()),
        sa.Column("updated_at", sa.String()),
        sa.UniqueConstraint("tenant_id", "task_id", "alert_key", name="uq_remediation_alert"))
    op.create_index("ix_rem_task", "remediation_tasks", ["task_id", "status"])


def downgrade() -> None:
    if "remediation_tasks" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("remediation_tasks")
