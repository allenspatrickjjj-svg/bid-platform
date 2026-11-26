"""quote_versions：人工选定报价单（PR-02）

报价锁定只能证明"这一版被锁了"，不能证明"选了哪家供应商"。
本迁移补 4 列，锁定后仍保留选择依据。
"""
from alembic import op
import sqlalchemy as sa

revision = "144015"
down_revision = "144014"
branch_labels = None
depends_on = None

TABLE = "quote_versions"
COLS = {"chosen_item_id": sa.Integer(), "chosen_reason": sa.Text(),
        "chosen_by": sa.String(), "chosen_at": sa.String()}
PROV = "schema_column_provenance"


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _cols() -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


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
        raise RuntimeError("拒绝降级：缺少归属记录")
    used = bind.execute(sa.text(
        f"SELECT COUNT(*) FROM {TABLE} WHERE chosen_item_id IS NOT NULL")).scalar()
    if used:
        raise RuntimeError(f"拒绝降级：{used} 个版本已有选定供应商（正式依据）")
    owned = {r[0] for r in bind.execute(sa.text(
        f"SELECT object_name FROM {PROV} WHERE revision=:r AND object_type='column'")
        .bindparams(r=revision))}
    for name in COLS:
        if name in _cols() and name in owned:
            op.drop_column(TABLE, name)
    op.execute(sa.text(f"DELETE FROM {PROV} WHERE revision=:r").bindparams(r=revision))
