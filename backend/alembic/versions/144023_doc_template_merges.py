"""跨页表格合并人工确认（PDF_TABLE_CONTINUATION_02）。"""
from alembic import op
import sqlalchemy as sa

revision = "144023"
down_revision = "144022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "doc_template_merges" in insp.get_table_names():
        return
    op.create_table(
        "doc_template_merges",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("template_id", sa.Integer(),
                  sa.ForeignKey("doc_templates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("prev_section_id", sa.Integer(), nullable=False),
        sa.Column("next_section_id", sa.Integer(), nullable=False),
        sa.Column("prev_page", sa.Integer()),
        sa.Column("next_page", sa.Integer()),
        sa.Column("status", sa.String(), server_default="pending"),
        sa.Column("mode", sa.String(), server_default="possible"),
        sa.Column("evidence", sa.Text()),
        sa.Column("decided_by", sa.String()),
        sa.Column("decided_at", sa.String()),
        sa.Column("note", sa.String()))
    op.create_index("ix_tpl_merge_tpl", "doc_template_merges", ["template_id", "status"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "doc_template_merges" in insp.get_table_names():
        op.drop_table("doc_template_merges")
