"""quote_items：供应商报价维度（PR-01）

既有 quote_items 只有人工成本，缺「哪个供应商报的、交期、有效期」。
本迁移只加 4 个可空列，不动既有金额与版本逻辑；归属沿用 provenance。
"""
from alembic import op
import sqlalchemy as sa

revision = "144014"
down_revision = "144013"
branch_labels = None
depends_on = None

TABLE = "quote_items"
COLS = {
    "supplier_id": sa.Integer(),
    "lead_time_days": sa.Integer(),
    "quote_valid_until": sa.String(),
    "supplier_quote_ref": sa.String(),
}
PROV = "schema_column_provenance"


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _cols() -> set:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns(TABLE)}


def upgrade() -> None:
    existing = _cols()
    for name, typ in COLS.items():
        if name not in existing:
            op.add_column(TABLE, sa.Column(name, typ, nullable=True))
    if PROV in _tables():
        for name in COLS:
            op.execute(sa.text(
                f"INSERT INTO {PROV}(revision, object_type, object_name) "
                "VALUES (:r,'column',:n) ON CONFLICT DO NOTHING").bindparams(r=revision, n=name))


def downgrade() -> None:
    bind = op.get_bind()
    if PROV not in _tables():
        raise RuntimeError("拒绝降级：缺少归属记录，无法证明列由 144014 添加")
    used = bind.execute(sa.text(
        f"SELECT COUNT(*) FROM {TABLE} WHERE supplier_id IS NOT NULL "
        "OR lead_time_days IS NOT NULL OR quote_valid_until IS NOT NULL")).scalar()
    if used:
        raise RuntimeError(f"拒绝降级：{used} 条报价已带供应商数据（正式依据）")
    owned = {r[0] for r in bind.execute(sa.text(
        f"SELECT object_name FROM {PROV} WHERE revision=:r AND object_type='column'")
        .bindparams(r=revision))}
    for name in COLS:
        if name in _cols() and name in owned:
            op.drop_column(TABLE, name)
    op.execute(sa.text(f"DELETE FROM {PROV} WHERE revision=:r").bindparams(r=revision))
