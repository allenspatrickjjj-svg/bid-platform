"""AI Provider 直连编写（AI_PROVIDER_AUTHORING_01）

新增 ai_authoring_providers / ai_authoring_requests；不改既有表。
"""
from alembic import op
import sqlalchemy as sa

revision = "144020"
down_revision = "144019"
branch_labels = None
depends_on = None


def _has(t: str) -> bool:
    return t in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has("ai_authoring_providers"):
        op.create_table(
            "ai_authoring_providers",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("base_url", sa.String(), nullable=False),
            sa.Column("model", sa.String(), nullable=False),
            sa.Column("api_key_enc", sa.Text()),
            sa.Column("timeout_s", sa.Integer(), server_default="60"),
            sa.Column("enabled", sa.Integer(), server_default="1"),
            sa.Column("note", sa.String()),
            sa.Column("created_by", sa.String()),
            sa.Column("created_at", sa.String()),
            sa.Column("last_test_at", sa.String()),
            sa.Column("last_test_ok", sa.Integer()),
            sa.UniqueConstraint("tenant_id", "name", name="uq_ai_provider_name"))
        op.create_index("ix_ai_provider_tenant", "ai_authoring_providers", ["tenant_id"])

    if not _has("ai_authoring_requests"):
        op.create_table(
            "ai_authoring_requests",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("request_id", sa.String(), nullable=False, unique=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("score_item_id", sa.Integer(), nullable=False),
            sa.Column("template_id", sa.Integer(), nullable=True),
            sa.Column("provider_id", sa.Integer(), nullable=False),
            sa.Column("model", sa.String()),
            sa.Column("payload", sa.Text()),
            sa.Column("payload_hash", sa.String(), nullable=False),
            sa.Column("status", sa.String(), server_default="pending"),
            sa.Column("error", sa.Text()),
            sa.Column("created_by", sa.String()),
            sa.Column("created_at", sa.String()),
            sa.Column("expires_at", sa.String()),
            sa.Column("result_chars", sa.Integer(), server_default="0"))
        op.create_index("ix_ai_req_tenant", "ai_authoring_requests", ["tenant_id", "status"])


def downgrade() -> None:
    for t in ("ai_authoring_requests", "ai_authoring_providers"):
        if _has(t):
            op.drop_table(t)
