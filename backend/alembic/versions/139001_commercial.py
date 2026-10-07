"""Phase 37 — Commercial Terms（additive，最小 canonical 商务域）。

仅新增 1 张表 ``commercial_terms``（tenant 拥有、per tender 唯一、状态机
DRAFT/SUBMITTED/APPROVED）。复用既有 tenants / tenders / BizProject / RBAC /
Identity Bridge，**不**新增第二项目权威、新租户 IAM、新 AI 权威、新
Human-Accept 权威，非破坏性迁移。

本迁移 append-only，DESTROY=0；downgrade 仅 drop 本次新增表。
"""
from alembic import op
import sqlalchemy as sa

revision = "139001"
down_revision = "138001"
branch_labels = None
depends_on = None

_NEW_TABLES = ("commercial_terms",)


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def _create(existing: set, name: str, *args):
    if name in existing:
        return
    op.create_table(name, *args)
    existing.add(name)


def upgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    _create(
        existing, "commercial_terms",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("tender_id", sa.Integer, sa.ForeignKey("tenders.id"), nullable=False),
        sa.Column("name", sa.String, nullable=True),
        sa.Column("status", sa.String, nullable=False, server_default="DRAFT"),
        sa.Column("payment", sa.Text, nullable=True),
        sa.Column("delivery", sa.Text, nullable=True),
        sa.Column("warranty", sa.Text, nullable=True),
        sa.Column("risk", sa.Text, nullable=True),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("created_by", sa.String, nullable=False),
        sa.Column("approved_by", sa.String, nullable=True),
        sa.Column("created_at", sa.String, nullable=True),
        sa.Column("approved_at", sa.String, nullable=True),
        sa.Column("digest", sa.String, nullable=True),
        sa.UniqueConstraint("tenant_id", "tender_id", name="uq_commercial_term_scope"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'APPROVED')",
            name="ck_commercial_term_status"),
        sa.Index("ix_commercial_term_tender", "tenant_id", "tender_id"),
    )


def downgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)
    if "commercial_terms" in existing:
        op.drop_table("commercial_terms")
