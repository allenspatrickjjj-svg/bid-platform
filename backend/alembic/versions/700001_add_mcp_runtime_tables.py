"""Add MCP Runtime tables: mcp_tools, mcp_executions (Phase C-1)

Revision ID: 700001
Revises: 66d9b17d21e4 (latest before)
Create Date: 2026-10-13

W2-B03 P0 修复：补 has_table 幂等守卫（裸 create_table/drop_table 在
create_all 旧库 stamp 后增量升级路径会撞 "table already exists"）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = '700001'
down_revision: Union[str, None] = '66d9b17d21e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    # Create mcp_tools table
    if not _has_table('mcp_tools'):
        op.create_table(
            'mcp_tools',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), nullable=False),
            sa.Column('tool_name', sa.String(length=100), nullable=False),
            sa.Column('display_name', sa.String(length=200), nullable=True),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('parameters', sa.JSON(), nullable=True),
            sa.Column('permission_required', sa.String(length=100), nullable=False),
            sa.Column('enabled', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('tenant_id', 'tool_name', name='uq_mcp_tool_tenant_name'),
            sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_mcp_tools_tenant', ondelete='CASCADE'),
        )
        op.create_index('ix_mcp_tool_tenant', 'mcp_tools', ['tenant_id'], unique=False)
        op.create_index('ix_mcp_tool_name', 'mcp_tools', ['tool_name'], unique=False)

    # Create mcp_executions table
    if not _has_table('mcp_executions'):
        op.create_table(
            'mcp_executions',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), nullable=False),
            sa.Column('execution_id', sa.String(length=100), nullable=False),
            sa.Column('tool_name', sa.String(length=100), nullable=False),
            sa.Column('status', sa.String(length=20), nullable=False),
            sa.Column('started_at', sa.DateTime(), nullable=True),
            sa.Column('completed_at', sa.DateTime(), nullable=True),
            sa.Column('duration_ms', sa.Integer(), nullable=True),
            sa.Column('error_code', sa.String(length=50), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('result_summary', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('tenant_id', 'execution_id', name='uq_mcp_execution_tenant_exec'),
            sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_mcp_executions_tenant', ondelete='CASCADE'),
        )
        op.create_index('ix_mcp_execution_tenant', 'mcp_executions', ['tenant_id'], unique=False)
        op.create_index('ix_mcp_execution_tool', 'mcp_executions', ['tool_name'], unique=False)
        op.create_index('ix_mcp_execution_status', 'mcp_executions', ['status'], unique=False)
        op.create_index('ix_mcp_execution_created', 'mcp_executions', ['created_at'], unique=False)


def downgrade() -> None:
    # Drop indexes first
    if _has_table('mcp_executions'):
        op.drop_index('ix_mcp_execution_created', table_name='mcp_executions')
        op.drop_index('ix_mcp_execution_status', table_name='mcp_executions')
        op.drop_index('ix_mcp_execution_tool', table_name='mcp_executions')
        op.drop_index('ix_mcp_execution_tenant', table_name='mcp_executions')
        op.drop_table('mcp_executions')
    if _has_table('mcp_tools'):
        op.drop_index('ix_mcp_tool_name', table_name='mcp_tools')
        op.drop_index('ix_mcp_tool_tenant', table_name='mcp_tools')
        op.drop_table('mcp_tools')
