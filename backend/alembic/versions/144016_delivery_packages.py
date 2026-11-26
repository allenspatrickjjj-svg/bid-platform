"""投标成果交付包（DL-01）

成果包 = 对已确认/已锁定业务成果的**不可变快照**集合。
items 里存冻结时刻渲染出的正文与摘要，导出只读冻结内容，不回查业务表 ——
否则业务源一改，历史交付就悄悄变了。

归属沿用 schema_column_provenance。
"""
from alembic import op
import sqlalchemy as sa

revision = "144016"
down_revision = "144015"
branch_labels = None
depends_on = None

PROV = "schema_column_provenance"
TABLES = ("delivery_packages", "delivery_package_items")


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _mark(name: str) -> None:
    op.execute(sa.text(
        f"INSERT INTO {PROV}(revision, object_type, object_name) "
        "VALUES (:r,'table',:n) ON CONFLICT DO NOTHING").bindparams(r=revision, n=name))


def upgrade() -> None:
    existing = _tables()
    if "delivery_packages" not in existing:
        op.create_table(
            "delivery_packages",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("biz_project_id", sa.Integer(), sa.ForeignKey("biz_projects.id"),
                      nullable=False),
            sa.Column("title", sa.String(), nullable=False),
            sa.Column("version_no", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(), nullable=False, server_default="DRAFT"),
            sa.Column("excluded_json", sa.Text(), nullable=True),
            sa.Column("created_by", sa.String(), nullable=False),
            sa.Column("confirmed_by", sa.String(), nullable=True),
            sa.Column("created_at", sa.String(), nullable=True),
            sa.Column("confirmed_at", sa.String(), nullable=True),
            sa.Column("export_digest", sa.String(), nullable=True),
            sa.Column("exported_at", sa.String(), nullable=True),
            sa.CheckConstraint("status IN ('DRAFT','FROZEN')", name="ck_delivery_status"),
            sa.UniqueConstraint("tenant_id", "biz_project_id", "title", "version_no",
                                name="uq_delivery_pkg"),
        )
        _mark("delivery_packages")
    if "delivery_package_items" not in existing:
        op.create_table(
            "delivery_package_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("package_id", sa.Integer(),
                      sa.ForeignKey("delivery_packages.id"), nullable=False),
            sa.Column("section_key", sa.String(), nullable=False),
            sa.Column("source_type", sa.String(), nullable=False),
            sa.Column("source_id", sa.Integer(), nullable=True),
            sa.Column("source_label", sa.String(), nullable=True),
            sa.Column("order_no", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("content_text", sa.Text(), nullable=True),
            sa.Column("content_digest", sa.String(), nullable=True),
            sa.Column("included", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("excluded_reason", sa.String(), nullable=True),
        )
        _mark("delivery_package_items")


def downgrade() -> None:
    bind = op.get_bind()
    if PROV not in _tables():
        raise RuntimeError("拒绝降级：缺少归属记录")
    owned = {r[0] for r in bind.execute(sa.text(
        f"SELECT object_name FROM {PROV} WHERE revision=:r AND object_type='table'")
        .bindparams(r=revision))}
    if "delivery_packages" in _tables():
        n = bind.execute(sa.text(
            "SELECT COUNT(*) FROM delivery_packages WHERE status='FROZEN'")).scalar()
        if n:
            raise RuntimeError(f"拒绝降级：{n} 个已冻结交付包（正式成果）")
    for t in ("delivery_package_items", "delivery_packages"):
        if t in owned and t in _tables():
            op.drop_table(t)
    op.execute(sa.text(f"DELETE FROM {PROV} WHERE revision=:r").bindparams(r=revision))
