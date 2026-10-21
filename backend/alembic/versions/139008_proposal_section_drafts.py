"""proposal_section_drafts —— 外部执行端回传正文的暂存区

Revision ID: 139008
Revises: 139007
Create Date: 2026-10-21 23:20:00.000000

多执行端方案编写：外部执行端（WorkBuddy / 豆包 / 中转站 / 本地模型）
按平台任务包成文后回传的正文，先落入本表（PENDING）。

红线落地点：平台要求「人工接受后才写 SolutionContent」，
故回传正文绝不直接写入方案正文，必须经人工审核后再由 Assembly 落盘。

幂等：legacy 库可能已由 Base.metadata.create_all 建好该表，
      故建表/建索引前先检查存在性（打标后升级不得报 already exists）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '139008'
down_revision: Union[str, Sequence[str], None] = '139007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'proposal_section_drafts'
IDX_SECTION = 'ix_proposal_draft_tenant_section'
IDX_STATUS = 'ix_proposal_draft_status'


def _has_table(bind) -> bool:
    insp = sa.inspect(bind)
    return TABLE in insp.get_table_names()


def _has_index(bind, name: str) -> bool:
    insp = sa.inspect(bind)
    try:
        return any(ix.get('name') == name for ix in insp.get_indexes(TABLE))
    except Exception:  # noqa: BLE001  表不存在时索引查询会失败
        return False


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_table(bind):
        op.create_table(
            TABLE,
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'),
                      nullable=False),
            sa.Column('section_task_id', sa.Integer(),
                      sa.ForeignKey('proposal_section_tasks.section_task_id'),
                      nullable=False),
            sa.Column('content', sa.Text(), nullable=False),
            sa.Column('executor', sa.String(), nullable=True),
            sa.Column('status', sa.String(), nullable=True),
            sa.Column('content_hash', sa.String(), nullable=True),
            sa.Column('submitted_by', sa.Integer(), sa.ForeignKey('users.id'),
                      nullable=True),
            sa.Column('submitted_at', sa.DateTime(), nullable=True),
            sa.Column('reviewed_at', sa.DateTime(), nullable=True),
        )
    if not _has_index(bind, IDX_SECTION):
        op.create_index(IDX_SECTION, TABLE, ['tenant_id', 'section_task_id'])
    if not _has_index(bind, IDX_STATUS):
        op.create_index(IDX_STATUS, TABLE, ['tenant_id', 'status'])


def downgrade() -> None:
    bind = op.get_bind()
    if _has_index(bind, IDX_STATUS):
        op.drop_index(IDX_STATUS, table_name=TABLE)
    if _has_index(bind, IDX_SECTION):
        op.drop_index(IDX_SECTION, table_name=TABLE)
    if _has_table(bind):
        op.drop_table(TABLE)
