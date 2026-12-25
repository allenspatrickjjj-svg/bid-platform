"""REPAIR-24A — 复盘 → 案例联动（source_retrospective_id + 归属列）

Revision ID: 144030
Revises: 144029
Create Date: 2026-12-05

为 bid_cases / failure_cases 增加复盘溯源列与归属列，使案例中心能回溯
原始复盘、招标与项目；唯一约束 (tenant_id, source_retrospective_id) 保证
同一复盘重复回流不产生重复案例。纯新增列，历史行保持 NULL。

REPAIR-47A-39（2026-12-13）
---------------------------
本 revision 的 ``downgrade()`` 改为按存在性删除：唯一约束、列均先探测再删，
重复执行不再抛 ``No such constraint: uq_*_source_retro``；约束已存在时校验其
列定义，列不一致则明确失败而不是盲目删除。``upgrade()`` 的唯一约束创建同样
先探测，已存在且定义一致则跳过。

幂等性
------
``upgrade()``：三列缺失则补齐；唯一约束缺失则创建；已存在且列为
``(tenant_id, source_retrospective_id)`` 则跳过，列不一致 → ``RuntimeError``。

downgrade 的数据风险
--------------------
``downgrade()`` 会删除 ``source_retrospective_id`` / ``biz_project_id`` /
``tender_id`` 三列与唯一约束，**列内数据（案例→复盘/项目/招标的溯源关系）
随之永久丢失**。这是原始定义，本次不改变语义、不扩大删除范围；部分完成
状态（约束在、列不在，或反之）按对象逐个处理，不会因此中断。
"""
from alembic import op
import sqlalchemy as sa

revision = "144030"
down_revision = "144029"
branch_labels = None
depends_on = None

TABLES = ("bid_cases", "failure_cases")
ADDED_COLUMNS = ("source_retrospective_id", "biz_project_id", "tender_id")
DROP_ORDER = ("tender_id", "biz_project_id", "source_retrospective_id")
UQ_COLUMNS = ("tenant_id", "source_retrospective_id")


def _uq_name(table: str) -> str:
    return "uq_%s_source_retro" % table


def _table_names(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def _cols(bind, table: str) -> set:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _constraint_columns(bind, table: str, name: str):
    """返回唯一约束（或同名的唯一索引）的列元组；不存在返回 None。"""
    insp = sa.inspect(bind)
    for uq in insp.get_unique_constraints(table):
        if uq.get("name") == name:
            return tuple(uq.get("column_names") or ())
    for ix in insp.get_indexes(table):
        if ix.get("name") == name and ix.get("unique"):
            return tuple(ix.get("column_names") or ())
    return None


def _assert_constraint_compatible(current, table: str, where: str) -> None:
    if tuple(current) != UQ_COLUMNS:
        raise RuntimeError(
            "144030 幂等校验失败（%s）：约束 %r 已存在但列不匹配——实际 %r，期望 %r。"
            "本迁移不会自动删除或重建该约束，请人工核对后重试。"
            % (where, _uq_name(table), list(current), list(UQ_COLUMNS)))


def upgrade() -> None:
    bind = op.get_bind()
    existing_tables = _table_names(bind)
    for table in TABLES:
        if table not in existing_tables:
            raise RuntimeError(
                "144030 升级失败：表 %r 不存在。本迁移假定 139005 已创建该表，"
                "请先修复迁移链或数据库状态后重试。" % table)

        existing = _cols(bind, table)
        with op.batch_alter_table(table) as batch:
            if "source_retrospective_id" not in existing:
                batch.add_column(sa.Column("source_retrospective_id", sa.Integer()))
            if "biz_project_id" not in existing:
                batch.add_column(sa.Column("biz_project_id", sa.Integer()))
            if "tender_id" not in existing:
                batch.add_column(sa.Column("tender_id", sa.Integer()))

        current = _constraint_columns(bind, table, _uq_name(table))
        if current is None:
            # batch 模式：SQLite 不支持 ALTER ADD CONSTRAINT，必须 copy-and-move
            with op.batch_alter_table(table) as batch:
                batch.create_unique_constraint(_uq_name(table), list(UQ_COLUMNS))
        else:
            _assert_constraint_compatible(current, table, "upgrade")


def downgrade() -> None:
    bind = op.get_bind()
    existing_tables = _table_names(bind)
    for table in TABLES:
        if table not in existing_tables:
            continue

        current = _constraint_columns(bind, table, _uq_name(table))
        if current is not None:
            _assert_constraint_compatible(current, table, "downgrade")
            with op.batch_alter_table(table) as batch:
                batch.drop_constraint(_uq_name(table), type_="unique")

        existing = _cols(bind, table)
        to_drop = [name for name in DROP_ORDER if name in existing]
        if to_drop:
            with op.batch_alter_table(table) as batch:
                for name in to_drop:
                    batch.drop_column(name)
