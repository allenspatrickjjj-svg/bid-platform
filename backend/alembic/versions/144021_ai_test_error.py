"""记录 Provider 连接失败原因（AI_PROVIDER_CONNECT_01）。"""
from alembic import op
import sqlalchemy as sa

revision = "144021"
down_revision = "144020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("ai_authoring_providers")}
    if "last_test_error" not in cols:
        op.add_column("ai_authoring_providers", sa.Column("last_test_error", sa.String()))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("ai_authoring_providers")}
    if "last_test_error" in cols:
        op.drop_column("ai_authoring_providers", "last_test_error")
