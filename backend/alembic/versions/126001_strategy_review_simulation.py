"""Phase 12.6 — Review/Score-Simulation 策略维度：ScoreSimulation 增加 strategy_impact 列。

Revision ID: 126001
Revises: 125001

ScoreSimulation 增加 ``strategy_impact``（Text，可空）：存储「策略执行前 / 后」预估
JSON（只读消费已批准策略快照）。不改变业务表数（仍为 58；仅给既有表加列）。

幂等：加列前 inspect 列集合；downgrade 对称删列。
"""
from alembic import op
import sqlalchemy as sa


revision = "126001"
down_revision = "125001"
branch_labels = depends_on = None


def _existing_columns(bind, table: str) -> set:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    if "strategy_impact" in _existing_columns(bind, "score_simulations"):
        return
    op.add_column(
        "score_simulations",
        sa.Column("strategy_impact", sa.Text(), nullable=True),
    )


def downgrade():
    bind = op.get_bind()
    if "strategy_impact" not in _existing_columns(bind, "score_simulations"):
        return
    op.drop_column("score_simulations", "strategy_impact")
