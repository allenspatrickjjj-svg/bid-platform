"""Add Context Intelligence tables: agent_context_snapshots (Phase C-3)

Revision ID: 900001
Revises: 800001
Create Date: 2026-10-13

W2-B03 P0 修复：① 补 has_table 幂等守卫；② 补 context_hash 列
（ORM AgentContextSnapshot.context_hash，snapshot.py 写入并做完整性校验）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = '900001'
down_revision: Union[str, None] = '800001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    # Create agent_context_snapshots table
    if not _has_table('agent_context_snapshots'):
        op.create_table(
            'agent_context_snapshots',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('snapshot_id', sa.String(length=100), nullable=False),
            sa.Column('execution_id', sa.String(length=100), nullable=False),
            sa.Column('source_versions', sa.JSON(), nullable=True),
            sa.Column('context_hash', sa.String(length=40), nullable=True),
            sa.Column('is_complete', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('is_archived', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('tenant_id', 'snapshot_id', name='uq_context_snapshot_tenant_id'),
            sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_context_snapshots_tenant', ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name='fk_context_snapshots_project', ondelete='CASCADE'),
        )
        # Create indexes for context snapshots (performance)
        op.create_index('ix_context_snapshot_tenant', 'agent_context_snapshots', ['tenant_id'], unique=False)
        op.create_index('ix_context_snapshot_project', 'agent_context_snapshots', ['project_id'], unique=False)
        op.create_index('ix_context_snapshot_execution', 'agent_context_snapshots', ['execution_id'], unique=False)
        op.create_index('ix_context_snapshot_created', 'agent_context_snapshots', ['created_at'], unique=False)


def downgrade() -> None:
    # Drop indexes first
    if _has_table('agent_context_snapshots'):
        op.drop_index('ix_context_snapshot_created', table_name='agent_context_snapshots')
        op.drop_index('ix_context_snapshot_execution', table_name='agent_context_snapshots')
        op.drop_index('ix_context_snapshot_project', table_name='agent_context_snapshots')
        op.drop_index('ix_context_snapshot_tenant', table_name='agent_context_snapshots')
        # Drop table
        op.drop_table('agent_context_snapshots')
