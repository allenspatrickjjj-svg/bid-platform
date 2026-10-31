"""Phase C-5.5 — ai_executions.failover_trail 回退轨迹列（D-13 裁决）。

Revision ID: 144002
Revises: 144001
Create Date: 2026-10-31

背景（docs/authorization-decisions-v1.2.md D-13 scope ④）：
Multi-Provider Routing 的 failover 循环（AIGateway.execute attempt
循环）需要持久化**回退轨迹**：最终成功的执行行须能回答「它在
成功前失败/跳过了哪些候选」。新增 ``ai_executions.failover_trail``
（Text nullable）——JSON 序列化的 trail 条目列表（provider_id /
model_id / outcome / error_code）。

- **nullable 语义 = 无回退**：单 attempt 直接成功的执行不写该列
  （零行为变化，既有行天然 NULL，无回填）；
- **加列非加表**：业务表数 132 不变
  （test_alembic_migration.EXPECTED_HEAD_TABLES 不变）；
- 响应侧 ``AIInfraResponse.metadata["failover_attempts"]`` 与
  落库列同源（services.complete_execution 序列化写入）。

幂等：加列前 inspect 列集合守卫（重复执行零影响）。downgrade
对称：batch 模式删列（SQLite 安全）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = "144002"
down_revision: Union[str, None] = "144001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EXEC_TABLE = "ai_executions"
NEW_COLUMN = "failover_trail"


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set:
    if not _has_table(table):
        return set()
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # ---- ai_executions.failover_trail：回退轨迹（nullable = 无回退）----
    if _has_table(EXEC_TABLE) and NEW_COLUMN not in _columns(EXEC_TABLE):
        op.add_column(EXEC_TABLE,
                      sa.Column(NEW_COLUMN, sa.Text(), nullable=True))
    # 无回填：既有行无 failover 语义，天然 NULL 即「无回退」


def downgrade() -> None:
    # ---- ai_executions.failover_trail：删列（batch 模式，SQLite 安全）----
    if _has_table(EXEC_TABLE) and NEW_COLUMN in _columns(EXEC_TABLE):
        with op.batch_alter_table(EXEC_TABLE) as batch:
            batch.drop_column(NEW_COLUMN)
