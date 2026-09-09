"""7.2-C/D deterministic backfill and verification in one transaction."""
from alembic import op
from legacy_tenant_migration import backfill
revision = "72a002"
down_revision = "72a001"
branch_labels = depends_on = None


def upgrade():
    backfill(op.get_bind())


def downgrade():
    # Retain all ownership; the expanded schema is compatible with the prior app.
    pass
