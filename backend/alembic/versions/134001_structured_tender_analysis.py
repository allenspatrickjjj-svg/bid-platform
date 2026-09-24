"""Phase 33.1 — Structured Tender Analysis 持久化基础。

与 docs/phase-33-structured-tender-analysis-spec.md 一致，仅创建冻结 SPEC 要求的
**additive** schema（6 张新表）：

- ``tender_analyses``：逻辑聚合，``uq_tender_analysis_scope`` (tenant_id, tender_id)
  保证一个 tender 一个逻辑分析。
- ``tender_analysis_versions``：append-only；``uq_analysis_version_no``
  (tenant_id, tender_analysis_id, version_no)、``ck_analysis_version_no_pos`` (>0)、
  ``ck_analysis_version_status`` (DRAFT/PENDING_REVIEW/CONFIRMED/SUPERSEDED)。
- ``analysis_items``：``ck_analysis_item_domain`` (BUSINESS/TECHNICAL/PRICE)、
  ``ck_analysis_item_status`` (PENDING_REVIEW/CONFIRMED/REJECTED)、
  ``ck_analysis_item_extraction_source`` (HUMAN/AI/RULE)。
- ``analysis_evidences``：一等证据，digest+位置为身份；extraction_source CHECK。
- ``analysis_item_score_items`` / ``analysis_item_strategies``：到既有 canonical
  ``score_items_v2`` / ``tender_strategies`` 的显式链接（unique pair）。

**不删除任何 legacy 表；不引入第三评分模型**（链接既有 score_items_v2 /
tender_strategies，而非新建评分/策略模型）。

本迁移为 **append-only**：只创建新表，不修改/不删除任何既有表；downgrade 仅
drop 本次新增的 6 张表。DESTROY=0。
"""
from alembic import op
import sqlalchemy as sa

revision = "134001"
down_revision = "133001"
branch_labels = None
depends_on = None

_NEW_TABLES = (
    "tender_analyses",
    "tender_analysis_versions",
    "analysis_items",
    "analysis_evidences",
    "analysis_item_score_items",
    "analysis_item_strategies",
)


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


def upgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    _create(
        existing, "tender_analyses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("tender_id", sa.Integer, sa.ForeignKey("tenders.id"), nullable=False),
        sa.Column("created_at", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "tender_id", name="uq_tender_analysis_scope"),
    )

    _create(
        existing, "tender_analysis_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("tender_analysis_id", sa.Integer,
                  sa.ForeignKey("tender_analyses.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("source_document_digest", sa.String, nullable=True),
        sa.Column("source_document_version", sa.String, nullable=True),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("confirmed_by", sa.String, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.Column("confirmed_at", sa.String, nullable=True),
        sa.Column("superseded_at", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "tender_analysis_id", "version_no",
                            name="uq_analysis_version_no"),
        sa.CheckConstraint("version_no > 0", name="ck_analysis_version_no_pos"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'CONFIRMED', 'SUPERSEDED')",
            name="ck_analysis_version_status"),
    )

    _create(
        existing, "analysis_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("analysis_version_id", sa.Integer,
                  sa.ForeignKey("tender_analysis_versions.id"), nullable=False),
        sa.Column("domain", sa.String, nullable=False),
        sa.Column("requirement", sa.Text, nullable=False),
        sa.Column("mandatory", sa.Boolean, nullable=False),
        sa.Column("risk", sa.Text, nullable=True),
        sa.Column("response_strategy", sa.Text, nullable=True),
        sa.Column("owner_user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("confirmed_by", sa.String, nullable=True),
        sa.Column("confirmed_at", sa.String, nullable=True),
        sa.Column("extraction_source", sa.String, nullable=False),
        sa.Column("source_job_id", sa.String, nullable=True),
        sa.Column("source_result_digest", sa.String, nullable=True),
        sa.CheckConstraint("domain IN ('BUSINESS', 'TECHNICAL', 'PRICE')",
                           name="ck_analysis_item_domain"),
        sa.CheckConstraint("status IN ('PENDING_REVIEW', 'CONFIRMED', 'REJECTED')",
                           name="ck_analysis_item_status"),
        sa.CheckConstraint("extraction_source IN ('HUMAN', 'AI', 'RULE')",
                           name="ck_analysis_item_extraction_source"),
    )

    _create(
        existing, "analysis_evidences",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("analysis_item_id", sa.Integer,
                  sa.ForeignKey("analysis_items.id"), nullable=False),
        sa.Column("document_id", sa.Integer,
                  sa.ForeignKey("tender_documents.id"), nullable=True),
        sa.Column("section_id", sa.Integer,
                  sa.ForeignKey("tender_sections.id"), nullable=True),
        sa.Column("page_ref", sa.String, nullable=True),
        sa.Column("location_ref", sa.String, nullable=True),
        sa.Column("excerpt", sa.Text, nullable=True),
        sa.Column("source_digest", sa.String, nullable=True),
        sa.Column("source_version", sa.String, nullable=True),
        sa.Column("extraction_source", sa.String, nullable=False),
        sa.Column("source_job_id", sa.String, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.CheckConstraint("extraction_source IN ('HUMAN', 'AI', 'RULE')",
                           name="ck_analysis_evidence_extraction_source"),
    )

    _create(
        existing, "analysis_item_score_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("analysis_item_id", sa.Integer,
                  sa.ForeignKey("analysis_items.id"), nullable=False),
        sa.Column("score_item_id", sa.Integer,
                  sa.ForeignKey("score_items_v2.id"), nullable=False),
        sa.Column("relation_type", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "analysis_item_id", "score_item_id",
                            name="uq_analysis_item_score_pair"),
    )

    _create(
        existing, "analysis_item_strategies",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("analysis_item_id", sa.Integer,
                  sa.ForeignKey("analysis_items.id"), nullable=False),
        sa.Column("strategy_id", sa.Integer,
                  sa.ForeignKey("tender_strategies.id"), nullable=False),
        sa.Column("relation_type", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "analysis_item_id", "strategy_id",
                            name="uq_analysis_item_strategy_pair"),
    )

    # 索引单独建：SQLite batch 场景与 PG 原生行为一致，且可被 inspect 守卫跳过。
    _create_index_if_missing(bind, "ix_tender_analysis_tender",
                             "tender_analyses", ["tenant_id", "tender_id"])
    _create_index_if_missing(bind, "ix_analysis_version_analysis",
                             "tender_analysis_versions",
                             ["tenant_id", "tender_analysis_id"])
    _create_index_if_missing(bind, "ix_analysis_item_version",
                             "analysis_items", ["tenant_id", "analysis_version_id"])
    _create_index_if_missing(bind, "ix_analysis_item_domain",
                             "analysis_items",
                             ["tenant_id", "analysis_version_id", "domain"])
    _create_index_if_missing(bind, "ix_analysis_evidence_item",
                             "analysis_evidences", ["tenant_id", "analysis_item_id"])
    _create_index_if_missing(bind, "ix_analysis_item_score_item",
                             "analysis_item_score_items",
                             ["tenant_id", "analysis_item_id"])
    _create_index_if_missing(bind, "ix_analysis_score_score_item",
                             "analysis_item_score_items", ["tenant_id", "score_item_id"])
    _create_index_if_missing(bind, "ix_analysis_item_strategy_item",
                             "analysis_item_strategies",
                             ["tenant_id", "analysis_item_id"])
    _create_index_if_missing(bind, "ix_analysis_strategy_strategy",
                             "analysis_item_strategies", ["tenant_id", "strategy_id"])


def downgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    insp = sa.inspect(bind)

    def _drop_index(name: str, table: str):
        if table not in existing:
            return
        names = {ix["name"] for ix in insp.get_indexes(table)}
        if name in names:
            op.drop_index(name, table_name=table)

    _drop_index("ix_tender_analysis_tender", "tender_analyses")
    _drop_index("ix_analysis_version_analysis", "tender_analysis_versions")
    _drop_index("ix_analysis_item_version", "analysis_items")
    _drop_index("ix_analysis_item_domain", "analysis_items")
    _drop_index("ix_analysis_evidence_item", "analysis_evidences")
    _drop_index("ix_analysis_item_score_item", "analysis_item_score_items")
    _drop_index("ix_analysis_score_score_item", "analysis_item_score_items")
    _drop_index("ix_analysis_item_strategy_item", "analysis_item_strategies")
    _drop_index("ix_analysis_strategy_strategy", "analysis_item_strategies")

    # 依赖顺序：先删有外键指向 tender_analyses 等的表（与创建相反）。
    for name in reversed(_NEW_TABLES):
        if name in existing:
            op.drop_table(name)
