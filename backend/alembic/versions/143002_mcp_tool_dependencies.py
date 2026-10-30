"""Phase C-5.2 — MCP Tool 依赖图（D-10 裁决）。

Revision ID: 143002
Revises: 143001
Create Date: 2026-10-30

背景（docs/authorization-decisions-v1.2.md D-10）：
- 新建 ``mcp_tool_dependencies``：工具级依赖边「tool depends on another
  tool」（同租户），声明时禁环/禁自依赖（服务层 fail closed），执行时由
  executor 对依赖传递闭包做可用性门禁；
- 双 FK 指向 ``mcp_tools.id``（含 tenant_id 复合隔离语义）；
  ``UNIQUE(tenant_id, mcp_tool_id, depends_on_tool_id)`` 防重复声明；
- 存量无依赖数据需要回填——新表天然从空图开始。

向后兼容：纯新增表，既有行与既有代码路径不受影响。表数：业务表
130 → 131（test_alembic_migration.EXPECTED_HEAD_TABLES 已同步）。

幂等：create_table 前 has_table 守卫；索引创建前检查存在性。
downgrade 对称：先删索引，再 drop 表。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = "143002"
down_revision: Union[str, None] = "143001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEP_TABLE = "mcp_tool_dependencies"
DEP_INDEXES = (
    ("ix_mcp_tool_dep_tenant", ["tenant_id"]),
    ("ix_mcp_tool_dep_tool", ["mcp_tool_id"]),
    ("ix_mcp_tool_dep_depends_on", ["depends_on_tool_id"]),
)


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def _indexes(table: str) -> set:
    if not _has_table(table):
        return set()
    return {ix["name"] for ix in sa_inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    if not _has_table(DEP_TABLE):
        op.create_table(
            DEP_TABLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("mcp_tool_id", sa.Integer(), nullable=False),
            sa.Column("depends_on_tool_id", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "mcp_tool_id", "depends_on_tool_id",
                                name="uq_mcp_tool_dep_tenant_pair"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"],
                                    name="fk_mcp_tool_dep_tenant",
                                    ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["mcp_tool_id"], ["mcp_tools.id"],
                                    name="fk_mcp_tool_dep_tool",
                                    ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["depends_on_tool_id"], ["mcp_tools.id"],
                                    name="fk_mcp_tool_dep_depends_on",
                                    ondelete="CASCADE"),
        )
        existing_indexes = _indexes(DEP_TABLE)
        for name, cols in DEP_INDEXES:
            if name not in existing_indexes:
                op.create_index(name, DEP_TABLE, cols, unique=False)


def downgrade() -> None:
    if _has_table(DEP_TABLE):
        existing_indexes = _indexes(DEP_TABLE)
        for name, _cols in reversed(DEP_INDEXES):
            if name in existing_indexes:
                op.drop_index(name, table_name=DEP_TABLE)
        op.drop_table(DEP_TABLE)
