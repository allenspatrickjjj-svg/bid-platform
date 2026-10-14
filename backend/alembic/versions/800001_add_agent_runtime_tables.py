"""Add Agent Runtime tables: agent_definitions, agent_tasks, agent_execution_steps (Phase C-2)

Revision ID: 800001
Revises: 700001
Create Date: 2026-10-13

W2-B03 P0 修复：补 has_table 幂等守卫。原文件裸 create_table /
drop_table，在「create_all 旧库 stamp 后增量升级」路径
（tests/test_alembic_migration.py::test_legacy_db_stamped_without_data_loss）
会撞 "table already exists"；与 66d9b17d21e4 的守卫风格保持一致。
另补 agent_tasks.tender_id 列（ORM AgentTask.tender_id 零漂移）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = '800001'
down_revision: Union[str, None] = '700001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    # Create agent_definitions table
    if not _has_table('agent_definitions'):
        op.create_table(
            'agent_definitions',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), nullable=False),
            sa.Column('name', sa.String(length=100), nullable=False),
            sa.Column('display_name', sa.String(length=200), nullable=True),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('capabilities', sa.JSON(), nullable=True),
            sa.Column('config', sa.JSON(), nullable=True),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='active'),
            sa.Column('enabled', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('tenant_id', 'name', name='uq_agent_def_tenant_name'),
            sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_agent_definitions_tenant', ondelete='CASCADE'),
        )
        op.create_index('ix_agent_def_tenant', 'agent_definitions', ['tenant_id'], unique=False)
        op.create_index('ix_agent_def_status', 'agent_definitions', ['status'], unique=False)

    # Create agent_tasks table
    if not _has_table('agent_tasks'):
        op.create_table(
            'agent_tasks',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), nullable=False),
            sa.Column('agent_id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=True),
            sa.Column('tender_id', sa.Integer(), nullable=True),
            sa.Column('request_id', sa.String(length=100), nullable=False),
            sa.Column('status', sa.String(length=30), nullable=False, server_default='CREATED'),
            sa.Column('input_context_hash', sa.String(64), nullable=True),
            sa.Column('output_summary', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('started_at', sa.DateTime(), nullable=True),
            sa.Column('completed_at', sa.DateTime(), nullable=True),
            sa.Column('duration_ms', sa.Integer(), nullable=True),
            sa.Column('error_code', sa.String(length=50), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('tenant_id', 'request_id', name='uq_agent_task_tenant_request'),
            sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_agent_tasks_tenant', ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['agent_id'], ['agent_definitions.id'], name='fk_agent_tasks_definition', ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name='fk_agent_tasks_project', ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['tender_id'], ['tenders.id'], name='fk_agent_tasks_tender', ondelete='SET NULL'),
        )
        op.create_index('ix_agent_task_tenant', 'agent_tasks', ['tenant_id'], unique=False)
        op.create_index('ix_agent_task_agent', 'agent_tasks', ['agent_id'], unique=False)
        op.create_index('ix_agent_task_status', 'agent_tasks', ['status'], unique=False)
        op.create_index('ix_agent_task_created', 'agent_tasks', ['created_at'], unique=False)

    # Create agent_execution_steps table
    if not _has_table('agent_execution_steps'):
        op.create_table(
            'agent_execution_steps',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('task_id', sa.Integer(), nullable=False),
            sa.Column('step_type', sa.String(length=30), nullable=False),
            sa.Column('tool_name', sa.String(length=100), nullable=True),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='created'),
            sa.Column('input_params', sa.JSON(), nullable=True),
            sa.Column('result_summary', sa.Text(), nullable=True),
            sa.Column('result_metadata', sa.JSON(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('started_at', sa.DateTime(), nullable=True),
            sa.Column('completed_at', sa.DateTime(), nullable=True),
            sa.Column('duration_ms', sa.Integer(), nullable=True),
            sa.Column('error_code', sa.String(length=50), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.ForeignKeyConstraint(['task_id'], ['agent_tasks.id'], name='fk_agent_execution_steps_task', ondelete='CASCADE'),
        )
        op.create_index('ix_agent_step_task', 'agent_execution_steps', ['task_id'], unique=False)
        op.create_index('ix_agent_step_type', 'agent_execution_steps', ['step_type'], unique=False)
        op.create_index('ix_agent_step_status', 'agent_execution_steps', ['status'], unique=False)
        op.create_index('ix_agent_step_created', 'agent_execution_steps', ['created_at'], unique=False)


def downgrade() -> None:
    # Drop tables in reverse order (constraint dependencies)
    if _has_table('agent_execution_steps'):
        op.drop_index('ix_agent_step_created', table_name='agent_execution_steps')
        op.drop_index('ix_agent_step_status', table_name='agent_execution_steps')
        op.drop_index('ix_agent_step_type', table_name='agent_execution_steps')
        op.drop_index('ix_agent_step_task', table_name='agent_execution_steps')
        op.drop_table('agent_execution_steps')

    if _has_table('agent_tasks'):
        op.drop_index('ix_agent_task_created', table_name='agent_tasks')
        op.drop_index('ix_agent_task_status', table_name='agent_tasks')
        op.drop_index('ix_agent_task_agent', table_name='agent_tasks')
        op.drop_index('ix_agent_task_tenant', table_name='agent_tasks')
        op.drop_table('agent_tasks')

    if _has_table('agent_definitions'):
        op.drop_index('ix_agent_def_status', table_name='agent_definitions')
        op.drop_index('ix_agent_def_tenant', table_name='agent_definitions')
        op.drop_table('agent_definitions')
