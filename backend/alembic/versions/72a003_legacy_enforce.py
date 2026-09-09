"""7.2-E verify before enforcing NOT NULL and same-tenant parent FKs."""
from alembic import op
import sqlalchemy as sa
from legacy_tenant_migration import PARENTS, verify
revision = "72a003"
down_revision = "72a002"
branch_labels = depends_on = None


def upgrade():
    verify(op.get_bind())
    for name, parent in PARENTS.items():
        with op.batch_alter_table(name) as batch:
            batch.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
            if parent:
                batch.create_foreign_key(f"fk_{name}_parent_tenant", parent[1],
                                         [parent[0], "tenant_id"], ["id", "tenant_id"])


def downgrade():
    for name, parent in reversed(PARENTS.items()):
        with op.batch_alter_table(name) as batch:
            if parent:
                batch.drop_constraint(f"fk_{name}_parent_tenant", type_="foreignkey")
            batch.alter_column("tenant_id", existing_type=sa.Integer(), nullable=True)
