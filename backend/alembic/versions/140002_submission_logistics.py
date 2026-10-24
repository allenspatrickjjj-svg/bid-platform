"""submission_logistics —— Phase 39.1 递交/封装/开标物流留痕

Revision ID: 140002
Revises: 140001
Create Date: 2026-10-24 09:05:00.000000

支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 39
  "递交/封装/开标物流记录（复用里程碑域）；电子投标上传回执/最终递交确认"
  Acceptance："递交全过程留痕"。

新增一张表：
  - submission_logistics：四类记录（package / upload_receipt / final_submit / opening），
    可选关联 tender（业务归属）与 project_milestones（计划节点），
    承载 occurred_at / carrier / tracking_no / receipt_no / receipt_channel /
    location / handler / note 与 confirmed_by / confirmed_at（服务端身份）。

幂等：与 139011/140001 同模板（_has_table / _has_index 守卫）。
表数：业务表 127 → 128（test_alembic_migration.EXPECTED_HEAD_TABLES 同步；
pg_smoke 为下限断言不受影响）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '140002'
down_revision: Union[str, Sequence[str], None] = '140001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'submission_logistics'
IX_TENDER = 'ix_submission_logistics_tenant_tender'
IX_MILESTONE = 'ix_submission_logistics_tenant_milestone'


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
            sa.Column('milestone_id', sa.Integer(),
                      sa.ForeignKey('project_milestones.id'), nullable=True),
            sa.Column('record_type', sa.String(), nullable=False),
            sa.Column('status', sa.String(), nullable=False,
                      server_default='planned'),
            sa.Column('occurred_at', sa.String(), nullable=True),
            sa.Column('carrier', sa.String(), nullable=True),
            sa.Column('tracking_no', sa.String(), nullable=True),
            sa.Column('receipt_no', sa.String(), nullable=True),
            sa.Column('receipt_channel', sa.String(), nullable=True),
            sa.Column('location', sa.String(), nullable=True),
            sa.Column('handler', sa.String(), nullable=True),
            sa.Column('note', sa.String(), nullable=True),
            sa.Column('confirmed_by', sa.String(), nullable=True),
            sa.Column('confirmed_at', sa.String(), nullable=True),
            sa.Column('created_by', sa.String(), nullable=False),
            sa.Column('created_at', sa.String(), nullable=False),
            sa.Column('updated_at', sa.String(), nullable=True),
            sa.CheckConstraint(
                "record_type IN ('package', 'upload_receipt', "
                "'final_submit', 'opening')",
                name='ck_submission_logistics_type'),
            sa.CheckConstraint(
                "status IN ('planned', 'done', 'cancelled')",
                name='ck_submission_logistics_status'),
            sa.CheckConstraint(
                "receipt_channel IS NULL OR receipt_channel IN "
                "('electronic', 'onsite', 'courier')",
                name='ck_submission_logistics_channel'),
        )
    if not _has_index(bind, TABLE, IX_TENDER):
        op.create_index(IX_TENDER, TABLE, ['tenant_id', 'tender_id'])
    if not _has_index(bind, TABLE, IX_MILESTONE):
        op.create_index(IX_MILESTONE, TABLE, ['tenant_id', 'milestone_id'])


def downgrade() -> None:
    bind = op.get_bind()
    if _has_index(bind, TABLE, IX_MILESTONE):
        op.drop_index(IX_MILESTONE, table_name=TABLE)
    if _has_index(bind, TABLE, IX_TENDER):
        op.drop_index(IX_TENDER, table_name=TABLE)
    if _has_table(bind, TABLE):
        op.drop_table(TABLE)
