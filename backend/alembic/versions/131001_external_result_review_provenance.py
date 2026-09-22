"""Trace rule review of an external recommendation to its immutable AI job result."""
from alembic import op
import sqlalchemy as sa

revision = "131001"
down_revision = "130001"
branch_labels = None
depends_on = None


def upgrade():
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("review_results")}
    if "source_job_id" not in columns:
        op.add_column("review_results", sa.Column("source_job_id", sa.Integer,
                                                   nullable=True))
    if "source_result_digest" not in columns:
        op.add_column("review_results", sa.Column("source_result_digest", sa.String,
                                                   nullable=True))


def downgrade():
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("review_results")}
    with op.batch_alter_table("review_results") as batch:
        if "source_result_digest" in columns:
            batch.drop_column("source_result_digest")
        if "source_job_id" in columns:
            batch.drop_column("source_job_id")
