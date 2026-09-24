"""Phase 34.1 — Pricing & Quote Engine 持久化基础（additive）。

与 docs/phase-34-pricing-quote-engine-spec.md §3 一致，仅创建冻结 SPEC 要求的
**additive** schema：

新增 4 张表
- ``quotes``：逻辑聚合，``uq_quote_scope`` (tenant_id, tender_id) 保证一个
  canonical Tender 一个逻辑报价。**不新建 Project/Tender/Product 聚合。**
- ``quote_versions``：append-only；``uq_quote_version_no``
  (tenant_id, quote_id, version_no)、``ck_quote_version_status``
  (DRAFT/PENDING_REVIEW/LOCKED/REJECTED/SUPERSEDED)、``ck_quote_version_tax_mode``
  (UNSET/EXCLUSIVE/INCLUSIVE/EXEMPT —— UNSET 允许草稿、禁止锁定，SILENT_TAX_DEFAULT=0)、
  ``ck_quote_version_ceiling_source`` (NONE/INTERNAL_BUDGET/TENDER_MANDATORY)。
- ``quote_items``：BOQ 分项；金额/比率一律 NUMERIC(18,6)（D2：Decimal 权威）；
  ``ck_quote_item_pricing_mode`` (MANUAL/TARGET_MARGIN/MARKUP)、
  ``ck_quote_item_cost_basis_source`` (PRODUCT/MANUAL/SNAPSHOT)。
- ``quote_item_analysis_links``：报价分项 ↔ PRICE 分析条目显式溯源（对齐 Phase 33
  链接范式），unique pair。

既有表 additive 扩展（**只加可空列，不改/不删任何既有列与数据**）
- ``submission_snapshots`` + ``quote_version_id``（可空 → 存量行有效）
- ``product_quote_snapshots`` + ``quote_version_id`` / ``quantity`` / ``unit`` /
  ``tax_rate`` / ``tax_amount`` / ``discount_amount``（可空 → 存量行有效）

**不删除任何 legacy 表；不重写历史 Float CostQuote 数据；不新建第三评分模型**
（D5：价格评分办法不在本 Phase）。本迁移 append-only，DESTROY=0；downgrade 仅
drop 本次新增对象。
"""
from alembic import op
import sqlalchemy as sa

revision = "135001"
down_revision = "134001"
branch_labels = None
depends_on = None

_NEW_TABLES = (
    "quotes",
    "quote_versions",
    "quote_items",
    "quote_item_analysis_links",
)

# 既有表的 additive 扩展列（可空，兼容存量行）
_EXTEND_COLUMNS = (
    ("submission_snapshots", "quote_version_id", sa.Integer),
    ("product_quote_snapshots", "quote_version_id", sa.Integer),
    ("product_quote_snapshots", "quantity", sa.Numeric(18, 6)),
    ("product_quote_snapshots", "unit", sa.String),
    ("product_quote_snapshots", "tax_rate", sa.Numeric(18, 6)),
    ("product_quote_snapshots", "tax_amount", sa.Numeric(18, 6)),
    ("product_quote_snapshots", "discount_amount", sa.Numeric(18, 6)),
)

_MONEY = sa.Numeric(18, 6)


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def _create(existing: set, name: str, *args):
    if name in existing:
        return
    op.create_table(name, *args)
    existing.add(name)


def _create_index_if_missing(bind, name: str, table: str, columns):
    try:
        insp = sa.inspect(bind)
        existing = {ix["name"] for ix in insp.get_indexes(table)}
    except Exception:
        existing = set()
    if name not in existing:
        op.create_index(name, table, columns)


def _add_column_if_missing(bind, table: str, column: str, type_):
    try:
        cols = {c["name"] for c in sa.inspect(bind).get_columns(table)}
    except Exception:
        return
    if column in cols:
        return
    op.add_column(table, sa.Column(column, type_, nullable=True))


def upgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    _create(
        existing, "quotes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("tender_id", sa.Integer, sa.ForeignKey("tenders.id"), nullable=False),
        sa.Column("currency", sa.String, nullable=True),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "tender_id", name="uq_quote_scope"),
    )

    _create(
        existing, "quote_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("quote_id", sa.Integer, sa.ForeignKey("quotes.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("status", sa.String, nullable=True),
        sa.Column("currency", sa.String, nullable=True),
        sa.Column("tax_mode", sa.String, nullable=True),
        sa.Column("default_tax_rate", _MONEY, nullable=True),
        sa.Column("ceiling_source", sa.String, nullable=True),
        sa.Column("ceiling_amount", _MONEY, nullable=True),
        sa.Column("ceiling_analysis_item_id", sa.Integer,
                  sa.ForeignKey("analysis_items.id"), nullable=True),
        sa.Column("min_margin_pct", _MONEY, nullable=True),
        sa.Column("source_analysis_version_id", sa.Integer,
                  sa.ForeignKey("tender_analysis_versions.id"), nullable=True),
        sa.Column("source_analysis_status_snapshot", sa.String, nullable=True),
        sa.Column("analysis_superseded", sa.Boolean, nullable=True),
        sa.Column("calculation_result_json", sa.Text, nullable=True),
        sa.Column("calculation_digest", sa.String, nullable=True),
        sa.Column("calculation_rule_version", sa.String, nullable=True),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("reviewed_by", sa.String, nullable=True),
        sa.Column("locked_by", sa.String, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.Column("reviewed_at", sa.String, nullable=True),
        sa.Column("locked_at", sa.String, nullable=True),
        sa.Column("superseded_at", sa.String, nullable=True),
        sa.Column("note", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "quote_id", "version_no",
                            name="uq_quote_version_no"),
        sa.CheckConstraint("version_no > 0", name="ck_quote_version_no_pos"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'LOCKED', 'REJECTED', 'SUPERSEDED')",
            name="ck_quote_version_status"),
        sa.CheckConstraint(
            "tax_mode IN ('UNSET', 'EXCLUSIVE', 'INCLUSIVE', 'EXEMPT')",
            name="ck_quote_version_tax_mode"),
        sa.CheckConstraint(
            "ceiling_source IN ('NONE', 'INTERNAL_BUDGET', 'TENDER_MANDATORY')",
            name="ck_quote_version_ceiling_source"),
    )

    _create(
        existing, "quote_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("quote_version_id", sa.Integer,
                  sa.ForeignKey("quote_versions.id"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=True),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("unit", sa.String, nullable=True),
        sa.Column("quantity", _MONEY, nullable=True),
        sa.Column("product_id", sa.Integer, sa.ForeignKey("products.id"), nullable=True),
        sa.Column("cost_basis_source", sa.String, nullable=True),
        sa.Column("unit_cost", _MONEY, nullable=True),
        sa.Column("cost_basis_digest", sa.String, nullable=True),
        sa.Column("tax_rate", _MONEY, nullable=True),
        sa.Column("discount_rate", _MONEY, nullable=True),
        sa.Column("discount_amount", _MONEY, nullable=True),
        sa.Column("adjustment_reason", sa.String, nullable=True),
        sa.Column("pricing_mode", sa.String, nullable=True),
        sa.Column("unit_bid_price", _MONEY, nullable=True),
        sa.Column("target_margin_pct", _MONEY, nullable=True),
        sa.Column("markup_pct", _MONEY, nullable=True),
        sa.Column("line_cost_excl_tax", _MONEY, nullable=True),
        sa.Column("line_total_excl_tax", _MONEY, nullable=True),
        sa.Column("line_discount_amount", _MONEY, nullable=True),
        sa.Column("line_net_excl_tax", _MONEY, nullable=True),
        sa.Column("line_tax_amount", _MONEY, nullable=True),
        sa.Column("line_net_incl_tax", _MONEY, nullable=True),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=True),
        sa.CheckConstraint("quantity > 0", name="ck_quote_item_quantity_pos"),
        sa.CheckConstraint("unit_cost >= 0", name="ck_quote_item_unit_cost_nonneg"),
        sa.CheckConstraint(
            "cost_basis_source IN ('PRODUCT', 'MANUAL', 'SNAPSHOT')",
            name="ck_quote_item_cost_basis_source"),
        sa.CheckConstraint(
            "pricing_mode IN ('MANUAL', 'TARGET_MARGIN', 'MARKUP')",
            name="ck_quote_item_pricing_mode"),
    )

    _create(
        existing, "quote_item_analysis_links",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("quote_item_id", sa.Integer,
                  sa.ForeignKey("quote_items.id"), nullable=False),
        sa.Column("analysis_item_id", sa.Integer,
                  sa.ForeignKey("analysis_items.id"), nullable=False),
        sa.Column("relation_type", sa.String, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "quote_item_id", "analysis_item_id",
                            name="uq_quote_item_analysis_pair"),
    )

    _create_index_if_missing(bind, "ix_quote_tender", "quotes",
                             ["tenant_id", "tender_id"])
    _create_index_if_missing(bind, "ix_quote_version_quote", "quote_versions",
                             ["tenant_id", "quote_id"])
    _create_index_if_missing(bind, "ix_quote_item_version", "quote_items",
                             ["tenant_id", "quote_version_id"])
    _create_index_if_missing(bind, "ix_quote_item_analysis_item",
                             "quote_item_analysis_links",
                             ["tenant_id", "quote_item_id"])
    _create_index_if_missing(bind, "ix_quote_analysis_analysis_item",
                             "quote_item_analysis_links",
                             ["tenant_id", "analysis_item_id"])

    # 既有表 additive 扩展（保留 Phase 22–24 契约，存量行 quote_version_id 为 NULL 仍有效）
    for table, column, type_ in _EXTEND_COLUMNS:
        _add_column_if_missing(bind, table, column, type_)


def downgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)
    insp = sa.inspect(bind)

    def _drop_index(name: str, table: str):
        if table not in existing:
            return
        try:
            names = {ix["name"] for ix in insp.get_indexes(table)}
        except Exception:
            return
        if name in names:
            op.drop_index(name, table_name=table)

    _drop_index("ix_quote_tender", "quotes")
    _drop_index("ix_quote_version_quote", "quote_versions")
    _drop_index("ix_quote_item_version", "quote_items")
    _drop_index("ix_quote_item_analysis_item", "quote_item_analysis_links")
    _drop_index("ix_quote_analysis_analysis_item", "quote_item_analysis_links")

    # 依赖顺序：先删有外键指向 quotes 等的表（与创建相反）。
    for name in reversed(_NEW_TABLES):
        if name in existing:
            op.drop_table(name)

    # 回退 additive 扩展列：SQLite 需 batch_alter_table，PG 原生支持。
    for table, column, _ in reversed(_EXTEND_COLUMNS):
        if table not in existing:
            continue
        try:
            cols = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        except Exception:
            continue
        if column not in cols:
            continue
        try:
            with op.batch_alter_table(table) as batch_op:
                batch_op.drop_column(column)
        except Exception:
            op.drop_column(table, column)
