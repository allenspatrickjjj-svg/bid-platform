"""招标资料智能导入会话（PROJECT_INTELLIGENCE_01）

新增 import_sessions / import_sources / import_fields 三张表。
不修改任何既有表；不回填历史数据；可安全降级（drop 三表）。
"""
from alembic import op
import sqlalchemy as sa

revision = "144017"
down_revision = "144016"
branch_labels = None
depends_on = None


def _has(table: str) -> bool:
    return table in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has("import_sessions"):
        op.create_table(
            "import_sessions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("status", sa.String(), nullable=False, server_default="draft"),
            sa.Column("note", sa.Text()),
            sa.Column("committed_project_id", sa.Integer(),
                      sa.ForeignKey("biz_projects.id"), nullable=True),
            sa.Column("committed_at", sa.String()),
            sa.Column("created_by", sa.String(), nullable=False),
            sa.Column("created_at", sa.String()),
            sa.CheckConstraint("status IN ('draft','parsed','committed','failed')",
                               name="ck_import_session_status"),
        )
        op.create_index("ix_import_session_tenant", "import_sessions", ["tenant_id", "status"])

    if not _has("import_sources"):
        op.create_table(
            "import_sources",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("session_id", sa.Integer(),
                      sa.ForeignKey("import_sessions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("filename", sa.String(), nullable=False),
            sa.Column("kind", sa.String(), nullable=False),
            sa.Column("sha256", sa.String(), nullable=False),
            sa.Column("size", sa.Integer(), server_default="0"),
            sa.Column("text_len", sa.Integer(), server_default="0"),
            sa.Column("stored_path", sa.String()),
            sa.Column("raw_text", sa.Text()),
            sa.Column("stats_json", sa.Text()),
            sa.Column("created_at", sa.String()),
            sa.UniqueConstraint("session_id", "sha256", name="uq_import_source_sha"),
        )
        op.create_index("ix_import_source_session", "import_sources", ["session_id"])

    if not _has("import_fields"):
        op.create_table(
            "import_fields",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("session_id", sa.Integer(),
                      sa.ForeignKey("import_sessions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("field", sa.String(), nullable=False),
            sa.Column("value", sa.Text()),
            sa.Column("source_id", sa.Integer(),
                      sa.ForeignKey("import_sources.id", ondelete="SET NULL"), nullable=True),
            sa.Column("locator", sa.String()),
            sa.Column("confidence", sa.Float(), server_default="0"),
            sa.Column("status", sa.String(), nullable=False, server_default="auto"),
            sa.Column("updated_at", sa.String()),
            sa.CheckConstraint("status IN ('auto','manual','conflict','missing')",
                               name="ck_import_field_status"),
            sa.UniqueConstraint("session_id", "field", "source_id", name="uq_import_field"),
        )
        op.create_index("ix_import_field_session", "import_fields", ["session_id", "field"])


def downgrade() -> None:
    for t in ("import_fields", "import_sources", "import_sessions"):
        if _has(t):
            op.drop_table(t)
