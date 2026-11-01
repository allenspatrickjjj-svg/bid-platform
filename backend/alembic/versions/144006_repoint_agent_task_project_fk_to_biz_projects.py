"""agent-execution canonicalization — repoint agent_tasks.project_id FK to canonical biz_projects.

Revision ID: 144006
Revises: 144005
Create Date: 2026-11-01

背景（agent-execution canonicalization 裁决）：

``agent_tasks.project_id`` 的 ORM 声明原指向 legacy ``projects.id``（不诚实 FK——
与 D-15 修复前的 context 两表同病灶），但**实际存储值**为 canonical ``biz_projects.id``
（canonical 租户只存在 biz_projects 行）。生产默认租户（tenant 3）经此路径执行 Agent
任务时，``AgentTask.project_id`` 既无法对齐 legacy 靶、又无 legacy 行 → 写路径恒失败 /
读路径（ContextBuilder 查 legacy Project）PermissionError。

裁决：FK 靶改指 canonical ``biz_projects.id``，与平台 canonical 收敛范式一致。

孤儿行处理（区别于 D-15 派生表裁剪）：

``agent_tasks`` 是**核心审计记录**（不可删除）。在已存在历史数据的库上，pre-本迁移写入
的行其 project_id 可能指向 legacy ``projects`` 中、但 canonical 收敛后并不存在于
``biz_projects`` 的孤儿 id。对这些**真正孤儿**行，重指 FK 前把 ``project_id`` 置 NULL
（保留审计记录本身、仅解除失效父引用），而非删除或让启动期 ForeignKeyViolation 失败。
project_id 同时存在于 biz_projects 的行（新旧交集）完整保留。全新库零行 → 零改动。

幂等：upgrade 仅在 project_id 未指向 ``new_target`` 时执行（孤儿置 NULL → repoint）；
downgrade 反向（biz_projects → projects，同样置 NULL）。

dialect 感知：PG 走直接 drop/create_constraint（可靠）；SQLite 不支持 ALTER 原地 DROP FK，
且 batch_alter_table 在「仅改动约束」时可能静默失效，故走**确定性的手建表重建**
（保留全部列 / 索引 / 唯一约束 / 非 project_id FK，仅 repoint project_id 的 FK）。
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect, text


# revision identifiers, used by Alembic.
revision: str = "144006"
down_revision: Union[str, None] = "144005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "agent_tasks"
_OLD_TARGET = "projects"
_NEW_TARGET = "biz_projects"


def _project_fks_to(table: str, target_table: str):
    insp = sa_inspect(op.get_bind())
    return [
        fk for fk in insp.get_foreign_keys(table)
        if fk.get("constrained_columns") == ["project_id"]
        and fk.get("referred_table") == target_table
    ]


def _nullify_orphans(table: str, target: str) -> None:
    """把 project_id 在新父表不存在的孤儿行置 NULL（保留审计记录，不删除）。

    与 D-15 派生表的「裁剪（DELETE）」不同：agent_tasks 是核心审计表，孤儿行
    只解除失效父引用（project_id = NULL），记录本身保留供审计追溯。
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
                f"UPDATE {table} SET project_id = NULL "
                f"WHERE project_id IS NOT NULL "
                f"AND project_id NOT IN (SELECT id FROM {target})"
            )
        )
        print(
            f"[144006] nullified {count} orphaned agent_task row(s) in {table} "
            f"(project_id not present in {target}; record preserved, FK released)"
        )


def _repoint_sqlite_table(bind, table: str, target: str) -> None:
    """SQLite 确定性手建表重建：保留全部列 / 非 project_id FK / 唯一约束 / 索引，
    仅 repoint project_id 的 FK 到 target；其余约束零丢失。

    关键：所有原始 schema 元数据（列 / FK / 唯一约束 / 索引）**必须在 DROP 原表之前**
    一次性反射捕获——DROP 后原表已不存在，再读 ``agent_tasks`` 会反射到新建的、
    无约束的表（导致唯一约束 / 索引全丢失）。唯一约束**不能**用 inline
    ``UNIQUE(...)`` 表级子句重建（SQLite 会实现成匿名 auto-index，反射时 name=None），
    故建表只放列与 FK，建完后再用捕获的**命名** ``CREATE UNIQUE INDEX`` 重建。
    """
    insp = sa_inspect(bind)
    # —— 1) 捕获原表全部元数据（DROP 之前！）——
    cols = insp.get_columns(table)
    old_fks = insp.get_foreign_keys(table)
    old_unique = insp.get_unique_constraints(table)
    old_indexes = insp.get_indexes(table)

    col_defs = []
    for c in cols:
        parts = [f'"{c["name"]}"', str(c["type"])]
        if c.get("primary_key"):
            parts.append("PRIMARY KEY")
        if not c["nullable"]:
            parts.append("NOT NULL")
        col_defs.append(" ".join(parts))

    fk_clauses = [
        f'FOREIGN KEY("project_id") REFERENCES "{target}"("id") ON DELETE SET NULL',
    ]
    # 保留非 project_id 的其余 FK
    for fk in old_fks:
        if fk.get("constrained_columns") == ["project_id"]:
            continue
        constr = ", ".join(f'"{x}"' for x in fk["constrained_columns"])
        refcols = ", ".join(f'"{x}"' for x in fk["referred_columns"])
        fk_clauses.append(
            f'FOREIGN KEY({constr}) REFERENCES "{fk["referred_table"]}"({refcols})')

    # 命名唯一约束重建为「命名表级约束」CONSTRAINT name UNIQUE (cols)——
    # 必须与原始建表形态一致：原始用 sa.UniqueConstraint(name=...) 生成的正是
    # 命名表约束，SQLAlchemy SQLite 反射会把它列入 get_unique_constraints
    # （带 name）；若改成独立 CREATE UNIQUE INDEX，则只会进 get_indexes
    # （unique=True）、不进 get_unique_constraints，破坏约束名可见性。
    # 独立「命名唯一索引」（old_indexes 中 unique=True 且不在表约束里的）单独建。
    table_unique_names: set[str] = set()
    for u in old_unique:
        name = u.get("name")
        if not name:
            # 匿名表约束：用 UNIQUE(cols) 重建（无命名需求）
            ucols = ", ".join(f'"{x}"' for x in u["column_names"])
            fk_clauses.append(f"UNIQUE({ucols})")
            continue
        table_unique_names.add(name)
        ucols = ", ".join(f'"{x}"' for x in u["column_names"])
        fk_clauses.append(f'CONSTRAINT "{name}" UNIQUE ({ucols})')

    # 建表：列 + FK + 命名唯一表约束
    ddl = f'CREATE TABLE "_{table}_new" ({", ".join(col_defs + fk_clauses)})'
    bind.execute(text(ddl))
    bind.execute(text(f'INSERT INTO "_{table}_new" SELECT * FROM "{table}"'))
    bind.execute(text(f'DROP TABLE "{table}"'))
    bind.execute(text(f'ALTER TABLE "_{table}_new" RENAME TO "{table}"'))

    # 独立命名唯一索引（非表约束形态）：用 CREATE UNIQUE INDEX 重建
    for ix in old_indexes:
        if not (ix.get("unique") and ix.get("name")
                and ix["name"] not in table_unique_names):
            continue
        ucols = ", ".join(f'"{x}"' for x in ix["column_names"])
        bind.execute(text(
            f'CREATE UNIQUE INDEX "{ix["name"]}" ON "{table}" ({ucols})'))

    # 重建非唯一索引（唯一索引已由上方覆盖，跳过以免重复建索引）
    for ix in old_indexes:
        if ix.get("unique") or not ix.get("name"):
            continue
        ixcols = ", ".join(f'"{x}"' for x in ix["column_names"])
        bind.execute(text(f'CREATE INDEX "{ix["name"]}" ON "{table}" ({ixcols})'))


def _ensure_fk_to(table: str, dialect: str, target: str) -> None:
    """确保 table.project_id 的 FK 指向 target；已指向则幂等返回。

    流程：孤儿置 NULL → repoint。
    """
    if _project_fks_to(table, target):
        return  # 已是目标靶（幂等）
    _nullify_orphans(table, target)
    if dialect == "sqlite":
        _repoint_sqlite_table(op.get_bind(), table, target)
    else:
        other = _OLD_TARGET if target == _NEW_TARGET else _NEW_TARGET
        old_fks = _project_fks_to(table, other)
        for fk in old_fks:
            if fk.get("name"):
                op.drop_constraint(fk["name"], table, type_="foreignkey")
        op.create_foreign_key(
            f"fk_{table}_project_to_{target}", table, target,
            ["project_id"], ["id"], ondelete="SET NULL",
        )


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    _ensure_fk_to(_TABLE, dialect, _NEW_TARGET)


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    _ensure_fk_to(_TABLE, dialect, _OLD_TARGET)
