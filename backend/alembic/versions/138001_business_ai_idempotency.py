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
    # ### Step 1: Add idempotency_key to AIJob (nullable, idempotent) ###
    # 幂等守卫：legacy 库可能已由 ORM create_all / ensure_columns 带此列，
    # 无条件 add_column 会在 SQLite/PG 抛 "duplicate column name"。仅当列不存在时添加。
    bind = op.get_bind()
    existing_cols = {c["name"] for c in sa.inspect(bind).get_columns("ai_jobs")}
    if "idempotency_key" not in existing_cols:
        op.add_column("ai_jobs", sa.Column("idempotency_key", sa.String(), nullable=True))

    # ### Step 2: Create partial unique authority for AIJob ###
    # PostgreSQL partial unique index；现代 SQLite 同样支持 CREATE UNIQUE INDEX ... WHERE。
    # IF NOT EXISTS 保证幂等（legacy 库或重跑升级不会重复建索引）。
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_jobs_tenant_idempotency_key "
        "ON ai_jobs (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL"
    )

    # ### Step 3: Create partial unique authority for ExternalExecutionAttempt ###
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_external_execution_attempts_tenant_idem_attempt "
        "ON external_execution_attempts (tenant_id, idempotency_key, attempt_no) "
        "WHERE idempotency_key IS NOT NULL"
    )


def downgrade():
    # ### Step 1: Drop partial unique indexes (created via CREATE UNIQUE INDEX) ###
    # In upgrade, we created these indexes using op.execute, so drop them with drop_index
    op.drop_index("uq_external_execution_attempts_tenant_idem_attempt", table_name="external_execution_attempts")
    op.drop_index("uq_ai_jobs_tenant_idempotency_key", table_name="ai_jobs")
    
    # ### Step 2: Remove idempotency_key from AIJob ###
    op.drop_column("ai_jobs", "idempotency_key")
