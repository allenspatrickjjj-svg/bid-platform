"""projects.bid_ceiling —— 拦标价 / 最高限价（万元）

Revision ID: 139009
Revises: 139008
Create Date: 2026-10-22 07:25:00.000000

项目基础信息新增「拦标价」：招标文件常见的最高限价/控制价，
与项目预算（budget）不同——前者是报价上限，后者是项目总投资估算。
智能解析（粘贴招标文本自动填表）会把该项单独抽取，故需独立字段。

幂等：legacy 库可能已由 Base.metadata.create_all 建好该列。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '139009'
down_revision: Union[str, Sequence[str], None] = '139008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'projects'
COLUMN = 'bid_ceiling'


def _has_column(bind) -> bool:
    insp = sa.inspect(bind)
    if TABLE not in insp.get_table_names():
        return False
    return COLUMN in {c['name'] for c in insp.get_columns(TABLE)}


def upgrade() -> None:
    if not _has_column(op.get_bind()):
        op.add_column(TABLE, sa.Column(COLUMN, sa.Float(), nullable=True))


def downgrade() -> None:
    if _has_column(op.get_bind()):
        op.drop_column(TABLE, COLUMN)
