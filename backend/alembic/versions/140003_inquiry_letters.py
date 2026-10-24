"""inquiry_letters —— Phase 39.2 问询函（澄清函）canonical 域

Revision ID: 140003
Revises: 140002
Create Date: 2026-10-24 09:20:00.000000

支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 39
  "问询函 AI 起草+落库+发函/回函跟踪"；Acceptance："问询函落库可跟踪"。

与 legacy `inquiries` 并存（不删不改，NO dual-write）：legacy 为 V0.1 单体域，
本表为 canonical 域（挂 tenders，承载 DRAFT→SENT→REPLIED→CLOSED 生命周期）。

幂等：与 139011/140001/140002 同模板。
表数：业务表 128 → 129（test_alembic_migration.EXPECTED_HEAD_TABLES 同步）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '140003'
down_revision: Union[str, Sequence[str], None] = '140002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'inquiry_letters'
IX_TENDER = 'ix_inquiry_letter_tenant_tender'
IX_STATUS = 'ix_inquiry_letter_tenant_status'


def _has_table(bind, name: str) -> bool:
    return name in sa.inspect(bind).get_table_names()


def _has_index(bind, table: str, name: str) -> bool:
    if not _has_table(bind, table):
        return False
    try:
        return any(ix.get('name') == name
                   for ix in sa.inspect(bind).get_indexes(table))
    except Exception:  # noqa: BLE001
        return False


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_table(bind, TABLE):
        op.create_table(
            TABLE,
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'),
                      nullable=False),
            sa.Column('tender_id', sa.Integer(), sa.ForeignKey('tenders.id'),
                      nullable=True),
            sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'),
                      nullable=True),
            sa.Column('reference_no', sa.String(), nullable=True),
            sa.Column('topic', sa.String(), nullable=False),
            sa.Column('source_ref', sa.String(), nullable=True),
            sa.Column('question', sa.Text(), nullable=False),
            sa.Column('draft_body', sa.Text(), nullable=True),
            sa.Column('ai_engine', sa.String(), nullable=True),
            sa.Column('ai_note', sa.String(), nullable=True),
            sa.Column('status', sa.String(), nullable=False,
                      server_default='DRAFT'),
            sa.Column('sent_at', sa.String(), nullable=True),
            sa.Column('sent_by', sa.String(), nullable=True),
            sa.Column('sent_channel', sa.String(), nullable=True),
            sa.Column('reply_body', sa.Text(), nullable=True),
            sa.Column('replied_at', sa.String(), nullable=True),
            sa.Column('reply_ref', sa.String(), nullable=True),
            sa.Column('created_by', sa.String(), nullable=False),
            sa.Column('created_at', sa.String(), nullable=False),
            sa.Column('updated_at', sa.String(), nullable=True),
            sa.CheckConstraint(
                "status IN ('DRAFT', 'SENT', 'REPLIED', 'CLOSED', 'CANCELLED')",
                name='ck_inquiry_letter_status'),
            sa.CheckConstraint(
                "sent_channel IS NULL OR sent_channel IN "
                "('email', 'platform', 'onsite', 'other')",
                name='ck_inquiry_letter_channel'),
            sa.CheckConstraint(
                "status <> 'SENT' OR (draft_body IS NOT NULL AND "
                "TRIM(draft_body) <> '')",
                name='ck_inquiry_letter_sent_needs_body'),
        )
    if not _has_index(bind, TABLE, IX_TENDER):
        op.create_index(IX_TENDER, TABLE, ['tenant_id', 'tender_id'])
    if not _has_index(bind, TABLE, IX_STATUS):
        op.create_index(IX_STATUS, TABLE, ['tenant_id', 'status'])


def downgrade() -> None:
    bind = op.get_bind()
    if _has_index(bind, TABLE, IX_STATUS):
        op.drop_index(IX_STATUS, table_name=TABLE)
    if _has_index(bind, TABLE, IX_TENDER):
        op.drop_index(IX_TENDER, table_name=TABLE)
    if _has_table(bind, TABLE):
        op.drop_table(TABLE)
