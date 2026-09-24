"""Phase 32 — canonical_entity_links 桥 / 写切换开关 / 轻量 canonical 域。

冻结红线落地（见 docs/phase-32-canonical-domain-convergence-spec.md）：
- ``canonical_entity_links``：legacy ↔ canonical 的**唯一显式映射**。
  * **AM-1**：``tenant_id`` 参与唯一约束 ``uq_canonical_link_scope``
    (tenant_id, legacy_type, legacy_id, canonical_type)；
  * **AM-2**：``ck_canonical_link_source`` 限定 link_source ∈
    (proven, derived, manual)，``guessed`` 及其余取值数据库层即拒绝；
    derived 必须同时携带 ``link_source_ref`` 与 ``evidence``。
- ``canonical_cutover_flags``：按租户 × 域的可逆写切换开关（AM-3）。
- ``canonical_products`` / ``canonical_product_specs``（C2）、
  ``canonical_bid_tasks``（C3）、``canonical_inquiries``（C3）：轻量 canonical 域。

本迁移为 **append-only**：只创建新表，不修改/不删除任何既有表，
downgrade 仅 drop 本次新增的 6 张表。DESTROY=0。
"""
from alembic import op
import sqlalchemy as sa

revision = "133001"
down_revision = "132001"
branch_labels = None
depends_on = None

_NEW_TABLES = (
    "canonical_entity_links",
    "canonical_cutover_flags",
    "canonical_products",
    "canonical_product_specs",
    "canonical_bid_tasks",
    "canonical_inquiries",
)


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def _bool_type(bind):
    """SQLite 无原生 BOOLEAN（SQLAlchemy 仍接受 Boolean 并渲染为 BOOLEAN）。"""
    return sa.Boolean


def _create(bind, existing: set, name: str, *columns):
    if name in existing:
        return
    op.create_table(name, *columns)
    existing.add(name)


def upgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    _create(
        bind, existing, "canonical_entity_links",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("legacy_type", sa.String, nullable=False),
        sa.Column("legacy_id", sa.Integer, nullable=False),
        sa.Column("canonical_type", sa.String, nullable=False),
        sa.Column("canonical_id", sa.Integer, nullable=False),
        sa.Column("link_source", sa.String, nullable=False),
        sa.Column("link_source_ref", sa.String, nullable=True),
        sa.Column("evidence", sa.Text, nullable=True),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("voided_at", sa.String, nullable=True),
        sa.Column("voided_by", sa.String, nullable=True),
        sa.UniqueConstraint(
            "tenant_id", "legacy_type", "legacy_id", "canonical_type",
            name="uq_canonical_link_scope"),
        sa.CheckConstraint(
            "link_source IN ('proven', 'derived', 'manual')",
            name="ck_canonical_link_source"),
        sa.CheckConstraint(
            "link_source <> 'derived' OR "
            "(link_source_ref IS NOT NULL AND evidence IS NOT NULL)",
            name="ck_canonical_link_derived_evidence"),
    )
    # 索引单独建：SQLite batch 场景与 PG 原生行为一致，且可被 inspect 守卫跳过。
    insp = sa.inspect(bind)
    link_indexes = {ix["name"] for ix in insp.get_indexes("canonical_entity_links")}
    if "ix_canonical_link_legacy" not in link_indexes:
        op.create_index(
            "ix_canonical_link_legacy", "canonical_entity_links",
            ["tenant_id", "legacy_type", "legacy_id"])
    if "ix_canonical_link_canonical" not in link_indexes:
        op.create_index(
            "ix_canonical_link_canonical", "canonical_entity_links",
            ["tenant_id", "canonical_type", "canonical_id"])

    _create(
        bind, existing, "canonical_cutover_flags",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("domain", sa.String, nullable=False),
        # 布尔列不设 server_default：SQLite/PG 对 BOOLEAN 字面量方言不一致
        #（PG 不接受 DEFAULT 0），取值一律在 ORM 层由 Python 默认写入。
        sa.Column("enabled", _bool_type(bind), nullable=False),
        sa.Column("updated_by", sa.String, nullable=False),
        sa.Column("updated_at", sa.String, nullable=False),
        sa.UniqueConstraint("tenant_id", "domain", name="uq_canonical_cutover_domain"),
    )

    _create(
        bind, existing, "canonical_products",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("category", sa.String),
        sa.Column("brand", sa.String),
        sa.Column("model", sa.String),
        sa.Column("manufacturer", sa.String),
        sa.Column("status", sa.String, server_default="active"),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
    )

    _create(
        bind, existing, "canonical_product_specs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("product_id", sa.Integer,
                  sa.ForeignKey("canonical_products.id"), nullable=False),
        sa.Column("requirement_id", sa.Integer,
                  sa.ForeignKey("requirements.id"), nullable=True),
        sa.Column("spec_type", sa.String),
        sa.Column("spec_name", sa.String),
        sa.Column("requirement_value", sa.String),
        sa.Column("our_value", sa.String),
        sa.Column("match_status", sa.String),
    )

    _create(
        bind, existing, "canonical_bid_tasks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("biz_project_id", sa.Integer,
                  sa.ForeignKey("biz_projects.id"), nullable=True),
        sa.Column("tender_id", sa.Integer, sa.ForeignKey("tenders.id"), nullable=True),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("assignee", sa.String),
        sa.Column("deadline", sa.String),
        sa.Column("status", sa.String, server_default="未开始"),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
    )

    _create(
        bind, existing, "canonical_inquiries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("tender_id", sa.Integer, sa.ForeignKey("tenders.id"), nullable=True),
        sa.Column("source", sa.Text),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("understanding", sa.Text),
        sa.Column("suggested", sa.Text),
        sa.Column("status", sa.String, server_default="待发函"),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
    )


def downgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    insp = sa.inspect(bind)
    if "canonical_entity_links" in existing:
        names = {ix["name"] for ix in insp.get_indexes("canonical_entity_links")}
        for ix in ("ix_canonical_link_legacy", "ix_canonical_link_canonical"):
            if ix in names:
                op.drop_index(ix, table_name="canonical_entity_links")
    # 依赖顺序：先删有外键指向 canonical_products 的表。
    for name in reversed(_NEW_TABLES):
        if name in existing:
            op.drop_table(name)
