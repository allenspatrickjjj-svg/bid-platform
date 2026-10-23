"""project_milestones + reminders —— Phase 38 项目时间控制与主动提醒

Revision ID: 140001
Revises: 139011
Create Date: 2026-10-23 21:40:00.000000

支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 38
  Goal：建立 ProjectMilestone + Reminder，覆盖投标全过程时间节点与主动提醒；
  Acceptance：可由 bid_deadline 倒排各里程碑并主动提醒；计划 vs 实际可视。

新增两张表：
  - project_milestones：定稿/打印/封装/出发/到达/上传/递交 七类节点，
    planned_at / actual_at 承载计划 vs 实际；buffer_minutes 为倒排余量；
    地点/交通/住宿/CA-UKey 为 spec 显式要求的随行元信息（显式列非 JSON blob）。
  - reminders：站内提醒（channel 仅 in_app，spec Non-goals 不接外部邮件/短信），
    remind_at 为绝对触发时间，status pending → sent 幂等只发一次。

幂等：legacy 库可能已由 Base.metadata.create_all 建好这些表（init_db 的
stamped 分支），与 139011 同模板用 _has_table / _has_index 守卫。

表数：业务表 125 → 127（test_alembic_migration.EXPECTED_HEAD_TABLES 已同步；
pg_smoke 为下限断言不受影响）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '140001'
down_revision: Union[str, Sequence[str], None] = '139011'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MILESTONES = 'project_milestones'
REMINDERS = 'reminders'

IX_MILESTONE_TENDER = 'ix_project_milestone_tenant_tender'
IX_MILESTONE_PROJECT = 'ix_project_milestone_tenant_project'
IX_REMINDER_DUE = 'ix_reminder_tenant_due'
IX_REMINDER_MILESTONE = 'ix_reminder_milestone'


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

    if not _has_table(bind, MILESTONES):
        op.create_table(
            MILESTONES,
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'),
                      nullable=False),
            sa.Column('biz_project_id', sa.Integer(),
                      sa.ForeignKey('biz_projects.id'), nullable=True),
            sa.Column('tender_id', sa.Integer(), sa.ForeignKey('tenders.id'),
                      nullable=True),
            sa.Column('milestone_type', sa.String(), nullable=False),
            sa.Column('title', sa.String(), nullable=False),
            sa.Column('planned_at', sa.String(), nullable=True),
            sa.Column('actual_at', sa.String(), nullable=True),
            sa.Column('buffer_minutes', sa.Integer(), nullable=True),
            sa.Column('location', sa.String(), nullable=True),
            sa.Column('transport', sa.String(), nullable=True),
            sa.Column('lodging', sa.String(), nullable=True),
            sa.Column('ca_ukey', sa.String(), nullable=True),
            sa.Column('status', sa.String(), nullable=False,
                      server_default='pending'),
            sa.Column('created_by', sa.String(), nullable=False),
            sa.Column('created_at', sa.String(), nullable=False),
            sa.Column('updated_at', sa.String(), nullable=True),
            sa.CheckConstraint(
                "milestone_type IN ('finalize', 'print', 'package', "
                "'depart', 'arrive', 'upload', 'submit')",
                name='ck_project_milestone_type'),
            sa.CheckConstraint(
                "status IN ('pending', 'done', 'missed', 'cancelled')",
                name='ck_project_milestone_status'),
            sa.CheckConstraint(
                "buffer_minutes IS NULL OR buffer_minutes >= 0",
                name='ck_project_milestone_buffer_non_negative'),
        )

    if not _has_table(bind, REMINDERS):
        op.create_table(
            REMINDERS,
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'),
                      nullable=False),
            sa.Column('milestone_id', sa.Integer(),
                      sa.ForeignKey('project_milestones.id'), nullable=False),
            sa.Column('remind_at', sa.String(), nullable=False),
            sa.Column('lead_minutes', sa.Integer(), nullable=True),
            sa.Column('channel', sa.String(), nullable=False,
                      server_default='in_app'),
            sa.Column('status', sa.String(), nullable=False,
                      server_default='pending'),
            sa.Column('message', sa.String(), nullable=True),
            sa.Column('sent_at', sa.String(), nullable=True),
            sa.Column('created_by', sa.String(), nullable=False),
            sa.Column('created_at', sa.String(), nullable=False),
            sa.CheckConstraint("channel IN ('in_app')",
                               name='ck_reminder_channel'),
            sa.CheckConstraint(
                "status IN ('pending', 'sent', 'cancelled', 'dismissed')",
                name='ck_reminder_status'),
            sa.CheckConstraint(
                "lead_minutes IS NULL OR lead_minutes >= 0",
                name='ck_reminder_lead_non_negative'),
        )

    if not _has_index(bind, MILESTONES, IX_MILESTONE_TENDER):
        op.create_index(IX_MILESTONE_TENDER, MILESTONES, ['tenant_id', 'tender_id'])
    if not _has_index(bind, MILESTONES, IX_MILESTONE_PROJECT):
        op.create_index(IX_MILESTONE_PROJECT, MILESTONES,
                        ['tenant_id', 'biz_project_id'])
    if not _has_index(bind, REMINDERS, IX_REMINDER_DUE):
        op.create_index(IX_REMINDER_DUE, REMINDERS,
                        ['tenant_id', 'status', 'remind_at'])
    if not _has_index(bind, REMINDERS, IX_REMINDER_MILESTONE):
        op.create_index(IX_REMINDER_MILESTONE, REMINDERS,
                        ['tenant_id', 'milestone_id'])


def downgrade() -> None:
    bind = op.get_bind()

    # 逆序：先删子表（reminders 外键指向 project_milestones）的索引与表。
    if _has_index(bind, REMINDERS, IX_REMINDER_MILESTONE):
        op.drop_index(IX_REMINDER_MILESTONE, table_name=REMINDERS)
    if _has_index(bind, REMINDERS, IX_REMINDER_DUE):
        op.drop_index(IX_REMINDER_DUE, table_name=REMINDERS)
    if _has_table(bind, REMINDERS):
        op.drop_table(REMINDERS)

    if _has_index(bind, MILESTONES, IX_MILESTONE_PROJECT):
        op.drop_index(IX_MILESTONE_PROJECT, table_name=MILESTONES)
    if _has_index(bind, MILESTONES, IX_MILESTONE_TENDER):
        op.drop_index(IX_MILESTONE_TENDER, table_name=MILESTONES)
    if _has_table(bind, MILESTONES):
        op.drop_table(MILESTONES)
