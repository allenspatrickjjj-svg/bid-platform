"""One-time system bootstrap and explicit tenant governance audit."""
from alembic import op
import sqlalchemy as sa

revision = "130001"
down_revision = "129001"
branch_labels = None
depends_on = None


def upgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "system_role_assignments" not in existing:
        op.create_table("system_role_assignments",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
            sa.Column("role_id", sa.Integer, sa.ForeignKey("roles.id"), nullable=False),
            sa.Column("created_at", sa.String, nullable=False),
            sa.UniqueConstraint("user_id", "role_id", name="uq_system_role_assignment"),
            sa.UniqueConstraint("role_id", name="uq_initial_system_role_owner"))
    if "tenant_governance_grants" not in existing:
        op.create_table("tenant_governance_grants",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.String, nullable=False),
            sa.UniqueConstraint("tenant_id", "user_id", name="uq_tenant_governor"))
    if "governance_events" not in existing:
        op.create_table("governance_events",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("action", sa.String, nullable=False),
            sa.Column("actor_user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id")),
            sa.Column("target_user_id", sa.Integer, sa.ForeignKey("users.id")),
            sa.Column("target_id", sa.Integer),
            sa.Column("reason", sa.Text),
            sa.Column("created_at", sa.String, nullable=False))


def downgrade():
    # 对称降级：移除本迁移创建的三张治理/审计表（与既有迁移的 downgrade 契约一致）。
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    for tbl in ("governance_events", "tenant_governance_grants",
                "system_role_assignments"):
        if tbl in existing:
            op.drop_table(tbl)
