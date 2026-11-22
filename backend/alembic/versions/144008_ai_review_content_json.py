"""APPLY-01A — persist the final AI output next to its review.

Revision ID: 144008
Revises: 144007
Create Date: 2026-11-22

Adds ``ai_execution_reviews.content_json`` so that a later approval request can
recover the exact payload the user is approving. Historical rows keep NULL —
their original content was never stored and must not be fabricated.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


revision: str = "144008"
down_revision: Union[str, None] = "144007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa_inspect(op.get_bind())
    columns = {c["name"] for c in inspector.get_columns("ai_execution_reviews")}
    if "content_json" not in columns:
        op.add_column(
            "ai_execution_reviews",
            sa.Column("content_json", sa.Text(), nullable=True),
        )


def downgrade() -> None:
    inspector = sa_inspect(op.get_bind())
    columns = {c["name"] for c in inspector.get_columns("ai_execution_reviews")}
    if "content_json" in columns:
        op.drop_column("ai_execution_reviews", "content_json")
