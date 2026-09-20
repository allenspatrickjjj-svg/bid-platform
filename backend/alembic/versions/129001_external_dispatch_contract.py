from alembic import op
import sqlalchemy as sa
revision = "129001"
down_revision = "128001"
branch_labels = None
depends_on = None
def upgrade():
    from sqlalchemy import inspect
    existing = set(inspect(op.get_bind()).get_table_names())
    if "external_dispatches" not in existing:
        op.create_table("external_dispatches", sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, nullable=False), sa.Column("task_id", sa.String, nullable=False), sa.Column("status", sa.String, nullable=False), sa.Column("requested_by", sa.String, nullable=False), sa.Column("created_at", sa.String))
    if "external_execution_attempts" not in existing:
        op.create_table("external_execution_attempts", sa.Column("id", sa.Integer, primary_key=True), sa.Column("tenant_id", sa.Integer, nullable=False), sa.Column("dispatch_id", sa.Integer, nullable=False), sa.Column("attempt_no", sa.Integer, nullable=False), sa.Column("status", sa.String, nullable=False), sa.Column("executor", sa.String), sa.Column("lease_expires_at", sa.String), sa.Column("heartbeat_at", sa.String), sa.Column("idempotency_key", sa.String, nullable=False), sa.Column("submission_digest", sa.String), sa.Column("failure", sa.Text), sa.Column("created_at", sa.String), sa.Column("updated_at", sa.String))
def downgrade():
    op.drop_table("external_execution_attempts")
    op.drop_table("external_dispatches")
