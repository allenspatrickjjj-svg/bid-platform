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

孤儿行处理（2026-11-01 本地实跑 local-prod 暴露的真实盲点）：
两表是**派生/可再生的**缓存与 AI 上下文快照。在已存在历史数据的库（非全新库）
上，pre-D-15 写入的行其 project_id 指向 legacy ``projects`` 中、但 canonical
收敛后并不存在于 ``biz_projects`` 的孤儿 id。对这些**真正孤儿**行，重指 FK 前
先按 ``project_id NOT IN (SELECT id FROM biz_projects)`` 显式裁剪（透明计数并
打印），而非让整个应用启动期因 ForeignKeyViolation 失败。裁剪只移除指向缺失
父行的孤儿派生行；project_id 同时存在于 biz_projects 的行（新旧交集）完整保留。
全新库零行 → 零裁剪，行为不变。

幂等：upgrade 仅在 project_id 未指向 ``new_target`` 时执行（裁剪→如需则 drop
旧 FK→create 新 FK）；downgrade 反向（biz_projects → projects，同样裁剪孤儿）。
对“旧 FK 已 drop、新 FK 未建”的半执行态也安全：检测到旧 FK 不存在即跳过 drop，
直接 create 新 FK。

dialect 感知：PG 走直接 drop/create_constraint；SQLite 走 batch_alter_table。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect, text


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


def _prune_orphans(table: str, target: str) -> None:
    """删除 project_id 在新父表不存在的孤儿派生行（新 FK 建立前的前置清理）。

    两表为派生/可再生的缓存与 AI 上下文快照：project_id 指向缺失父行的行是
    真正孤儿，移除它们使 FK 重指可成功，且不影响 project_id 仍合法的行。
    """
    bind = op.get_bind()
    count = bind.execute(
        text(
            f"SELECT COUNT(*) FROM {table} "
            f"WHERE project_id IS NOT NULL "
            f"AND project_id NOT IN (SELECT id FROM {target})"
        )
    ).scalar()
    if count:
        bind.execute(
            text(
                f"DELETE FROM {table} "
                f"WHERE project_id IS NOT NULL "
                f"AND project_id NOT IN (SELECT id FROM {target})"
            )
        )
        print(
            f"[144005] pruned {count} orphaned derived row(s) from {table} "
            f"(project_id not present in {target})"
        )


def _ensure_fk_to(table: str, dialect: str, target: str) -> None:
    """确保 table.project_id 的 FK 指向 target；已指向则幂等返回。

    流程：裁剪孤儿 →（如需）drop 旧靶 FK → create 新靶 FK。
    """
    if _project_fks_to(table, target):
        return  # 已是目标靶（幂等）
    _prune_orphans(table, target)
    other = _OLD_TARGET if target == _NEW_TARGET else _NEW_TARGET
    old_fks = _project_fks_to(table, other)
    if dialect == "sqlite":
        with op.batch_alter_table(table) as batch:
            for fk in old_fks:
                if fk.get("name"):
                    batch.drop_constraint(fk["name"])
            batch.create_foreign_key(
                f"fk_{table}_project", target,
                ["project_id"], ["id"], ondelete="CASCADE",
            )
    else:
        for fk in old_fks:
            if fk.get("name"):
                op.drop_constraint(fk["name"], table, type_="foreignkey")
        op.create_foreign_key(
            f"fk_{table}_project", table, target,
            ["project_id"], ["id"], ondelete="CASCADE",
        )


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    _ensure_fk_to(_SNAPSHOT_TABLE, dialect, _NEW_TARGET)
    _ensure_fk_to(_CACHE_TABLE, dialect, _NEW_TARGET)


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    _ensure_fk_to(_SNAPSHOT_TABLE, dialect, _OLD_TARGET)
    _ensure_fk_to(_CACHE_TABLE, dialect, _OLD_TARGET)
