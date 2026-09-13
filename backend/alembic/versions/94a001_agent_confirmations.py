"""Phase 9.4 — 写工具可信人工确认凭据（状态表 + append-only 审计表）。

Revision ID: 94a001
Revises: 104c002
Create Date: 2026-09-13

- ``agent_confirmations``：凭据状态（issued → consumed / expired / rejected），
  单次使用由服务层条件 UPDATE 保证；``arguments_json`` 是签发时刻的参数快照。
- ``agent_confirmation_events``：签发 / 消费 / 拒绝审计（append-only，永不更新删除）。

幂等：建表前 inspect 表集合；downgrade 对称删表（项目不变式：干净 checkout
可完整回滚）。
"""
from alembic import op
import sqlalchemy as sa


revision = "94a001"
down_revision = "104c002"
branch_labels = depends_on = None


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "agent_confirmations" not in tables:
        op.create_table(
            "agent_confirmations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("confirmation_id", sa.String(), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("principal_id", sa.Integer(), nullable=False),
            sa.Column("agent_id", sa.String(), nullable=False),
            sa.Column("tool_name", sa.String(), nullable=False),
            sa.Column("task_id", sa.String(), nullable=False),
            sa.Column("arguments_json", sa.Text(), nullable=False),
            sa.Column("status", sa.String(), nullable=False),
            sa.Column("issued_at", sa.String(), nullable=False),
            sa.Column("expires_at", sa.String(), nullable=False),
            sa.Column("consumed_at", sa.String(), nullable=True),
            sa.Column("request_id", sa.String(), nullable=True),
            sa.UniqueConstraint("confirmation_id", name="uq_agent_confirmation_id"),
            sa.CheckConstraint(
                "status IN ('issued', 'consumed', 'expired', 'rejected')",
                name="ck_agent_confirmation_status"),
        )
        op.create_index(
            "ix_agent_confirmation_principal", "agent_confirmations",
            ["tenant_id", "principal_id"])

    # batch/建表后重新 inspect（SQLite 建表在同一事务内可见，但保持与既有迁移一致的防御式风格）。
    tables = _existing_tables(bind)
    if "agent_confirmation_events" not in tables:
        op.create_table(
            "agent_confirmation_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("confirmation_id", sa.String(), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("principal_id", sa.Integer(), nullable=False),
            sa.Column("agent_id", sa.String(), nullable=False),
            sa.Column("tool_name", sa.String(), nullable=False),
            sa.Column("action", sa.String(), nullable=False),
            sa.Column("detail", sa.Text(), nullable=True),
            sa.Column("created_at", sa.String(), nullable=False),
            sa.CheckConstraint(
                "action IN ('issue', 'consume', 'reject')",
                name="ck_agent_confirmation_event_action"),
        )
        op.create_index(
            "ix_agent_confirmation_event_scope", "agent_confirmation_events",
            ["tenant_id", "principal_id"])
        op.create_index(
            "ix_agent_confirmation_event_confirmation", "agent_confirmation_events",
            ["confirmation_id"])


def downgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "agent_confirmation_events" in tables:
        op.drop_index("ix_agent_confirmation_event_confirmation",
                      table_name="agent_confirmation_events")
        op.drop_index("ix_agent_confirmation_event_scope",
                      table_name="agent_confirmation_events")
        op.drop_table("agent_confirmation_events")

    tables = _existing_tables(bind)
    if "agent_confirmations" in tables:
        op.drop_index("ix_agent_confirmation_principal",
                      table_name="agent_confirmations")
        op.drop_table("agent_confirmations")
