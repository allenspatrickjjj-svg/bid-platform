"""V1.1 bid execution, decision and submission snapshot evidence."""
from alembic import op
import sqlalchemy as sa

revision = "128001"
down_revision = "127001"
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    from sqlalchemy import inspect
    existing = set(inspect(bind).get_table_names())
    def create(name, *columns):
        if name not in existing:
            op.create_table(name, *columns)
            existing.add(name)
    create("bid_document_artifacts",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, nullable=False),
        sa.Column("project_id", sa.Integer, nullable=False), sa.Column("solution_id", sa.Integer),
        sa.Column("kind", sa.String, nullable=False), sa.Column("title", sa.String, nullable=False),
        sa.Column("status", sa.String), sa.Column("version_no", sa.Integer), sa.Column("content_ref", sa.String),
        sa.Column("source_ref", sa.String), sa.Column("created_by", sa.String, nullable=False), sa.Column("created_at", sa.String))
    create("bid_decisions", sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, nullable=False),
        sa.Column("project_id", sa.Integer, nullable=False), sa.Column("decision", sa.String, nullable=False), sa.Column("reason", sa.Text, nullable=False),
        sa.Column("decided_by", sa.String, nullable=False), sa.Column("decided_at", sa.String), sa.Column("supersedes_id", sa.Integer))
    create("submission_snapshots", sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, nullable=False),
        sa.Column("project_id", sa.Integer, nullable=False), sa.Column("solution_id", sa.Integer), sa.Column("snapshot_no", sa.Integer, nullable=False),
        sa.Column("status", sa.String), sa.Column("payload_json", sa.Text, nullable=False), sa.Column("digest", sa.String, nullable=False),
        sa.Column("submitted_by", sa.String, nullable=False), sa.Column("submitted_at", sa.String))
    create("submission_evidence", sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, nullable=False),
        sa.Column("project_id", sa.Integer, nullable=False), sa.Column("snapshot_id", sa.Integer), sa.Column("evidence_type", sa.String, nullable=False),
        sa.Column("result", sa.String), sa.Column("rank", sa.Integer), sa.Column("bid_amount", sa.Float), sa.Column("award_amount", sa.Float),
        sa.Column("procuring_unit", sa.String), sa.Column("agency_unit", sa.String), sa.Column("reference", sa.String),
        sa.Column("recorded_by", sa.String, nullable=False), sa.Column("recorded_at", sa.String))
    create("product_quote_snapshots", sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, nullable=False),
        sa.Column("project_id", sa.Integer, nullable=False), sa.Column("snapshot_id", sa.Integer), sa.Column("product_id", sa.Integer),
        sa.Column("product_name", sa.String, nullable=False), sa.Column("brand", sa.String), sa.Column("model", sa.String), sa.Column("manufacturer", sa.String),
        sa.Column("cost", sa.Float), sa.Column("quote", sa.Float), sa.Column("specs_json", sa.Text), sa.Column("created_at", sa.String))

def downgrade():
    for name in ("product_quote_snapshots", "submission_evidence", "submission_snapshots", "bid_decisions", "bid_document_artifacts"):
        op.drop_table(name)
