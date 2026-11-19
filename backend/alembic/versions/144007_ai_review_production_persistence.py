"""C-5.8 — persist AI review state and execution events.

Revision ID: 144007
Revises: 144006
Create Date: 2026-11-03

Execution metadata remains owned by ``ai_executions``. This migration adds
only the missing review state and append-only execution event records.
No existing rows or business data are rewritten.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


revision: str = "144007"
down_revision: Union[str, None] = "144006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa_inspect(op.get_bind())
    if not inspector.has_table("ai_execution_reviews"):
        op.create_table(
            "ai_execution_reviews",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("execution_id", sa.Integer(), nullable=False),
            sa.Column("request_id", sa.String(), nullable=False),
            sa.Column("output_type", sa.String(), nullable=False),
            sa.Column("content_hash", sa.String(), nullable=False),
            sa.Column("state", sa.String(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("reviewer", sa.String(), nullable=True),
            sa.Column("reviewed_at", sa.String(), nullable=True),
            sa.Column("comments", sa.Text(), nullable=True),
            sa.Column("applied_at", sa.String(), nullable=True),
            sa.Column("created_at", sa.String(), nullable=False),
            sa.Column("updated_at", sa.String(), nullable=False),
            sa.CheckConstraint(
                "state IN ('WAITING_HUMAN', 'APPROVED', 'REJECTED', 'APPLIED')",
                name="ck_ai_execution_review_state",
            ),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
            sa.ForeignKeyConstraint(["execution_id"], ["ai_executions.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "execution_id", name="uq_ai_execution_review_execution"
            ),
        )
        op.create_index(
            "ix_ai_execution_review_tenant_state",
            "ai_execution_reviews", ["tenant_id", "state"], unique=False,
        )
    if not inspector.has_table("ai_execution_events"):
        op.create_table(
            "ai_execution_events",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("event_id", sa.String(), nullable=False),
            sa.Column("execution_id", sa.String(), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("event_type", sa.String(), nullable=False),
            sa.Column("timestamp", sa.String(), nullable=False),
            sa.Column("actor", sa.String(), nullable=False),
            sa.Column("details_json", sa.Text(), nullable=False),
            sa.Column("integrity_hash", sa.String(), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("event_id"),
        )
        op.create_index(
            "ix_ai_execution_event_execution", "ai_execution_events",
            ["execution_id", "id"], unique=False,
        )
        op.create_index(
            "ix_ai_execution_event_tenant", "ai_execution_events",
            ["tenant_id", "id"], unique=False,
        )


def downgrade() -> None:
    inspector = sa_inspect(op.get_bind())
    if inspector.has_table("ai_execution_events"):
        op.drop_table("ai_execution_events")
    if inspector.has_table("ai_execution_reviews"):
        op.drop_table("ai_execution_reviews")
