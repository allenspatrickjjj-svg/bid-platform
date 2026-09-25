"""Phase 34.8 SEAL — 解除 SubmissionSnapshot 对 legacy Project 的强制依赖。

Frozen Phase 32 invariant：no new business workflow may create legacy Project rows。
Phase 34 报价快照复用 Phase 22–24 的 ``submission_snapshots`` /
``product_quote_snapshots`` 表，但其**canonical ownership** 是
``(tenant_id, quote_version_id)``；legacy ``project_id`` 仅是兼容回指，并非
归属标识。将两表的 ``project_id`` 改为可空，即可在创建报价快照时**不再隐式写入
legacy Project 行**（即本次封板 blocker），且不破坏仍携带 project_id 的 Phase
22–24 快照。

Additive：仅放宽两个既有列的 NOT NULL；无新表、无数据重写，DESTROY=0。
downgrade 恢复 NOT NULL（仅当无 NULL 行时安全）。
"""
from alembic import op
import sqlalchemy as sa

revision = "135002"
down_revision = "135001"
branch_labels = None
depends_on = None

_TARGETS = (
    ("submission_snapshots", "project_id"),
    ("product_quote_snapshots", "project_id"),
)


def _col_nullable(bind, table: str, column: str):
    try:
        for c in sa.inspect(bind).get_columns(table):
            if c["name"] == column:
                return bool(c["nullable"])
    except Exception:
        return None
    return None


def _alter(bind, table: str, column: str, nullable: bool):
    # PG 原生 ALTER COLUMN 廉价可靠；SQLite 不支持 ALTER COLUMN → 退回 batch 重建。
    try:
        op.alter_column(table, column, nullable=nullable)
    except Exception:
        with op.batch_alter_table(table) as batch_op:
            batch_op.alter_column(column, type_=sa.Integer, nullable=nullable)


def upgrade():
    bind = op.get_bind()
    for table, column in _TARGETS:
        if _col_nullable(bind, table, column):
            continue  # 已可空（幂等）
        _alter(bind, table, column, nullable=True)


def downgrade():
    bind = op.get_bind()
    for table, column in _TARGETS:
        if not _col_nullable(bind, table, column):
            continue  # 已非空（幂等）
        _alter(bind, table, column, nullable=False)
