"""scheme_modules: 正文与业务版本（含可验证的迁移归属）

TP-03：降级只删除**有归属证据**由本迁移创建的列。

归属记录落在独立小表 ``schema_column_provenance``（不污染业务表、不改历史迁移）：
    revision | object_type | object_name | created_at
升级时：列不存在 → 建列 + 记 ``created``；列已存在且兼容 → 记 ``preexisting``；
列已存在但不兼容 → RuntimeError（不当作兼容字段）。
降级时：只删 ``created`` 且无业务数据的列；归属未知/已有正文 → 明确失败。
"""
from alembic import op
import sqlalchemy as sa

revision = "144010"
down_revision = "144009"
branch_labels = None
depends_on = None

TABLE = "scheme_modules"
PROVENANCE = "schema_column_provenance"
EXPECTED = {
    "content": (sa.Text, True),
    "version": (sa.Integer, False),
    "updated_at": (sa.String, True),
    "applied_at": (sa.String, True),
}
_ALIAS = {
    "String": {"STRING", "VARCHAR"},
    "Text": {"TEXT", "CLOB"},
    "Integer": {"INTEGER", "INT"},
}


def _bind():
    return op.get_bind()


def _columns() -> dict:
    return {c["name"]: c for c in sa.inspect(_bind()).get_columns(TABLE)}


def _compatible(name: str, col: dict) -> bool:
    expected_type, expected_nullable = EXPECTED[name]
    allowed = _ALIAS.get(expected_type.__name__, {expected_type.__name__.upper()})
    type_ok = type(col.get("type")).__name__.upper() in allowed
    nullable_ok = bool(col.get("nullable", True)) == expected_nullable
    return type_ok and nullable_ok


def _ensure_provenance_table() -> None:
    op.execute(sa.text(f"""
        CREATE TABLE IF NOT EXISTS {PROVENANCE} (
            revision VARCHAR(32) NOT NULL,
            object_type VARCHAR(32) NOT NULL,
            object_name VARCHAR(160) NOT NULL,
            created_at VARCHAR(32) NULL,
            PRIMARY KEY (revision, object_type, object_name)
        )
    """))


def _mark(object_type: str, object_name: str) -> None:
    op.execute(
        sa.text(
            f"INSERT INTO {PROVENANCE}(revision, object_type, object_name) "
            "VALUES (:r, :t, :n) ON CONFLICT DO NOTHING"
        ).bindparams(r=revision, t=object_type, n=object_name)
    )


def _owned(name: str) -> bool:
    row = _bind().execute(
        sa.text(
            f"SELECT 1 FROM {PROVENANCE} WHERE revision=:r AND object_type='column' "
            "AND object_name=:n"
        ).bindparams(r=revision, n=f"{TABLE}.{name}")
    ).first()
    return row is not None


def upgrade() -> None:
    existing = _columns()
    _ensure_provenance_table()
    for name, (coltype, nullable) in EXPECTED.items():
        if name in existing:
            if not _compatible(name, existing[name]):
                raise RuntimeError(
                    f"{TABLE}.{name} 已存在但 schema 不兼容："
                    f"type={existing[name].get('type')!r} "
                    f"nullable={existing[name].get('nullable')!r}"
                )
            _mark("preexisting", f"{TABLE}.{name}")
            continue
        kwargs = {"nullable": nullable}
        if name == "version":
            kwargs["server_default"] = "0"
        op.add_column(TABLE, sa.Column(name, coltype(), **kwargs))
        _mark("column", f"{TABLE}.{name}")


def downgrade() -> None:
    bind = _bind()
    insp = sa.inspect(bind)
    if PROVENANCE not in insp.get_table_names():
        raise RuntimeError(
            "拒绝降级：缺少 schema_column_provenance 归属记录，无法证明列由 144010 创建。"
        )
    existing = _columns()
    owned = [c for c in EXPECTED if c in existing and _owned(c)]
    if not owned:
        return  # 无本迁移创建的列（全部预存在）→ 安全 no-op
    if "content" not in existing:
        raise RuntimeError("拒绝降级：content 列不存在但存在归属记录，状态不一致。")
    rows = bind.execute(
        sa.text(f"SELECT COUNT(*) FROM {TABLE} WHERE content IS NOT NULL")
    ).scalar()
    if rows:
        raise RuntimeError(
            f"拒绝降级：{TABLE}.content 有 {rows} 行正文数据；"
            "降级会丢失正式方案内容，请先导出或人工确认。"
        )
    for name in ("applied_at", "updated_at", "version", "content"):
        if name in owned:
            with op.batch_alter_table(TABLE) as batch:
                batch.drop_column(name)
    # 清掉本迁移的归属行；表空则整体删除（避免降级到 base 后残留辅助表）
    op.execute(sa.text(
        f"DELETE FROM {PROVENANCE} WHERE revision=:r").bindparams(r=revision))
    left = bind.execute(sa.text(f"SELECT COUNT(*) FROM {PROVENANCE}")).scalar()
    if not left:
        op.execute(sa.text(f"DROP TABLE {PROVENANCE}"))
