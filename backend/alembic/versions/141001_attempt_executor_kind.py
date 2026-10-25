"""D-01（Phase 49）— 执行者类型列：platform | external。

Revision ID: 141001
Revises: 140003
Create Date: 2026-10-25

背景：用户裁决「引入真实内置 executor」（docs/authorization-decisions-v1.2.md D-01）。
约束 2 要求**必须区分执行者**，禁止把平台执行伪装成外部回传，故在
``external_execution_attempts`` 上增加 ``executor_kind``（默认 ``external``，
既有行保持原语义）。

幂等：先 inspect 列集合，已存在则跳过；downgrade 对称删列（SQLite 需 batch 模式）。
"""
from alembic import op
import sqlalchemy as sa


revision = "141001"
down_revision = "140003"
branch_labels = depends_on = None

TABLE = "external_execution_attempts"
COLUMN = "executor_kind"


def _columns(bind) -> set:
    insp = sa.inspect(bind)
    if TABLE not in set(insp.get_table_names()):
        return set()
    return {c["name"] for c in insp.get_columns(TABLE)}


def upgrade():
    bind = op.get_bind()
    cols = _columns(bind)
    if not cols or COLUMN in cols:
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column(COLUMN, sa.String(), nullable=False,
                                   server_default="external"))


def downgrade():
    bind = op.get_bind()
    cols = _columns(bind)
    if COLUMN not in cols:
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column(COLUMN)
