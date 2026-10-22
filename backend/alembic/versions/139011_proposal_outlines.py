"""proposal_outlines —— 章节编写思路与框架大纲

Revision ID: 139011
Revises: 139010
Create Date: 2026-10-22 13:30:00.000000

支撑流程：项目基础信息 → 各评分点编写思路与框架大纲（平台生成、人工改）
→ 作为任务包交给任意执行端编写方案。

幂等：legacy 库可能已由 Base.metadata.create_all 建好该表。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '139011'
down_revision: Union[str, Sequence[str], None] = '139010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'proposal_outlines'
UQ = 'uq_proposal_outline_per_plan_section'
IDX = 'ix_proposal_outline_tenant_plan'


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
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'),
                      nullable=False),
            sa.Column('plan_id', sa.Integer(),
                      sa.ForeignKey('proposal_generation_plans.plan_id'),
                      nullable=False),
            sa.Column('section_type', sa.String(), nullable=False),
            sa.Column('score_item_ids', sa.JSON(), nullable=True),
            sa.Column('thinking', sa.Text(), nullable=True),
            sa.Column('outline', sa.Text(), nullable=True),
            sa.Column('status', sa.String(), nullable=True),
            sa.Column('generated_at', sa.DateTime(), nullable=True),
            sa.Column('confirmed_by', sa.Integer(), sa.ForeignKey('users.id'),
                      nullable=True),
            sa.Column('confirmed_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.UniqueConstraint('plan_id', 'section_type',
                                name=UQ),
        )
    if not _has_index(bind, IDX):
        op.create_index(IDX, TABLE, ['tenant_id', 'plan_id'])


def downgrade() -> None:
    bind = op.get_bind()
    if _has_index(bind, IDX):
        op.drop_index(IDX, table_name=TABLE)
    if _has_table(bind):
        op.drop_table(TABLE)
