"""Phase C-5.6 — Context Intelligence 补完：context_cache 表 + snapshot 版本链列（D-14 裁决）。

Revision ID: 144003
Revises: 144002
Create Date: 2026-10-31

背景（docs/authorization-decisions-v1.2.md D-14 scope ②④）：
C5 计划 §3.4 Context Intelligence Enhancement 的 Cache 与 Versioning
两子能力落地（Ranking 暂缓——无客观信号源，D-14 scope ⑥）。

1. **新表 ``context_cache``**（D-14 scope ②）：
   ``(id, tenant_id FK→tenants.id, project_id FK→projects.id,
   context_hash String(40), cached_data JSON, created_at, expires_at)``
   + ``UNIQUE(tenant_id, project_id, context_hash)`` + 租户/项目/过期
   三索引。语义：同一租户同一项目同一 context_hash 的解析结果只存
   一份（upsert 键）；``expires_at`` 读时过滤（**不引入定时 purge**，
   D-14 scope ③）。**加表：业务表数 132 → 133**
   （test_alembic_migration.EXPECTED_HEAD_TABLES 同步 + 新增 144003
   对称回滚例）。幂等范式镜像 144001/900001（has_table 守卫）。

2. **``agent_context_snapshots`` 加列非加表**（D-14 scope ④）：
   ``version``（Integer nullable）+ ``previous_hash``（String(40)
   nullable）两列——Snapshot Versioning 的版本链坐标。**存量行 NULL**
   （向前兼容：无版本链的旧快照 version 缺省视为 1 的语义由服务层
   ``get_version_chain`` 处理，不在迁移层回填）；**不改存量
   create_snapshot 幂等拒绝语义**（版本化是新入口 create_versioned_snapshot）。

幂等：建表/加列前 inspect 守卫（重复执行零影响）。downgrade 对称：
drop_table + batch 模式删列（SQLite 安全）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = "144003"
down_revision: Union[str, None] = "144002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CACHE_TABLE = "context_cache"
SNAPSHOT_TABLE = "agent_context_snapshots"
NEW_COLUMNS = ("version", "previous_hash")


def _has_table(name: str) -> bool:
    return sa_inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set:
    if not _has_table(table):
        return set()
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # ---- context_cache：Context Intelligence 解析缓存（D-14 scope ②）----
    if not _has_table(CACHE_TABLE):
        op.create_table(
            CACHE_TABLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("tenant_id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("context_hash", sa.String(length=40), nullable=False),
            sa.Column("cached_data", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "project_id", "context_hash",
                                name="uq_context_cache_tenant_project_hash"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"],
                                    name="fk_context_cache_tenant", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"],
                                    name="fk_context_cache_project", ondelete="CASCADE"),
        )
        # 租户隔离查询 / 项目维度失效 / 过期过滤三索引
        op.create_index("ix_context_cache_tenant", CACHE_TABLE, ["tenant_id"], unique=False)
        op.create_index("ix_context_cache_project", CACHE_TABLE, ["project_id"], unique=False)
        op.create_index("ix_context_cache_expires", CACHE_TABLE, ["expires_at"], unique=False)

    # ---- agent_context_snapshots：版本链两列（D-14 scope ④，加列非加表）----
    if _has_table(SNAPSHOT_TABLE):
        cols = _columns(SNAPSHOT_TABLE)
        if "version" not in cols:
            op.add_column(SNAPSHOT_TABLE,
                          sa.Column("version", sa.Integer(), nullable=True))
        if "previous_hash" not in cols:
            op.add_column(SNAPSHOT_TABLE,
                          sa.Column("previous_hash", sa.String(length=40), nullable=True))
    # 无回填：存量行无版本链语义，天然 NULL（服务层按 version 缺省处理）


def downgrade() -> None:
    # ---- agent_context_snapshots：删版本链两列（batch 模式，SQLite 安全）----
    if _has_table(SNAPSHOT_TABLE):
        cols = _columns(SNAPSHOT_TABLE)
        drop = [c for c in NEW_COLUMNS if c in cols]
        if drop:
            with op.batch_alter_table(SNAPSHOT_TABLE) as batch:
                for col in drop:
                    batch.drop_column(col)

    # ---- context_cache：删表（先索引后表，镜像 900001 downgrade）----
    if _has_table(CACHE_TABLE):
        op.drop_index("ix_context_cache_expires", table_name=CACHE_TABLE)
        op.drop_index("ix_context_cache_project", table_name=CACHE_TABLE)
        op.drop_index("ix_context_cache_tenant", table_name=CACHE_TABLE)
        op.drop_table(CACHE_TABLE)
