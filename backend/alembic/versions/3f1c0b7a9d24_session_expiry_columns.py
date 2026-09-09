"""session_tokens 会话过期字段（Token 过期与刷新，roadmap 4.5）

Revision ID: 3f1c0b7a9d24
Revises: e7d3a91c4b2f
Create Date: 2026-09-09 11:05:00.000000

V1.0-36：此前会话 token 一经签发即永久有效（除登出/改密外无失效机制）。
新增两列支撑会话生命周期：
- expires_at   过期时刻（ISO 文本）；为空表示不强制过期（TTL=0 模式）。
- last_seen_at 最近一次成功认证时刻，滑动续期的基准。

两列均可空：存量会话保持 NULL，运行时按 created_at + TTL 兜底判过期，
不回填数据、不破坏在途会话。PostgreSQL / SQLite 双方言一致（String）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3f1c0b7a9d24'
down_revision: Union[str, Sequence[str], None] = 'e7d3a91c4b2f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('session_tokens', sa.Column('expires_at', sa.String(), nullable=True))
    op.add_column('session_tokens', sa.Column('last_seen_at', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('session_tokens', 'last_seen_at')
    op.drop_column('session_tokens', 'expires_at')
