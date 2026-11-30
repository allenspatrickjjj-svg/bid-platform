"""投标评分工作台（SCORING_WORKBENCH_01）

新增：wb_summaries / wb_chapters / wb_chapter_scores / wb_tasks / wb_task_versions。
不修改既有评分卡与评分项表；降级仅 drop 本组表。
"""
from alembic import op
import sqlalchemy as sa

revision = "144018"
down_revision = "144017"
branch_labels = None
depends_on = None

TABLES = ("wb_task_versions", "wb_tasks", "wb_chapter_scores", "wb_chapters", "wb_summaries")


def _has(t: str) -> bool:
    return t in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has("wb_summaries"):
        op.create_table("wb_summaries",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("biz_project_id", sa.Integer(), sa.ForeignKey("biz_projects.id"), nullable=False),
            sa.Column("content", sa.Text()),
            sa.Column("source", sa.String(), server_default="generated"),
            sa.Column("updated_by", sa.String()),
            sa.Column("updated_at", sa.String()),
            sa.UniqueConstraint("tenant_id", "biz_project_id", name="uq_wb_summary_project"))
        op.create_index("ix_wb_summary_project", "wb_summaries", ["tenant_id", "biz_project_id"])

    if not _has("wb_chapters"):
        op.create_table("wb_chapters",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("biz_project_id", sa.Integer(), sa.ForeignKey("biz_projects.id"), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("order_no", sa.Integer(), server_default="0"),
            sa.Column("category", sa.String(), server_default="technical"),
            sa.Column("objective", sa.Text()), sa.Column("focus", sa.Text()),
            sa.Column("details", sa.Text()), sa.Column("materials", sa.Text()),
            sa.Column("status", sa.String(), server_default="planned"),
            sa.Column("created_at", sa.String()))
        op.create_index("ix_wb_chapter_project", "wb_chapters", ["tenant_id", "biz_project_id"])

    if not _has("wb_chapter_scores"):
        op.create_table("wb_chapter_scores",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("chapter_id", sa.Integer(),
                      sa.ForeignKey("wb_chapters.id", ondelete="CASCADE"), nullable=False),
            sa.Column("score_item_id", sa.Integer(),
                      sa.ForeignKey("score_items_v2.id"), nullable=False),
            sa.UniqueConstraint("chapter_id", "score_item_id", name="uq_wb_chapter_score"))

    if not _has("wb_tasks"):
        op.create_table("wb_tasks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("biz_project_id", sa.Integer(), sa.ForeignKey("biz_projects.id"), nullable=False),
            sa.Column("score_item_id", sa.Integer(), sa.ForeignKey("score_items_v2.id"), nullable=True),
            sa.Column("chapter_id", sa.Integer(),
                      sa.ForeignKey("wb_chapters.id", ondelete="SET NULL"), nullable=True),
            sa.Column("title", sa.String(), nullable=False),
            sa.Column("content", sa.Text()),
            sa.Column("status", sa.String(), server_default="draft"),
            sa.Column("version", sa.Integer(), server_default="1"),
            sa.Column("assignee", sa.String()), sa.Column("review_note", sa.Text()),
            sa.Column("created_at", sa.String()), sa.Column("updated_at", sa.String()))
        op.create_index("ix_wb_task_project", "wb_tasks", ["tenant_id", "biz_project_id"])

    if not _has("wb_task_versions"):
        op.create_table("wb_task_versions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("task_id", sa.Integer(),
                      sa.ForeignKey("wb_tasks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("content", sa.Text()), sa.Column("status", sa.String()),
            sa.Column("saved_by", sa.String()), sa.Column("saved_at", sa.String()))
        op.create_index("ix_wb_task_version", "wb_task_versions", ["task_id", "version"])


def downgrade() -> None:
    for t in TABLES:
        if _has(t):
            op.drop_table(t)
