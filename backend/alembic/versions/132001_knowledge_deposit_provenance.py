"""Phase 28 — Knowledge Deposit 溯源字段 + 去重唯一约束。

为 knowledge_documents 增加正式沉淀所需的 provenance 字段，使「已确认终稿」
沉淀可追溯到：tenant / solution / accepted final version / originating job /
accepted human principal / source digest。并加 (tenant_id, solution_id,
final_version) 唯一约束，保证同一终稿只沉淀一次（去重/幂等硬保证）。

跨方言：SQLite 不支持 ALTER 增加约束 → 走 batch_alter_table（copy-and-move）；
PostgreSQL 原生支持 → 直写 DDL（避免 batch 在 PG 上的表重建开销）。
"""
from alembic import op
import sqlalchemy as sa


revision = "132001"
down_revision = "131001"
branch_labels = None
depends_on = None

_NEW_COLUMNS = (
    ("solution_id", sa.Integer),
    ("final_version", sa.Integer),
    ("originating_job_id", sa.Integer),
    ("accepted_by", sa.String),
    ("provenance", sa.Text),
    ("source_digest", sa.String),
)
_UQ_COLUMNS = ["tenant_id", "solution_id", "final_version"]
_UQ_NAME = "uq_kb_accepted_final"


def _state(bind):
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("knowledge_documents")}
    constraints = {u["name"] for u in inspector.get_unique_constraints(
        "knowledge_documents")}
    return cols, constraints


def upgrade():
    bind = op.get_bind()
    cols, constraints = _state(bind)
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("knowledge_documents") as batch:
            for name, col in _NEW_COLUMNS:
                if name not in cols:
                    batch.add_column(sa.Column(name, col, nullable=True))
            if _UQ_NAME not in constraints:
                batch.create_unique_constraint(_UQ_NAME, _UQ_COLUMNS)
    else:
        for name, col in _NEW_COLUMNS:
            if name not in cols:
                op.add_column("knowledge_documents", sa.Column(name, col, nullable=True))
        if _UQ_NAME not in constraints:
            op.create_unique_constraint(_UQ_NAME, "knowledge_documents", _UQ_COLUMNS)


def downgrade():
    bind = op.get_bind()
    cols, constraints = _state(bind)
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("knowledge_documents") as batch:
            if _UQ_NAME in constraints:
                batch.drop_constraint(_UQ_NAME, type_="unique")
            for name, _ in _NEW_COLUMNS:
                if name in cols:
                    batch.drop_column(name)
    else:
        if _UQ_NAME in constraints:
            op.drop_constraint(_UQ_NAME, "knowledge_documents", type_="unique")
        for name, _ in _NEW_COLUMNS:
            if name in cols:
                op.drop_column("knowledge_documents", name)
