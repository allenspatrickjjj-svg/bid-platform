"""execution_checkpoints —— 执行检查点本体持久化

Revision ID: 144034
Revises: 144033
Create Date: 2026-12-10

背景（REPAIR-47A-35）
    ``ExecutionCheckpoint`` 的四个方法此前全是桩：
    ``save_checkpoint`` 只返回内存 dict、``load_checkpoint`` 返回伪造检查点
    （节点全空、``created_at`` 为当前时间）、``list_checkpoints`` 恒 ``[]``、
    ``delete_checkpoint`` 恒 ``True``。崩溃恢复因此**从未真正可用**。

    47A-32 只解决了「检查点审计事件落库」（``ai_execution_events`` 的
    ``CHECKPOINT_SAVED``），审计行证明「保存被调用过」，但检查点本体不存在。
    本迁移补上本体存储。

设计
    * ``checkpoint_id`` 唯一：业务主键，也是审计事件 ``event_id`` 的前缀；
    * 同一 ``execution_id`` 允许多条 —— 崩溃恢复需要历史序列，
      「最新」按自增 ``id`` 倒序判定（单调、跨方言一致、无需额外时钟）；
    * ``tenant_id`` 非空外键 + 索引，所有读写强制租户过滤；
    * 节点集合用 JSON **文本**（``*_json``），避免方言 JSON 类型差异；
    * 物理删除：检查点属运行态数据，合规留痕在 ``ai_execution_events``。

幂等
    历史库可能已由 ``Base.metadata.create_all`` 建好该表（dev/测试路径），
    因此 ``upgrade`` 先探测表是否存在；``downgrade`` 同样幂等。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '144034'
down_revision: Union[str, Sequence[str], None] = '144033'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'execution_checkpoints'
IDX_EXECUTION = 'ix_execution_checkpoint_execution'
IDX_TENANT = 'ix_execution_checkpoint_tenant'


def _has_table(bind) -> bool:
    return TABLE in sa.inspect(bind).get_table_names()


def _has_index(bind, name: str) -> bool:
    if not _has_table(bind):
        return False
    try:
        return any(ix.get('name') == name
                   for ix in sa.inspect(bind).get_indexes(TABLE))
    except Exception:  # noqa: BLE001
        return False


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_table(bind):
        op.create_table(
            TABLE,
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('checkpoint_id', sa.String(), nullable=False, unique=True),
            sa.Column('execution_id', sa.String(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'),
                      nullable=False),
            sa.Column('graph_id', sa.String(), nullable=False),
            sa.Column('completed_nodes_json', sa.Text(), nullable=False,
                      server_default='[]'),
            sa.Column('pending_nodes_json', sa.Text(), nullable=False,
                      server_default='[]'),
            sa.Column('failed_nodes_json', sa.Text(), nullable=False,
                      server_default='{}'),
            sa.Column('context_snapshot_id', sa.String(), nullable=True),
            sa.Column('status', sa.String(), nullable=False,
                      server_default='saved'),
            sa.Column('created_at', sa.String(), nullable=False),
        )
    if not _has_index(bind, IDX_EXECUTION):
        op.create_index(IDX_EXECUTION, TABLE, ['execution_id', 'id'])
    if not _has_index(bind, IDX_TENANT):
        op.create_index(IDX_TENANT, TABLE, ['tenant_id', 'id'])


def downgrade() -> None:
    bind = op.get_bind()
    if not _has_table(bind):
        return
    for name in (IDX_TENANT, IDX_EXECUTION):
        if _has_index(bind, name):
            op.drop_index(name, table_name=TABLE)
    op.drop_table(TABLE)
