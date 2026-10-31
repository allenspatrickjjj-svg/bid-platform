"""Phase C-5.8 — mcp_tool_versions.permission_required 版本级权限（D-17 裁决）。

Revision ID: 144004
Revises: 144003
Create Date: 2026-10-31

背景（docs/authorization-decisions-v1.2.md D-17 scope ①）：
C5 计划 §3.2 / §5「Tool Permission Model Enhanced」要求
「Tool version permissions can differ」——工具级权限
（``mcp_tools.permission_required``）自 Phase C-1 起已存在并由
``executor._check_permission`` 强制执行，但版本表自 C-5.1 起只有
version / changelog / deprecated，无法让同一工具的不同版本要求
不同权限。本迁移新增 ``mcp_tool_versions.permission_required``
（String(100) nullable）。

- **nullable 语义 = 继承工具级权限**：存量行天然 NULL，零行为变化、
  无回填；生效权限由 ``effective_permission()`` 显式解析为
  ``version.permission_required or tool.permission_required``
  （显式继承，非「缺失即放行」——工具级列仍是 NOT NULL 兜底）；
- **加列非加表**：业务表数 133 不变
  （test_alembic_migration.EXPECTED_HEAD_TABLES 不变）；
- 登记期校验在服务层（未知权限码 → 拒绝登记），非 DB 约束：
  权限码集合由 RBAC Permission 表在运行期决定，不宜写死为 FK。

幂等：加列前 inspect 列集合守卫（重复执行零影响）。downgrade
对称：batch 模式删列（SQLite 安全）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = "144004"
down_revision: Union[str, None] = "144003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

VERSION_TABLE = "mcp_tool_versions"
NEW_COLUMN = "permission_required"


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set:
    if not _has_table(table):
        return set()
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # ---- mcp_tool_versions.permission_required：版本级权限（NULL = 继承）----
    if _has_table(VERSION_TABLE) and NEW_COLUMN not in _columns(VERSION_TABLE):
        op.add_column(VERSION_TABLE,
                      sa.Column(NEW_COLUMN, sa.String(length=100), nullable=True))
    # 无回填：既有版本行的 NULL 即「继承工具级权限」，语义与迁移前一致


def downgrade() -> None:
    # ---- mcp_tool_versions.permission_required：删列（batch 模式，SQLite 安全）----
    if _has_table(VERSION_TABLE) and NEW_COLUMN in _columns(VERSION_TABLE):
        with op.batch_alter_table(VERSION_TABLE) as batch:
            batch.drop_column(NEW_COLUMN)
