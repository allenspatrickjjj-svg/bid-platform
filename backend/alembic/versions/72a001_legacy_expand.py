"""7.2-B additive legacy tenant ownership, nullable during backfill."""
from alembic import op
import sqlalchemy as sa
from legacy_tenant_migration import PARENTS
revision = "72a001"
down_revision = "3f1c0b7a9d24"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()
    for name in PARENTS:
        inspector = sa.inspect(bind)
        columns = {c["name"] for c in inspector.get_columns(name)}
        foreign_keys = {tuple(fk["constrained_columns"])
                        for fk in inspector.get_foreign_keys(name)}
        unique_columns = {tuple(uq["column_names"])
                          for uq in inspector.get_unique_constraints(name)}
        index_columns = {tuple(idx["column_names"])
                         for idx in inspector.get_indexes(name)}
        with op.batch_alter_table(name) as batch:
            if "tenant_id" not in columns:
                batch.add_column(sa.Column("tenant_id", sa.Integer(), nullable=True))
            if ("tenant_id",) not in foreign_keys:
                batch.create_foreign_key(f"fk_{name}_tenant", "tenants", ["tenant_id"], ["id"])
            if ("tenant_id",) not in index_columns:
                batch.create_index(f"ix_{name}_tenant_id", ["tenant_id"])
            if not any(set(cols) == {"id", "tenant_id"} and len(cols) == 2
                       for cols in unique_columns):
                batch.create_unique_constraint(f"uq_{name}_id_tenant", ["id", "tenant_id"])

    if not sa.inspect(bind).has_table("legacy_user_memberships"):
        op.create_table("legacy_user_memberships",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("role_code", sa.String(), nullable=False, server_default="member"),
            sa.UniqueConstraint("user_id", "tenant_id", name="uq_legacy_user_tenant"),
            sa.CheckConstraint("role_code = 'member'", name="ck_legacy_membership_no_admin"))
        op.create_index("ix_legacy_membership_tenant", "legacy_user_memberships", ["tenant_id"])


def downgrade():
    # Do not discard populated ownership. Recovery uses the verified pre-migration backup.
    conn = op.get_bind()
    for name in PARENTS:
        if conn.execute(sa.text(f'SELECT count(*) FROM "{name}" WHERE tenant_id IS NOT NULL')).scalar():
            raise RuntimeError("Ownership is populated; restore verified backup instead of destructive downgrade")
    if conn.execute(sa.text("SELECT count(*) FROM legacy_user_memberships")).scalar():
        raise RuntimeError("Memberships are populated; destructive downgrade refused")
    op.drop_table("legacy_user_memberships")
    for name in reversed(PARENTS):
        with op.batch_alter_table(name) as batch:
            batch.drop_index(f"ix_{name}_tenant_id")
            batch.drop_constraint(f"fk_{name}_tenant", type_="foreignkey")
            batch.drop_constraint(f"uq_{name}_id_tenant", type_="unique")
            batch.drop_column("tenant_id")
