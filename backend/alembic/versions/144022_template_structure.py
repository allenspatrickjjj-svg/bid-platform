"""模板结构化：表格与工作表结构（TEMPLATE_INTELLIGENCE_02）。"""
from alembic import op
import sqlalchemy as sa

revision = "144022"
down_revision = "144021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("doc_template_sections")}
    if "kind" not in cols:
        op.add_column("doc_template_sections",
                      sa.Column("kind", sa.String(), server_default="heading"))
    if "meta_json" not in cols:
        op.add_column("doc_template_sections", sa.Column("meta_json", sa.Text()))


def downgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("doc_template_sections")}
    for c in ("meta_json", "kind"):
        if c in cols:
            op.drop_column("doc_template_sections", c)
