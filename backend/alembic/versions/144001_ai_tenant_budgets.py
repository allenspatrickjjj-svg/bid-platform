"""Phase C-5.4 — 租户 Token 预算 + ai_executions.total_tokens 补列（D-12 裁决）。

Revision ID: 144001
Revises: 143002
Create Date: 2026-10-31

背景（docs/authorization-decisions-v1.2.md D-12）：
- 新建 ``ai_tenant_budgets``：租户级月度 token 预算治理配置。
  ``(tenant_id UNIQUE FK, monthly_token_limit nullable, enabled,
  created_at, updated_at)``；nullable limit = 无限制；enabled = 停用
  开关；未配置行 = 不强制（向后兼容：未配置租户行为不变）。用量
  **不落本表**（由 ai_executions 按日历月聚合派生，禁第二权威）。
- 同迁移补 ``ai_executions.total_tokens``（nullable Integer）并回填
  ``total_input_tokens + total_output_tokens``——修复 Phase B 存量
  缺陷：``ai_infra/services.py`` 自 Phase B 起即读写该列
  （complete_execution 赋值 / get_execution_stats_by_tenant 的
  func.sum），但列从未落地 → 赋值静默丢失 + 聚合必 AttributeError
  （GET /api/ai/executions 恒 500，该端点零测试覆盖故未暴露）。

向后兼容：纯新增表 +  nullable 加列 + 回填，既有行与既有代码路径
不受影响。表数：业务表 131 → 132（test_alembic_migration.
EXPECTED_HEAD_TABLES 已同步）。

幂等：create_table 前 has_table 守卫；索引创建前检查存在性；
加列前 inspect 列集合；回填仅动 total_tokens IS NULL 的行（重复
执行零影响）。downgrade 对称：先删索引再 drop 表；删列用 batch
模式（SQLite 安全）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = "144001"
down_revision: Union[str, None] = "143002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BUDGET_TABLE = "ai_tenant_budgets"
BUDGET_INDEX = "ix_ai_tenant_budget_tenant"
EXEC_TABLE = "ai_executions"
NEW_COLUMN = "total_tokens"


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def _indexes(table: str) -> set:
    if not _has_table(table):
        return set()
    return {ix["name"] for ix in sa_inspect(op.get_bind()).get_indexes(table)}


def _columns(table: str) -> set:
    if not _has_table(table):
        return set()
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # ---- ai_tenant_budgets：租户月度 token 预算（一租户一行）----
    if not _has_table(BUDGET_TABLE):
        op.create_table(
            BUDGET_TABLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("monthly_token_limit", sa.Integer(), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("created_at", sa.String(), nullable=False),
            sa.Column("updated_at", sa.String(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", name="uq_ai_tenant_budget_tenant"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"],
                                    name="fk_ai_tenant_budgets_tenant",
                                    ondelete="CASCADE"),
        )
        if BUDGET_INDEX not in _indexes(BUDGET_TABLE):
            op.create_index(BUDGET_INDEX, BUDGET_TABLE, ["tenant_id"],
                            unique=False)

    # ---- ai_executions.total_tokens：补列 + 回填（Phase B 存量缺陷修复）----
    if _has_table(EXEC_TABLE) and NEW_COLUMN not in _columns(EXEC_TABLE):
        op.add_column(EXEC_TABLE,
                      sa.Column(NEW_COLUMN, sa.Integer(), nullable=True))
        # 既有行回填：input + output（两列 NOT NULL server_default 0，
        # COALESCE 仅作纵深防御）；幂等——仅动 IS NULL 行。
        op.execute(
            f"UPDATE {EXEC_TABLE} SET {NEW_COLUMN} = "
            f"COALESCE(total_input_tokens, 0) + COALESCE(total_output_tokens, 0) "
            f"WHERE {NEW_COLUMN} IS NULL"
        )


def downgrade() -> None:
    # ---- ai_executions.total_tokens：删列（batch 模式，SQLite 安全）----
    if _has_table(EXEC_TABLE) and NEW_COLUMN in _columns(EXEC_TABLE):
        with op.batch_alter_table(EXEC_TABLE) as batch:
            batch.drop_column(NEW_COLUMN)

    # ---- ai_tenant_budgets：先删索引再 drop 表 ----
    if _has_table(BUDGET_TABLE):
        existing_indexes = _indexes(BUDGET_TABLE)
        if BUDGET_INDEX in existing_indexes:
            op.drop_index(BUDGET_INDEX, table_name=BUDGET_TABLE)
        op.drop_table(BUDGET_TABLE)
