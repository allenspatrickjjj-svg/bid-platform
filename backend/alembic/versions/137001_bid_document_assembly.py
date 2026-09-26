"""Phase 36 bid document assembly (additive).

Revision ID: 137001
Revises: 136001
"""
from alembic import op
import sqlalchemy as sa

revision = "137001"
down_revision = "136001"
branch_labels = None
depends_on = None

TABLES = (
    "bid_assembly_reviews", "bid_validation_findings", "bid_validation_runs",
    "bid_package_artifacts", "bid_package_snapshots", "bid_artifacts",
    "bid_section_source_bindings", "bid_manifest_items",
    "bid_assembly_versions", "bid_assemblies",
)


def upgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    def create(name, *columns, **kw):
        if name not in existing:
            op.create_table(name, *columns, **kw)
            existing.add(name)

    create("bid_assemblies",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("tender_id", sa.Integer, sa.ForeignKey("tenders.id"), nullable=False),
        sa.Column("name", sa.String, nullable=False), sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("tenant_id", "tender_id", name="uq_bid_assembly_scope"))
    create("bid_assembly_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("bid_assembly_id", sa.Integer, sa.ForeignKey("bid_assemblies.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False), sa.Column("status", sa.String, nullable=False),
        sa.Column("created_by", sa.String, nullable=False), sa.Column("created_at", sa.String, nullable=False),
        sa.Column("frozen_by", sa.String), sa.Column("frozen_at", sa.String),
        sa.Column("superseded_at", sa.String), sa.Column("note", sa.Text),
        sa.UniqueConstraint("tenant_id", "bid_assembly_id", "version_no", name="uq_bid_assembly_version_no"),
        sa.CheckConstraint("status IN ('DRAFT','REVIEWING','FROZEN','SUPERSEDED')", name="ck_bid_assembly_version_status"))
    create("bid_manifest_items",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("assembly_version_id", sa.Integer, sa.ForeignKey("bid_assembly_versions.id"), nullable=False),
        sa.Column("item_key", sa.String, nullable=False), sa.Column("title", sa.String, nullable=False),
        sa.Column("category", sa.String, nullable=False), sa.Column("sequence_no", sa.Integer, nullable=False),
        sa.Column("required", sa.Boolean, nullable=False), sa.Column("manual_content", sa.Text),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("tenant_id", "assembly_version_id", "item_key", name="uq_bid_manifest_item_key"))
    create("bid_section_source_bindings",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("manifest_item_id", sa.Integer, sa.ForeignKey("bid_manifest_items.id"), nullable=False),
        sa.Column("source_type", sa.String, nullable=False), sa.Column("source_id", sa.Integer, nullable=False),
        sa.Column("source_version", sa.String, nullable=False), sa.Column("source_digest", sa.String, nullable=False),
        sa.Column("resolved_payload_json", sa.Text, nullable=False), sa.Column("resolved_at", sa.String, nullable=False),
        sa.UniqueConstraint("tenant_id", "manifest_item_id", "source_type", "source_id", name="uq_bid_section_source"))
    create("bid_artifacts",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("assembly_version_id", sa.Integer, sa.ForeignKey("bid_assembly_versions.id"), nullable=False),
        sa.Column("artifact_type", sa.String, nullable=False), sa.Column("file_name", sa.String, nullable=False),
        sa.Column("storage_key", sa.String, nullable=False, unique=True), sa.Column("media_type", sa.String, nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False), sa.Column("sha256", sa.String, nullable=False),
        sa.Column("created_by", sa.String, nullable=False), sa.Column("created_at", sa.String, nullable=False))
    create("bid_package_snapshots",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("assembly_version_id", sa.Integer, sa.ForeignKey("bid_assembly_versions.id"), nullable=False, unique=True),
        sa.Column("manifest_json", sa.Text, nullable=False), sa.Column("sources_json", sa.Text, nullable=False),
        sa.Column("snapshot_digest", sa.String, nullable=False), sa.Column("created_at", sa.String, nullable=False))
    create("bid_package_artifacts",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("package_snapshot_id", sa.Integer, sa.ForeignKey("bid_package_snapshots.id"), nullable=False),
        sa.Column("artifact_id", sa.Integer, sa.ForeignKey("bid_artifacts.id"), nullable=False),
        sa.UniqueConstraint("tenant_id", "package_snapshot_id", "artifact_id", name="uq_bid_package_artifact"))
    create("bid_validation_runs",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("assembly_version_id", sa.Integer, sa.ForeignKey("bid_assembly_versions.id"), nullable=False),
        sa.Column("status", sa.String, nullable=False), sa.Column("created_by", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False))
    create("bid_validation_findings",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("validation_run_id", sa.Integer, sa.ForeignKey("bid_validation_runs.id"), nullable=False),
        sa.Column("severity", sa.String, nullable=False), sa.Column("code", sa.String, nullable=False),
        sa.Column("message", sa.Text, nullable=False), sa.Column("manifest_item_id", sa.Integer, sa.ForeignKey("bid_manifest_items.id")),
        sa.Column("acknowledged_by", sa.String), sa.Column("acknowledged_reason", sa.Text), sa.Column("acknowledged_at", sa.String))
    create("bid_assembly_reviews",
        sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("assembly_version_id", sa.Integer, sa.ForeignKey("bid_assembly_versions.id"), nullable=False),
        sa.Column("decision", sa.String, nullable=False), sa.Column("reviewed_by", sa.String, nullable=False),
        sa.Column("reason", sa.Text), sa.Column("reviewed_at", sa.String, nullable=False))


def downgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    for table in TABLES:
        if table in existing:
            op.drop_table(table)
