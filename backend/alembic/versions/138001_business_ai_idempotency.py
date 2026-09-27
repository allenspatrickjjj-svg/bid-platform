"""Phase 37.3 database atomic idempotency correction.

Revision ID: 138001
Revises: 137001
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "138001"
down_revision = "137001"
branch_labels = None
depends_on = None


def upgrade():
    # ### Step 1: Add idempotency_key to AIJob (nullable) ###
    op.add_column("ai_jobs", sa.Column("idempotency_key", sa.String(), nullable=True))

    # ### Step 2: Create partial unique authority for AIJob ###
    # Use Index for partial unique constraint (PostgreSQL specific)
    op.execute("CREATE UNIQUE INDEX uq_ai_jobs_tenant_idempotency_key ON ai_jobs (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL")

    # ### Step 3: Create partial unique authority for ExternalExecutionAttempt ###
    # Use Index for partial unique constraint (PostgreSQL specific)
    op.execute("CREATE UNIQUE INDEX uq_external_execution_attempts_tenant_idem_attempt ON external_execution_attempts (tenant_id, idempotency_key, attempt_no) WHERE idempotency_key IS NOT NULL")


def downgrade():
    # ### Step 1: Drop partial unique indexes (created via CREATE UNIQUE INDEX) ###
    # In upgrade, we created these indexes using op.execute, so drop them with drop_index
    op.drop_index("uq_external_execution_attempts_tenant_idem_attempt", table_name="external_execution_attempts")
    op.drop_index("uq_ai_jobs_tenant_idempotency_key", table_name="ai_jobs")
    
    # ### Step 2: Remove idempotency_key from AIJob ###
    op.drop_column("ai_jobs", "idempotency_key")
