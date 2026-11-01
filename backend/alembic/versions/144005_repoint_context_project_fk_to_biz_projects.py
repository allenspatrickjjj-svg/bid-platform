"""D-15 — repoint context_cache / agent_context_snapshots project_id FK to canonical biz_projects.

Revision ID: 144005
Revises: 144004
Create Date: 2026-11-01

背景（docs/authorization-decisions-v1.2.md D-15 裁决）：

context_cache / agent_context_snapshots 的 project_id 原 FK 指向 legacy
``projects.id``。canonical 租户（生产默认 tenant 3）只存在 ``biz_projects``
行、legacy ``projects`` 无行 → 写路径在生产因 FK 不可达而恒失败，C-5.6
Context Intelligence 子系统在生产不可用（resolver 亦只读 legacy Project，
canonical 租户查不到）。

裁决：project_id FK 靶改指 canonical ``biz_projects.id``，与平台 canonical
收敛范式（ProjectMember / Tender 等已用 biz_projects.id）一致；resolver /
permission / API 同步对齐 canonical 项目权威（见 context_intelligence 包）。

幂等：upgrade 仅当 project_id 仍指向 ``projects`` 时执行 drop+recreate；
downgrade 反向（biz_projects → projects）。两表在生产均空（子系统此前不可达），
无孤儿行；若环境存在指向缺失父行的孤儿行，迁移会如实失败（fail loud，不静默掩盖）。
dialect 感知：PG 走直接 drop/create_constraint；SQLite 走 batch_alter_table。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect


# revision identifiers, used by Alembic.
revision: str = "144005"
down_revision: Union[str, None] = "144004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SNAPSHOT_TABLE = "agent_context_snapshots"
_CACHE_TABLE = "context_cache"
_OLD_TARGET = "projects"
_NEW_TARGET = "biz_projects"


def _project_fks_to(table: str, target_table: str):
    insp = sa_inspect(op.get_bind())
    return [
        fk for fk in insp.get_foreign_keys(table)
        if fk.get("constrained_columns") == ["project_id"]
        and fk.get("referred_table") == target_table
    ]


def _repoint(table: str, dialect: str, old_target: str, new_target: str) -> None:
    fks = _project_fks_to(table, old_target)
    if not fks:
        return  # 已是新靶或无需改动（幂等）
    if dialect == "sqlite":
        with op.batch_alter_table(table) as batch:
            for fk in fks:
                if fk.get("name"):
                    batch.drop_constraint(fk["name"])
            batch.create_foreign_key(
                f"fk_{table}_project", new_target,
                ["project_id"], ["id"], ondelete="CASCADE",
            )
    else:
        for fk in fks:
            if fk.get("name"):
                op.drop_constraint(fk["name"], table, type_="foreignkey")
        op.create_foreign_key(
            f"fk_{table}_project", table, new_target,
            ["project_id"], ["id"], ondelete="CASCADE",
        )


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    _repoint(_SNAPSHOT_TABLE, dialect, _OLD_TARGET, _NEW_TARGET)
    _repoint(_CACHE_TABLE, dialect, _OLD_TARGET, _NEW_TARGET)


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    _repoint(_SNAPSHOT_TABLE, dialect, _NEW_TARGET, _OLD_TARGET)
    _repoint(_CACHE_TABLE, dialect, _NEW_TARGET, _OLD_TARGET)
