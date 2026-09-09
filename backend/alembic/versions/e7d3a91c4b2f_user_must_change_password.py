"""users.must_change_password（首登强制改密）

Revision ID: e7d3a91c4b2f
Revises: c7b88dfaf62e
Create Date: 2026-09-09 10:59:00.000000

V1.0-35：新增「首次登录 / 被管理员重置密码后必须修改密码」标记。
- NOT NULL，默认 false：存量用户与 dev 演示账号不受影响，无需数据回填。
- PostgreSQL / SQLite 双方言：server_default 渲染为 false（两库均支持）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7d3a91c4b2f'
down_revision: Union[str, Sequence[str], None] = 'c7b88dfaf62e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column(
            'must_change_password',
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column('users', 'must_change_password')
