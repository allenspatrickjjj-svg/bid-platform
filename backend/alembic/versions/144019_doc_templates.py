"""历史方案模板库（AI_TEMPLATE_WORKSPACE_01）

新增 doc_templates / doc_template_sections；不改既有方案编辑与任务表。
"""
from alembic import op
import sqlalchemy as sa

revision = "144019"
down_revision = "144018"
branch_labels = None
depends_on = None


def _has(t: str) -> bool:
    return t in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has("doc_templates"):
        op.create_table(
            "doc_templates",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("kind", sa.String(), nullable=False),
            sa.Column("scenario", sa.String()),
            sa.Column("original_project", sa.String()),
            sa.Column("filename", sa.String()),
            sa.Column("sha256", sa.String(), nullable=False),
            sa.Column("size", sa.Integer(), server_default="0"),
            sa.Column("stored_path", sa.String()),
            sa.Column("status", sa.String(), server_default="parsed"),
            sa.Column("confirmed", sa.Integer(), server_default="0"),
            sa.Column("uploaded_by", sa.String()),
            sa.Column("uploaded_at", sa.String()),
            sa.UniqueConstraint("tenant_id", "sha256", name="uq_doc_template_sha"))
        op.create_index("ix_doc_template_tenant", "doc_templates", ["tenant_id", "kind"])

    if not _has("doc_template_sections"):
        op.create_table(
            "doc_template_sections",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("template_id", sa.Integer(),
                      sa.ForeignKey("doc_templates.id", ondelete="CASCADE"), nullable=False),
            sa.Column("level", sa.Integer(), server_default="1"),
            sa.Column("order_no", sa.Integer(), server_default="0"),
            sa.Column("title", sa.String()),
            sa.Column("body", sa.Text()),
            sa.Column("generic", sa.Integer(), server_default="1"))
        op.create_index("ix_doc_tpl_section", "doc_template_sections",
                        ["template_id", "order_no"])


def downgrade() -> None:
    for t in ("doc_template_sections", "doc_templates"):
        if _has(t):
            op.drop_table(t)
