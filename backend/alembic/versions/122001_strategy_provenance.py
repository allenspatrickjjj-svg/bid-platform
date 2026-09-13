"""Phase 12.2 — Strategy Provenance（策略来源追溯，五表各加三列）。

Revision ID: 122001
Revises: 94a001
Create Date: 2026-09-13

- ``tender_strategies`` / ``opportunities`` / ``risks`` / ``strengths`` / ``weaknesses``
  各新增：
  - ``source_type``：来源类型枚举（human / tender_analysis / score_item /
    capability / knowledge / ai_recommendation），默认 ``human``（存量行回填）；
  - ``source_ref``：来源引用说明（可空自由文本）；
  - ``created_by``：创建者标识（可空）。

纪律（Phase 12.2 范围，见 docs/phase-12-strategy-discovery.md）：
- 不加新表（表数零漂移，pg_smoke 56 不变）；枚举校验在服务层（与
  competitive_strategy / level 同范式，不设 DB CHECK）。
- 幂等：加列前 inspect 列集合；downgrade 对称删列（干净 checkout 可完整回滚）。
"""
from alembic import op
import sqlalchemy as sa


revision = "122001"
down_revision = "94a001"
branch_labels = depends_on = None

_PROVENANCE_TABLES = (
    "tender_strategies",
    "opportunities",
    "risks",
    "strengths",
    "weaknesses",
)


def _columns_of(bind, table: str) -> set:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    for table in _PROVENANCE_TABLES:
        cols = _columns_of(bind, table)
        if "source_type" not in cols:
            # server_default 回填存量行为 human（此后由 ORM default 接管）。
            op.add_column(table, sa.Column(
                "source_type", sa.String(), nullable=False,
                server_default="human"))
        if "source_ref" not in cols:
            op.add_column(table, sa.Column("source_ref", sa.String(), nullable=True))
        if "created_by" not in cols:
            op.add_column(table, sa.Column("created_by", sa.String(), nullable=True))


def downgrade():
    bind = op.get_bind()
    for table in _PROVENANCE_TABLES:
        cols = _columns_of(bind, table)
        if "created_by" in cols:
            op.drop_column(table, "created_by")
        if "source_ref" in cols:
            op.drop_column(table, "source_ref")
        if "source_type" in cols:
            op.drop_column(table, "source_type")
