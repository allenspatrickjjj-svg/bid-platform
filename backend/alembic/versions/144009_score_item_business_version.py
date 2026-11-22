"""APPLY-01C — add business version to score items for apply optimistic locking.

Revision ID: 144009
Revises: 144008
Create Date: 2026-11-22

``review.version`` tracks the approval record; this new column tracks the
*business row* so a stale AI result cannot silently overwrite newer edits.
Historical rows default to 0.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


revision: str = "144009"
down_revision: Union[str, None] = "144008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa_inspect(op.get_bind())
    columns = {c["name"] for c in inspector.get_columns("score_items")}
    if "version" not in columns:
        op.add_column(
            "score_items",
            sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    inspector = sa_inspect(op.get_bind())
    columns = {c["name"] for c in inspector.get_columns("score_items")}
    if "version" in columns:
        op.drop_column("score_items", "version")
