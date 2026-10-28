"""Phase 59 — 废标自查项人工核对状态列。

Revision ID: 142001
Revises: 141001
Create Date: 2026-10-28

背景：Phase 56 把废标/否决条款落为 ``requirements`` 表中 category=disqualification
的投标自查清单（只读展示）；Phase 58 在招标作战中心将其独立成红色自查区块。
本期让该清单真正可用于投标前逐条人工核对：

- ``check_status``：unchecked（未核，默认，兼容既有行）/ satisfied（满足）/
  unsatisfied（不满足）。
- ``checked_by``：核对人（服务端由身份主体派生，不接受客户端传入）。
- ``checked_at``：最近一次人工核对时间（服务端生成）。

治理红线：这三列只能由人工经 PATCH 端点写入；解析/simulated/doc_autofill
落库路径一律不写（新增列对既有行与新解析行均取默认 unchecked）。本迁移只加列、
不回填、不改变任何废标/否决判定语义。

幂等：先 inspect 列集合，逐列已存在则跳过；downgrade 对称删列（SQLite 用 batch 模式）。
"""
from alembic import op
import sqlalchemy as sa


revision = "142001"
down_revision = "141001"
branch_labels = depends_on = None

TABLE = "requirements"
COLUMNS = ("check_status", "checked_by", "checked_at")


def _columns(bind) -> set:
    insp = sa.inspect(bind)
    if TABLE not in set(insp.get_table_names()):
        return set()
    return {c["name"] for c in insp.get_columns(TABLE)}


def upgrade():
    bind = op.get_bind()
    existing = _columns(bind)
    if not existing:
        return
    with op.batch_alter_table(TABLE) as batch:
        if "check_status" not in existing:
            batch.add_column(sa.Column("check_status", sa.String(), nullable=False,
                                       server_default="unchecked"))
        if "checked_by" not in existing:
            batch.add_column(sa.Column("checked_by", sa.String(), nullable=True))
        if "checked_at" not in existing:
            batch.add_column(sa.Column("checked_at", sa.String(), nullable=True))


def downgrade():
    bind = op.get_bind()
    existing = _columns(bind)
    with op.batch_alter_table(TABLE) as batch:
        for col in COLUMNS:
            if col in existing:
                batch.drop_column(col)
