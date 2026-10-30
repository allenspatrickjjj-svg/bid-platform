"""Phase C-5.1 — MCP Tool 版本化 + execution 审计加列（D-09 裁决）。

Revision ID: 143001
Revises: 142001
Create Date: 2026-10-30

背景（docs/authorization-decisions-v1.2.md D-09）：
- 新建 ``mcp_tool_versions``：工具语义版本史（一个工具多条不可变版本行，
  ``deprecated`` 标记弃用版本）；
- ``mcp_executions`` 加三列（``tool_version`` / ``token_count`` /
  ``success``，nullable additive）——取代 C5 计划 §10 自相矛盾的并行
  ``mcp_execution_audit`` 表（计划 L90-91/L339 为加列口径，L200 表格行
  的 "Add new table" 表述按 D-09 裁决修正为加列）；
- 存量 ``mcp_tools`` 行回填 ``1.0.0`` 基线版本（``NOT EXISTS`` 守卫保证
  重复执行不产生重复行；``deprecated`` 走 server_default，避免跨库布尔字面量
  差异）。

向后兼容：新列全部可空，既有行与既有代码路径不受影响。表数：业务表
129 → 130（test_alembic_migration.EXPECTED_HEAD_TABLES 已同步）。

幂等：create_table 前 has_table 守卫；加列前逐列 inspect；回填 NOT EXISTS。
downgrade 对称：先删 mcp_executions 三列，再 drop mcp_tool_versions。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = "143001"
down_revision: Union[str, None] = "142001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

VERSIONS_TABLE = "mcp_tool_versions"
EXECUTIONS_TABLE = "mcp_executions"
TOOLS_TABLE = "mcp_tools"
NEW_EXEC_COLUMNS = ("tool_version", "token_count", "success")
BASELINE_VERSION = "1.0.0"


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set:
    if not _has_table(table):
        return set()
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_table(VERSIONS_TABLE):
        op.create_table(
            VERSIONS_TABLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("mcp_tool_id", sa.Integer(), nullable=False),
            sa.Column("version", sa.String(length=50), nullable=False),
            sa.Column("changelog", sa.Text(), nullable=True),
            sa.Column("deprecated", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "mcp_tool_id", "version",
                                name="uq_mcp_tool_version_tenant_tool_version"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"],
                                    name="fk_mcp_tool_versions_tenant",
                                    ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["mcp_tool_id"], ["mcp_tools.id"],
                                    name="fk_mcp_tool_versions_tool",
                                    ondelete="CASCADE"),
        )
        op.create_index("ix_mcp_tool_version_tenant", VERSIONS_TABLE,
                        ["tenant_id"], unique=False)
        op.create_index("ix_mcp_tool_version_tool", VERSIONS_TABLE,
                        ["mcp_tool_id"], unique=False)

    existing_exec = _columns(EXECUTIONS_TABLE)
    if existing_exec:
        with op.batch_alter_table(EXECUTIONS_TABLE) as batch:
            if "tool_version" not in existing_exec:
                batch.add_column(sa.Column("tool_version", sa.String(length=50),
                                           nullable=True))
            if "token_count" not in existing_exec:
                batch.add_column(sa.Column("token_count", sa.Integer(),
                                           nullable=True))
            if "success" not in existing_exec:
                batch.add_column(sa.Column("success", sa.Boolean(),
                                           nullable=True))

    # 回填基线版本（幂等：NOT EXISTS 守卫；deprecated 走 server_default）
    if _has_table(TOOLS_TABLE):
        op.execute(sa.text(
            "INSERT INTO mcp_tool_versions "
            "(tenant_id, mcp_tool_id, version, changelog, created_at) "
            "SELECT t.tenant_id, t.id, :ver, :log, CURRENT_TIMESTAMP "
            "FROM mcp_tools t "
            "WHERE NOT EXISTS ("
            "  SELECT 1 FROM mcp_tool_versions v "
            "  WHERE v.mcp_tool_id = t.id AND v.tenant_id = t.tenant_id"
            ")"
        ).bindparams(ver=BASELINE_VERSION,
                     log="baseline version backfill (migration 143001)"))


def downgrade() -> None:
    existing_exec = _columns(EXECUTIONS_TABLE)
    if existing_exec:
        with op.batch_alter_table(EXECUTIONS_TABLE) as batch:
            for col in NEW_EXEC_COLUMNS:
                if col in existing_exec:
                    batch.drop_column(col)
    if _has_table(VERSIONS_TABLE):
        op.drop_index("ix_mcp_tool_version_tool", table_name=VERSIONS_TABLE)
        op.drop_index("ix_mcp_tool_version_tenant", table_name=VERSIONS_TABLE)
        op.drop_table(VERSIONS_TABLE)
