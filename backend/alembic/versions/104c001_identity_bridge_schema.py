"""Phase 10.4-C nullable User-to-TenantUser identity bridge foundation."""

from alembic import op
import sqlalchemy as sa


revision = "104c001"
down_revision = "81a001"
branch_labels = depends_on = None


def _constraint_columns(items):
    """唯一约束的列组合（``get_unique_constraints`` 用 ``column_names``）。"""
    return {tuple(item.get("column_names") or ()) for item in items}


def _foreign_key_columns(items):
    """外键的列组合（``get_foreign_keys`` 用 ``constrained_columns``）。

    注意：两者键名不同，用错会让幂等守卫恒判「缺失」而每次重建约束。
    """
    return {tuple(item.get("constrained_columns") or ()) for item in items}


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    tenant_user_uniques = _constraint_columns(
        inspector.get_unique_constraints("tenant_users"))
    if ("id", "tenant_id") not in tenant_user_uniques:
        with op.batch_alter_table("tenant_users") as batch:
            batch.create_unique_constraint(
                "uq_tenant_user_id_tenant", ["id", "tenant_id"])

    # Re-inspect after SQLite batch recreation before altering the bridge table.
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns(
        "legacy_user_memberships")}
    uniques = _constraint_columns(
        inspector.get_unique_constraints("legacy_user_memberships"))
    foreign_keys = _foreign_key_columns(
        inspector.get_foreign_keys("legacy_user_memberships"))

    with op.batch_alter_table("legacy_user_memberships") as batch:
        if "tenant_user_id" not in columns:
            batch.add_column(sa.Column("tenant_user_id", sa.Integer(), nullable=True))
        if ("tenant_user_id",) not in uniques:
            batch.create_unique_constraint(
                "uq_legacy_membership_tenant_user", ["tenant_user_id"])
        if ("tenant_user_id", "tenant_id") not in foreign_keys:
            batch.create_foreign_key(
                "fk_legacy_membership_tenant_user_tenant",
                "tenant_users",
                ["tenant_user_id", "tenant_id"],
                ["id", "tenant_id"],
            )


def downgrade():
    # Rollout rollback is feature-flag based. Keep the nullable bridge and all
    # historical bindings instead of performing a destructive schema downgrade.
    pass
