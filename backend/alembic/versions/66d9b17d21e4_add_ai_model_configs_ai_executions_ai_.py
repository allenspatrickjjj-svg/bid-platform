"""add ai_model_configs ai_executions ai_token_usage tables (phase 2)

Revision ID: 66d9b17d21e4
Revises: 139001
Create Date: 2026-10-13 11:54:25.312726

W2-B03 P0 修复（重写）。

【原文件问题】本迁移此前是 `alembic revision --autogenerate` 对某开发库
生成的原始差异：标题承诺「add ai_model_configs / ai_executions /
ai_execution_token_usage tables (phase 2)」，函数体内却**完全没有建这三张
表**，而是在几十张既有表上 drop_index / drop_constraint /
create_foreign_key / alter_column 的漂移噪音。后果：

1. SQLite 下第一个 op.create_foreign_key 即抛
   ``NotImplementedError: No support for ALTER of constraints``；
2. 全新库 init_db() → alembic upgrade head 必失败 → 依赖建库的测试全挂；
3. 即便绕过 SQLite，那些 drop_constraint 在干净库上同样会失败
   （约束名来自开发库，迁移链建出的库没有这些名字）；
4. 与 ORM metadata 零漂移守卫（tests/test_alembic_migration.py）冲突。

【重写内容】按 models.py 中 AIModelConfig / AIExecution /
AIExecutionTokenUsage 三个 ORM 类的权威定义建表（列名、可空性、
索引、唯一约束、外键一一对应），仅使用 SQLite 安全的 DDL
（create_table / create_index / create_unique_constraint），
并加 has_table 幂等守卫（重复执行不报错）。downgrade 对称删表。

无数据回填（新表）；无 secrets；不改动任何既有表。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = '66d9b17d21e4'
down_revision: Union[str, Sequence[str], None] = '139001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    """幂等守卫：表已存在则跳过（与项目既有迁移守卫风格一致）。"""
    return sa_inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    # ---- ai_model_configs：租户级 AI 模型/Provider 配置 ----
    if not _has_table('ai_model_configs'):
        op.create_table(
            'ai_model_configs',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), nullable=False),
            sa.Column('model_id', sa.String(), nullable=False),
            sa.Column('provider_id', sa.String(), nullable=False),
            sa.Column('display_name', sa.String(), nullable=False),
            sa.Column('enabled', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('api_key_ref', sa.String(), nullable=True),
            sa.Column('base_url', sa.String(), nullable=True),
            sa.Column('model_version', sa.String(), nullable=True),
            sa.Column('capabilities', sa.String(), nullable=True),
            sa.Column('input_cost_per_1k', sa.Float(), nullable=True),
            sa.Column('output_cost_per_1k', sa.Float(), nullable=True),
            sa.Column('context_window', sa.Integer(), nullable=True),
            sa.Column('max_output', sa.Integer(), nullable=True),
            sa.Column('meta', sa.String(), nullable=True),
            sa.Column('created_at', sa.String(), nullable=False),
            sa.Column('updated_at', sa.String(), nullable=False),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('tenant_id', 'model_id', name='uq_ai_model_config_tenant_model'),
            sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_ai_model_configs_tenant'),
        )
        op.create_index('ix_ai_model_config_tenant', 'ai_model_configs', ['tenant_id'], unique=False)
        op.create_index('ix_ai_model_config_provider', 'ai_model_configs', ['provider_id'], unique=False)

    # ---- ai_executions：AI 执行记录（provider 级追溯与审计） ----
    if not _has_table('ai_executions'):
        op.create_table(
            'ai_executions',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), nullable=False),
            sa.Column('request_id', sa.String(), nullable=False),
            sa.Column('trace_id', sa.String(), nullable=True),
            sa.Column('model_id', sa.String(), nullable=False),
            sa.Column('provider_id', sa.String(), nullable=False),
            sa.Column('task_type', sa.String(), nullable=False),
            sa.Column('idempotency_key', sa.String(), nullable=True),
            sa.Column('status', sa.String(), nullable=False),
            sa.Column('finish_reason', sa.String(), nullable=True),
            sa.Column('input_digest', sa.String(), nullable=True),
            sa.Column('output_digest', sa.String(), nullable=True),
            sa.Column('started_at', sa.String(), nullable=False),
            sa.Column('completed_at', sa.String(), nullable=True),
            sa.Column('duration_ms', sa.Integer(), nullable=True),
            sa.Column('total_input_tokens', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('total_output_tokens', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('estimated_cost', sa.Float(), nullable=False, server_default='0'),
            sa.Column('error_code', sa.String(), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('created_at', sa.String(), nullable=False),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('request_id', name='uq_ai_execution_request'),
            sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_ai_executions_tenant'),
        )
        op.create_index('ix_ai_execution_tenant', 'ai_executions', ['tenant_id'], unique=False)
        op.create_index('ix_ai_execution_request', 'ai_executions', ['request_id'], unique=False)
        op.create_index('ix_ai_execution_time', 'ai_executions', ['created_at'], unique=False)

    # ---- ai_execution_token_usage：逐执行 token 记账与成本 ----
    if not _has_table('ai_execution_token_usage'):
        op.create_table(
            'ai_execution_token_usage',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('tenant_id', sa.Integer(), nullable=False),
            sa.Column('execution_id', sa.Integer(), nullable=False),
            sa.Column('request_id', sa.String(), nullable=False),
            sa.Column('provider_id', sa.String(), nullable=False),
            sa.Column('model_id', sa.String(), nullable=False),
            sa.Column('input_tokens', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('output_tokens', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('total_tokens', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('input_cost', sa.Float(), nullable=False, server_default='0'),
            sa.Column('output_cost', sa.Float(), nullable=False, server_default='0'),
            sa.Column('total_cost', sa.Float(), nullable=False, server_default='0'),
            sa.Column('input_cost_per_1k', sa.Float(), nullable=False),
            sa.Column('output_cost_per_1k', sa.Float(), nullable=False),
            sa.Column('created_at', sa.String(), nullable=False),
            sa.PrimaryKeyConstraint('id'),
            sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_ai_token_usage_tenant'),
            sa.ForeignKeyConstraint(['execution_id'], ['ai_executions.id'], name='fk_ai_token_usage_execution'),
        )
        op.create_index('ix_ai_token_usage_execution', 'ai_execution_token_usage', ['execution_id'], unique=False)
        op.create_index('ix_ai_token_usage_tenant', 'ai_execution_token_usage', ['tenant_id'], unique=False)


def downgrade() -> None:
    # 先删依赖 ai_executions 的记账表，再删执行记录与配置。
    if _has_table('ai_execution_token_usage'):
        op.drop_index('ix_ai_token_usage_tenant', table_name='ai_execution_token_usage')
        op.drop_index('ix_ai_token_usage_execution', table_name='ai_execution_token_usage')
        op.drop_table('ai_execution_token_usage')
    if _has_table('ai_executions'):
        op.drop_index('ix_ai_execution_time', table_name='ai_executions')
        op.drop_index('ix_ai_execution_request', table_name='ai_executions')
        op.drop_index('ix_ai_execution_tenant', table_name='ai_executions')
        op.drop_table('ai_executions')
    if _has_table('ai_model_configs'):
        op.drop_index('ix_ai_model_config_provider', table_name='ai_model_configs')
        op.drop_index('ix_ai_model_config_tenant', table_name='ai_model_configs')
        op.drop_table('ai_model_configs')
