"""产品寻源：供应商与产品-供应商关联（BS-01）

既有 `products` / `product_specs` 已覆盖候选产品与参数；缺的是「供应商」维度。
本迁移只做最小增量，不改既有产品与报价结构。

归属沿用 schema_column_provenance（object_type='table'）。
"""
from alembic import op
import sqlalchemy as sa

revision = "144013"
down_revision = "144012"
branch_labels = None
depends_on = None

PROVENANCE = "schema_column_provenance"
TABLES = ("suppliers", "product_suppliers")


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _ensure_prov() -> None:
    op.execute(sa.text(f"""
        CREATE TABLE IF NOT EXISTS {PROVENANCE} (
            revision VARCHAR(32) NOT NULL, object_type VARCHAR(32) NOT NULL,
            object_name VARCHAR(160) NOT NULL, created_at VARCHAR(32) NULL,
            PRIMARY KEY (revision, object_type, object_name))"""))


def _mark(kind: str, name: str) -> None:
    op.execute(sa.text(
        f"INSERT INTO {PROVENANCE}(revision, object_type, object_name) "
        "VALUES (:r,:t,:n) ON CONFLICT DO NOTHING").bindparams(r=revision, t=kind, n=name))


def _owned(name: str) -> bool:
    return op.get_bind().execute(sa.text(
        f"SELECT 1 FROM {PROVENANCE} WHERE revision=:r AND object_type='table' "
        "AND object_name=:n").bindparams(r=revision, n=name)).first() is not None


def upgrade() -> None:
    _ensure_prov()
    existing = _tables()
    if "suppliers" not in existing:
        op.create_table(
            "suppliers",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("contact", sa.String(), nullable=True),
            sa.Column("phone", sa.String(), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("status", sa.String(), nullable=False, server_default="ACTIVE"),
            sa.Column("created_by", sa.String(), nullable=False),
            sa.Column("created_at", sa.String(), nullable=True),
            sa.CheckConstraint("status IN ('ACTIVE','INACTIVE')", name="ck_supplier_status"),
        )
        op.create_index("ix_supplier_tenant", "suppliers", ["tenant_id", "name"])
        _mark("table", "suppliers")
    else:
        _mark("preexisting", "suppliers")

    existing = _tables()
    if "product_suppliers" not in existing:
        op.create_table(
            "product_suppliers",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
            sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("suppliers.id"), nullable=False),
            sa.Column("unit_price", sa.Float(), nullable=True),
            sa.Column("lead_time_days", sa.Integer(), nullable=True),
            sa.Column("source_ref", sa.String(), nullable=True),
            sa.Column("created_at", sa.String(), nullable=True),
            sa.UniqueConstraint("product_id", "supplier_id",
                                name="uq_product_supplier"),
        )
        _mark("table", "product_suppliers")
    else:
        _mark("preexisting", "product_suppliers")


def downgrade() -> None:
    bind = op.get_bind()
    if PROVENANCE not in _tables():
        raise RuntimeError("拒绝降级：缺少归属记录表，无法证明表由 144013 创建")
    owned = [t for t in TABLES if t in _tables() and _owned(t)]
    if not owned:
        return
    if "suppliers" in _tables():
        rows = bind.execute(sa.text("SELECT COUNT(*) FROM suppliers")).scalar()
        if rows:
            raise RuntimeError(
                f"拒绝降级：suppliers 有 {rows} 条记录（寻源依据），请先导出或确认")
    if "product_suppliers" in owned:
        op.drop_table("product_suppliers")
    if "suppliers" in owned:
        op.drop_index("ix_supplier_tenant", table_name="suppliers")
        op.drop_table("suppliers")
    op.execute(sa.text(f"DELETE FROM {PROVENANCE} WHERE revision=:r").bindparams(r=revision))
