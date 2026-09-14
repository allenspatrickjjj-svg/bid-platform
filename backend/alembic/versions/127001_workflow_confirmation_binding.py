"""Phase 10.4-G2 — 确认凭据扩展工作流绑定字段（ADR 决策2）。

Revision ID: 127001
Revises: 126001

为 ``agent_confirmations`` 增加三个【可空】工作流绑定列与复合索引，使
写工具的确认凭据可绑定到「哪个 workflow 定义 / 哪次运行 / 哪个节点」：

- ``workflow_definition_hash``（String, nullable）：签发时刻的 workflow 定义哈希；
- ``workflow_run_id``（String, nullable）：本次运行 run_id；
- ``workflow_node_id``（String, nullable）：目标节点 node_id；
- 索引 ``ix_agent_confirmation_workflow``(tenant_id, workflow_run_id, workflow_node_id)。

普通（非 workflow）确认三列为 NULL，历史/已消费凭据**不回填**。

不改变业务表数（仍为 58；仅给既有表加列，不新增表）。
幂等：加列/建索引前 inspect；downgrade 对称删索引 + 删列。
"""
from alembic import op
import sqlalchemy as sa


revision = "127001"
down_revision = "126001"
branch_labels = depends_on = None

_TABLE = "agent_confirmations"
_INDEX = "ix_agent_confirmation_workflow"
_NEW_COLS = ("workflow_definition_hash", "workflow_run_id", "workflow_node_id")


def _existing_columns(bind) -> set:
    return {c["name"] for c in sa.inspect(bind).get_columns(_TABLE)}


def _existing_indexes(bind) -> set:
    return {ix["name"] for ix in sa.inspect(bind).get_indexes(_TABLE)}


def upgrade():
    bind = op.get_bind()
    cols = _existing_columns(bind)
    if "workflow_definition_hash" not in cols:
        op.add_column(_TABLE, sa.Column("workflow_definition_hash", sa.String(), nullable=True))
    if "workflow_run_id" not in cols:
        op.add_column(_TABLE, sa.Column("workflow_run_id", sa.String(), nullable=True))
    if "workflow_node_id" not in cols:
        op.add_column(_TABLE, sa.Column("workflow_node_id", sa.String(), nullable=True))
    if _INDEX not in _existing_indexes(bind):
        op.create_index(
            _INDEX, _TABLE,
            ["tenant_id", "workflow_run_id", "workflow_node_id"],
        )


def downgrade():
    bind = op.get_bind()
    if _INDEX in _existing_indexes(bind):
        op.drop_index(_INDEX, table_name=_TABLE)
    cols = _existing_columns(bind)
    for col in ("workflow_node_id", "workflow_run_id", "workflow_definition_hash"):
        if col in cols:
            op.drop_column(_TABLE, col)
