"""bid_opening_records —— 开标结果登记

Revision ID: 139010
Revises: 139009
Create Date: 2026-10-22 07:40:00.000000

记录开标阶段各投标单位的名称、报价与本项目名次，
用于后续竞争单位分析与检索。

幂等：legacy 库可能已由 Base.metadata.create_all 建好该表。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '139010'
down_revision: Union[str, Sequence[str], None] = '139009'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'bid_opening_records'
IDX_PROJECT = 'ix_bid_opening_tenant_project'
IDX_TENDER = 'ix_bid_opening_tenant_tender'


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
            sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'),
                      nullable=True),
            sa.Column('tender_id', sa.Integer(), sa.ForeignKey('tenders.id'),
                      nullable=True),
            sa.Column('competitor_name', sa.String(), nullable=False),
            sa.Column('quote_amount', sa.Float(), nullable=True),
            sa.Column('ranking', sa.Integer(), nullable=True),
            sa.Column('is_self', sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column('remark', sa.String(), nullable=True),
            sa.Column('recorded_by', sa.Integer(), sa.ForeignKey('users.id'),
                      nullable=True),
            sa.Column('recorded_at', sa.String(), nullable=True),
        )
    if not _has_index(bind, IDX_PROJECT):
        op.create_index(IDX_PROJECT, TABLE, ['tenant_id', 'project_id'])
    if not _has_index(bind, IDX_TENDER):
        op.create_index(IDX_TENDER, TABLE, ['tenant_id', 'tender_id'])


def downgrade() -> None:
    bind = op.get_bind()
    if _has_index(bind, IDX_TENDER):
        op.drop_index(IDX_TENDER, table_name=TABLE)
    if _has_index(bind, IDX_PROJECT):
        op.drop_index(IDX_PROJECT, table_name=TABLE)
    if _has_table(bind):
        op.drop_table(TABLE)
