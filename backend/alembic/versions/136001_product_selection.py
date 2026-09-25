"""Phase 35.1 — Product Selection & Indicator Matching 持久化基础（additive）。

与 docs/phase-35-product-selection-indicator-matching-spec.md（FROZEN）一致，
仅创建冻结 SPEC 要求的 **additive** schema：

新增 7 张表（全部租户拥有、不继承 legacy 写、不 dual-write、不猜测映射）：
- ``product_selections``：一个逻辑选型工作区（per tender）。
- ``product_selection_versions``：append-only 版本 DRAFT/REVIEWING/CONFIRMED/SUPERSEDED。
- ``selection_requirements``：选型需求（``source_analysis_item_id`` 引用上游 AnalysisItem，
  **不反向修改 Phase 33 AnalysisItem**，Correction A）。
- ``selection_candidates``：候选产品（引用 canonical_products，冻结品牌/型号/制造商）。
- ``product_requirement_matches``：独立匹配/合规实体（N:M，不写回 Product master，Correction B）。
- ``selection_decisions``：正式选型决策（server-derived selected_by）。
- ``selected_product_snapshots``：独立不可变选型证据（UPDATE/DELETE=deny）。

既有表 additive 扩展（只加可空列，不改/不删任何既有列与数据）：
- ``quote_items`` + ``selected_product_snapshot_id``（可空 → 存量行有效）。

**不**删除任何 legacy 表；**不**在 ``analysis_items`` 增加 ``requirement_id``；**不**在
``canonical_product_specs`` 增加项目级 match/compliance 字段（Correction A/B）。
本迁移 append-only，DESTROY=0；downgrade 仅 drop 本次新增对象 / 列。
"""
from alembic import op
import sqlalchemy as sa

revision = "136001"
down_revision = "135002"
branch_labels = None
depends_on = None

_NEW_TABLES = (
    "product_selections",
    "product_selection_versions",
    "selection_requirements",
    "selection_candidates",
    "product_requirement_matches",
    "selected_product_snapshots",
    "selection_decisions",
)

_EXTEND_COLUMNS = (
    ("quote_items", "selected_product_snapshot_id", sa.Integer),
)

_SELECTION_VERSION_STATUSES = (
    "DRAFT", "REVIEWING", "CONFIRMED", "SUPERSEDED")
_COMPLIANCE_STATUSES = (
    "UNKNOWN", "COMPLIANT", "PARTIAL", "DEVIATION", "NOT_COMPLIANT")
_ENFORCEMENT = ("HARD", "WARNING")
_CANDIDATE_SOURCES = ("sourcing", "manual", "ai_recommendation")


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
        existing_idx = {ix["name"] for ix in insp.get_indexes(table)}
    except Exception:
        existing_idx = set()
    if name not in existing_idx:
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
        existing, "product_selections",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("tender_id", sa.Integer, sa.ForeignKey("tenders.id"), nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "tender_id", name="uq_product_selection_scope"),
        sa.Index("ix_product_selection_tender", "tenant_id", "tender_id"),
    )

    _create(
        existing, "product_selection_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("product_selection_id", sa.Integer,
                  sa.ForeignKey("product_selections.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("status", sa.String, nullable=True),
        sa.Column("source_analysis_version_id", sa.Integer,
                  sa.ForeignKey("tender_analysis_versions.id"), nullable=True),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("confirmed_by", sa.String, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.Column("confirmed_at", sa.String, nullable=True),
        sa.Column("superseded_at", sa.String, nullable=True),
        sa.Column("decision_rationale", sa.Text, nullable=True),
        sa.Column("digest", sa.String, nullable=True),
        sa.Column("note", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "product_selection_id", "version_no",
                            name="uq_selection_version_no"),
        sa.CheckConstraint("version_no > 0", name="ck_selection_version_no_pos"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'REVIEWING', 'CONFIRMED', 'SUPERSEDED')",
            name="ck_selection_version_status"),
        sa.Index("ix_selection_version_selection", "tenant_id", "product_selection_id"),
    )

    _create(
        existing, "selection_requirements",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("selection_version_id", sa.Integer,
                  sa.ForeignKey("product_selection_versions.id"), nullable=False),
        sa.Column("source_analysis_item_id", sa.Integer,
                  sa.ForeignKey("analysis_items.id"), nullable=True),
        sa.Column("tender_requirement_id", sa.Integer,
                  sa.ForeignKey("requirements.id"), nullable=True),
        sa.Column("normalized_requirement", sa.Text, nullable=True),
        sa.Column("required_value", sa.String, nullable=True),
        sa.Column("unit", sa.String, nullable=True),
        sa.Column("operator", sa.String, nullable=True),
        sa.Column("enforcement", sa.String, nullable=True),
        sa.Column("category", sa.String, nullable=True),
        sa.Column("provenance", sa.Text, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.Index("ix_selection_requirement_version", "tenant_id", "selection_version_id"),
    )

    _create(
        existing, "selection_candidates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("selection_version_id", sa.Integer,
                  sa.ForeignKey("product_selection_versions.id"), nullable=False),
        sa.Column("canonical_product_id", sa.Integer,
                  sa.ForeignKey("canonical_products.id"), nullable=False),
        sa.Column("source", sa.String, nullable=True),
        sa.Column("product_name", sa.String, nullable=True),
        sa.Column("brand", sa.String, nullable=True),
        sa.Column("model", sa.String, nullable=True),
        sa.Column("manufacturer", sa.String, nullable=True),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=True),
        sa.Index("ix_selection_candidate_version", "tenant_id", "selection_version_id"),
    )

    _create(
        existing, "product_requirement_matches",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("selection_version_id", sa.Integer,
                  sa.ForeignKey("product_selection_versions.id"), nullable=False),
        sa.Column("requirement_id", sa.Integer,
                  sa.ForeignKey("selection_requirements.id"), nullable=False),
        sa.Column("candidate_id", sa.Integer,
                  sa.ForeignKey("selection_candidates.id"), nullable=False),
        sa.Column("product_spec_id", sa.Integer,
                  sa.ForeignKey("canonical_product_specs.id"), nullable=True),
        sa.Column("source_analysis_item_id", sa.Integer,
                  sa.ForeignKey("analysis_items.id"), nullable=True),
        sa.Column("required_value", sa.String, nullable=True),
        sa.Column("actual_value", sa.String, nullable=True),
        sa.Column("unit", sa.String, nullable=True),
        sa.Column("comparison_operator", sa.String, nullable=True),
        sa.Column("compliance_status", sa.String, nullable=True),
        sa.Column("deviation", sa.Text, nullable=True),
        sa.Column("risk", sa.Text, nullable=True),
        sa.Column("evidence_ref", sa.Text, nullable=True),
        sa.Column("evaluation_method", sa.String, nullable=True),
        sa.Column("ai_suggestion", sa.Text, nullable=True),
        sa.Column("human_decision", sa.Text, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "requirement_id", "candidate_id",
                            name="uq_selection_match_pair"),
        sa.CheckConstraint(
            "compliance_status IN "
            "('UNKNOWN', 'COMPLIANT', 'PARTIAL', 'DEVIATION', 'NOT_COMPLIANT')",
            name="ck_selection_match_compliance"),
        sa.Index("ix_selection_match_version", "tenant_id", "selection_version_id"),
    )

    _create(
        existing, "selected_product_snapshots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("snapshot_no", sa.Integer, nullable=False),
        sa.Column("selection_version_id", sa.Integer,
                  sa.ForeignKey("product_selection_versions.id"), nullable=False),
        sa.Column("candidate_id", sa.Integer,
                  sa.ForeignKey("selection_candidates.id"), nullable=False),
        sa.Column("canonical_product_id", sa.Integer,
                  sa.ForeignKey("canonical_products.id"), nullable=True),
        sa.Column("product_name", sa.String, nullable=True),
        sa.Column("brand", sa.String, nullable=True),
        sa.Column("model", sa.String, nullable=True),
        sa.Column("manufacturer", sa.String, nullable=True),
        sa.Column("relevant_specifications", sa.Text, nullable=True),
        sa.Column("confirmed_matches", sa.Text, nullable=True),
        sa.Column("compliance_state", sa.Text, nullable=True),
        sa.Column("evidence_provenance", sa.Text, nullable=True),
        sa.Column("source_digests", sa.Text, nullable=True),
        sa.Column("selected_by", sa.String, nullable=False),
        sa.Column("selected_at", sa.String, nullable=True),
        sa.Column("snapshot_digest", sa.String, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.Index("ix_selected_snapshot_version", "tenant_id", "selection_version_id"),
    )

    # PostgreSQL requires the referenced relation to exist when creating an FK.
    # SQLite tolerated the inverse order, which masked this dependency in local tests.
    _create(
        existing, "selection_decisions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("selection_version_id", sa.Integer,
                  sa.ForeignKey("product_selection_versions.id"), nullable=False),
        sa.Column("candidate_id", sa.Integer,
                  sa.ForeignKey("selection_candidates.id"), nullable=False),
        sa.Column("selected_by", sa.String, nullable=False),
        sa.Column("selected_at", sa.String, nullable=True),
        sa.Column("rationale", sa.Text, nullable=True),
        sa.Column("snapshot_id", sa.Integer,
                  sa.ForeignKey("selected_product_snapshots.id"), nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.Index("ix_selection_decision_version", "tenant_id", "selection_version_id"),
    )

    _create_index_if_missing(bind, "ix_selection_requirement_analysis_item",
                             "selection_requirements",
                             ["tenant_id", "source_analysis_item_id"])
    _create_index_if_missing(bind, "ix_selection_candidate_product",
                             "selection_candidates",
                             ["tenant_id", "canonical_product_id"])
    _create_index_if_missing(bind, "ix_selection_match_requirement",
                             "product_requirement_matches",
                             ["tenant_id", "requirement_id"])
    _create_index_if_missing(bind, "ix_selection_match_candidate",
                             "product_requirement_matches",
                             ["tenant_id", "candidate_id"])
    _create_index_if_missing(bind, "ix_selection_decision_candidate",
                             "selection_decisions",
                             ["tenant_id", "candidate_id"])
    _create_index_if_missing(bind, "ix_selected_snapshot_candidate",
                             "selected_product_snapshots",
                             ["tenant_id", "candidate_id"])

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

    for name in (
        "ix_selected_snapshot_candidate", "ix_selection_decision_candidate",
        "ix_selection_match_candidate", "ix_selection_match_requirement",
        "ix_selection_candidate_product", "ix_selection_requirement_analysis_item",
    ):
        _drop_index(name, {
            "ix_selected_snapshot_candidate": "selected_product_snapshots",
            "ix_selection_decision_candidate": "selection_decisions",
            "ix_selection_match_candidate": "product_requirement_matches",
            "ix_selection_match_requirement": "product_requirement_matches",
            "ix_selection_candidate_product": "selection_candidates",
            "ix_selection_requirement_analysis_item": "selection_requirements",
        }[name])

    for name in reversed(_NEW_TABLES):
        if name in existing:
            op.drop_table(name)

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
