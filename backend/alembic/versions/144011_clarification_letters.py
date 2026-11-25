"""澄清问询函（BC-01）

一封信含多条问题；草稿/正式两态；版本锁；审核人可追溯。
与既有 inquiry_letters（逐条已发函件跟踪）职责不同：本表负责**编制与确认**。

归属沿用 144010 建立的 ``schema_column_provenance``（object_type='table'）：
升级：表不存在 → 建表并记 table；已存在 → 逐项校验列/类型/可空性，兼容记 preexisting，
      不兼容 RuntimeError。
降级：只删有 table 归属的表；有业务数据或归属未知 → 拒绝。
"""
from alembic import op
import sqlalchemy as sa

revision = "144011"
down_revision = "144010"
branch_labels = None
depends_on = None

PROVENANCE = "schema_column_provenance"

EXPECTED = {
    "clarification_letters": {
        "id": ("INTEGER", False), "tenant_id": ("INTEGER", False),
        "project_id": ("INTEGER", True), "document_id": ("INTEGER", True),
        "title": ("VARCHAR", False), "reference_no": ("VARCHAR", True),
        "status": ("VARCHAR", False), "version": ("INTEGER", False),
        "created_by": ("VARCHAR", False), "confirmed_by": ("VARCHAR", True),
        "confirmed_at": ("VARCHAR", True), "created_at": ("VARCHAR", True),
        "updated_at": ("VARCHAR", True),
    },
    "clarification_items": {
        "id": ("INTEGER", False), "letter_id": ("INTEGER", False),
        "tenant_id": ("INTEGER", False), "item_order": ("INTEGER", False),
        "title": ("VARCHAR", False), "question_type": ("VARCHAR", True),
        "source_quote": ("TEXT", True), "source_locator": ("VARCHAR", True),
        "question": ("TEXT", False), "suggestion": ("TEXT", True),
        "severity": ("VARCHAR", True), "included": ("BOOLEAN", False),
        "created_at": ("VARCHAR", True),
    },
}
_ALIAS = {"VARCHAR": {"VARCHAR", "STRING"}, "TEXT": {"TEXT", "CLOB"},
          "INTEGER": {"INTEGER", "INT"}, "BOOLEAN": {"BOOLEAN", "BOOL"}}


def _bind():
    return op.get_bind()


def _tables() -> set:
    return set(sa.inspect(_bind()).get_table_names())


def _ensure_provenance() -> None:
    op.execute(sa.text(f"""
        CREATE TABLE IF NOT EXISTS {PROVENANCE} (
            revision VARCHAR(32) NOT NULL,
            object_type VARCHAR(32) NOT NULL,
            object_name VARCHAR(160) NOT NULL,
            created_at VARCHAR(32) NULL,
            PRIMARY KEY (revision, object_type, object_name)
        )
    """))


def _mark(object_type: str, name: str) -> None:
    op.execute(sa.text(
        f"INSERT INTO {PROVENANCE}(revision, object_type, object_name) "
        "VALUES (:r, :t, :n) ON CONFLICT DO NOTHING"
    ).bindparams(r=revision, t=object_type, n=name))


def _owned(name: str) -> bool:
    return _bind().execute(sa.text(
        f"SELECT 1 FROM {PROVENANCE} WHERE revision=:r AND object_type='table' "
        "AND object_name=:n").bindparams(r=revision, n=name)).first() is not None


def _compatible(table: str) -> None:
    """已存在表：列集合与类型/可空性必须兼容，否则失败。"""
    cols = {c["name"]: c for c in sa.inspect(_bind()).get_columns(table)}
    for name, (typ, nullable) in EXPECTED[table].items():
        col = cols.get(name)
        if col is None:
            raise RuntimeError(f"{table}.{name} 缺失，无法证明结构兼容")
        allowed = _ALIAS.get(typ, {typ})
        if type(col.get("type")).__name__.upper() not in allowed:
            raise RuntimeError(
                f"{table}.{name} 类型不兼容：{col.get('type')!r}，期望 {typ}")
        if bool(col.get("nullable", True)) != nullable:
            raise RuntimeError(
                f"{table}.{name} 可空性不兼容：actual={col.get('nullable')!r}")


def upgrade() -> None:
    _ensure_provenance()
    existing = _tables()
    if "clarification_letters" in existing:
        _compatible("clarification_letters")
        _mark("preexisting", "clarification_letters")
    else:
        _create_letters()
        _mark("table", "clarification_letters")
    existing = _tables()
    if "clarification_items" in existing:
        _compatible("clarification_items")
        _mark("preexisting", "clarification_items")
    else:
        _create_items()
        _mark("table", "clarification_items")


def _create_letters() -> None:
    op.create_table(
        "clarification_letters",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=True),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("bid_documents.id"), nullable=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("reference_no", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="DRAFT"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("confirmed_by", sa.String(), nullable=True),
        sa.Column("confirmed_at", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
        sa.Column("updated_at", sa.String(), nullable=True),
        sa.CheckConstraint("status IN ('DRAFT', 'CONFIRMED')",
                           name="ck_clarification_letter_status"),
    )
    op.create_index("ix_clarification_letter_tenant",
                    "clarification_letters", ["tenant_id", "project_id"])


def _create_items() -> None:
    op.create_table(
        "clarification_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("letter_id", sa.Integer(),
                  sa.ForeignKey("clarification_letters.id"), nullable=False),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("item_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("question_type", sa.String(), nullable=True),
        sa.Column("source_quote", sa.Text(), nullable=True),
        sa.Column("source_locator", sa.String(), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(), nullable=True),
        sa.Column("included", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.String(), nullable=True),
    )
    op.create_index("ix_clarification_item_letter",
                    "clarification_items", ["letter_id", "item_order"])


def downgrade() -> None:
    bind = _bind()
    if PROVENANCE not in _tables():
        raise RuntimeError("拒绝降级：缺少归属记录表，无法证明表由 144011 创建")
    owned = [t for t in ("clarification_items", "clarification_letters")
             if t in _tables() and _owned(t)]
    if not owned:
        return
    if "clarification_letters" in _tables():
        rows = bind.execute(sa.text(
            "SELECT COUNT(*) FROM clarification_letters")).scalar()
        if rows:
            raise RuntimeError(
                f"拒绝降级：clarification_letters 有 {rows} 条记录（含正式问询函），"
                "请先导出或人工确认")
    if "clarification_items" in owned:
        op.drop_index("ix_clarification_item_letter", table_name="clarification_items")
        op.drop_table("clarification_items")
    if "clarification_letters" in owned:
        op.drop_index("ix_clarification_letter_tenant", table_name="clarification_letters")
        op.drop_table("clarification_letters")
    op.execute(sa.text(f"DELETE FROM {PROVENANCE} WHERE revision=:r").bindparams(r=revision))
    if not bind.execute(sa.text(f"SELECT COUNT(*) FROM {PROVENANCE}")).scalar():
        op.execute(sa.text(f"DROP TABLE {PROVENANCE}"))
