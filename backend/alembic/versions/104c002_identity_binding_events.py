"""Phase 10.4-D — 绑定溯源列与 append-only 绑定审计表。"""

from alembic import op
import sqlalchemy as sa


revision = "104c002"
down_revision = "104c001"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()

    inspector = sa.inspect(bind)
    columns = {item["name"]
               for item in inspector.get_columns("legacy_user_memberships")}
    foreign_keys = {tuple(item.get("constrained_columns") or ())
                    for item in inspector.get_foreign_keys("legacy_user_memberships")}
    with op.batch_alter_table("legacy_user_memberships") as batch:
        if "bridge_bound_at" not in columns:
            batch.add_column(sa.Column("bridge_bound_at", sa.String(), nullable=True))
        if "bridge_bound_by" not in columns:
            batch.add_column(sa.Column("bridge_bound_by", sa.Integer(), nullable=True))
        # 与 models.py 声明保持一致：签发者必须是已存在的 legacy User。
        # 无此约束会让迁移产出的 schema 与 create_all 产出的 schema 漂移。
        if ("bridge_bound_by",) not in foreign_keys:
            batch.create_foreign_key(
                "fk_legacy_membership_bridge_bound_by",
                "users", ["bridge_bound_by"], ["id"])

    # batch_alter_table 在 SQLite 上会重建表，重新 inspect 后再判断建表。
    inspector = sa.inspect(bind)
    if "identity_binding_events" in inspector.get_table_names():
        return

    op.create_table(
        "identity_binding_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("membership_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("tenant_user_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["membership_id"], ["legacy_user_memberships.id"],
            name="fk_identity_binding_event_membership"),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"],
            name="fk_identity_binding_event_actor"),
        sa.CheckConstraint(
            "action IN ('bind', 'revoke')", name="ck_identity_binding_action"),
    )
    op.create_index(
        "ix_identity_binding_scope", "identity_binding_events",
        ["user_id", "tenant_id"])


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # 反向新增的审计表。downgrade base 必须清空全部业务表（项目不变式：
    # 干净 checkout 可完整回滚）；生产回滚走功能开关，不会真正执行
    # `alembic downgrade`，故审计数据不会在运行环境丢失。
    if "identity_binding_events" in inspector.get_table_names():
        op.drop_table("identity_binding_events")

    # 反向 legacy_user_memberships 上的溯源列及其外键，使 up/down 对称。
    columns = {item["name"] for item in inspector.get_columns(
        "legacy_user_memberships")}
    foreign_keys = {tuple(item.get("constrained_columns") or ())
                    for item in inspector.get_foreign_keys(
                        "legacy_user_memberships")}
    with op.batch_alter_table("legacy_user_memberships") as batch:
        if ("bridge_bound_by",) in foreign_keys:
            batch.drop_constraint(
                "fk_legacy_membership_bridge_bound_by", type_="foreignkey")
        if "bridge_bound_by" in columns:
            batch.drop_column("bridge_bound_by")
        if "bridge_bound_at" in columns:
            batch.drop_column("bridge_bound_at")
