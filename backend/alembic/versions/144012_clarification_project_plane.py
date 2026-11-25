"""clarification_letters.project_id：解除对 legacy projects 的 FK

业务页面的项目 id 来自 canonical ``biz_projects``；FK 指向 legacy ``projects``
会导致真实业务项目创建澄清函时外键失败（500）。

改为应用层双平面校验；列保留，仅去约束。
"""
from alembic import op
import sqlalchemy as sa

revision = "144012"
down_revision = "144011"
branch_labels = None
depends_on = None

TABLE = "clarification_letters"
COL = "project_id"


def _fks() -> list:
    insp = sa.inspect(op.get_bind())
    return [fk for fk in insp.get_foreign_keys(TABLE)
            if COL in (fk.get("constrained_columns") or [])]


def _table_without_fk() -> sa.Table:
    """显式定义（不反射）：SQLite 下靠 copy_from 重建，PG 下仅用于对比。"""
    m = sa.MetaData()
    return sa.Table(
        TABLE, m,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("reference_no", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="DRAFT"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("confirmed_by", sa.String(), nullable=True),
        sa.Column("confirmed_at", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
        sa.Column("updated_at", sa.String(), nullable=True),
        # batch 重建按本定义还原索引，漏了会丢 ix_clarification_letter_tenant
        sa.Index("ix_clarification_letter_tenant", "tenant_id", "project_id"),
    )


def upgrade() -> None:
    """去掉 project_id 的 FK。

    SQLite 的 FK 是匿名的（名字为 None），按名 drop 无效；且外键在运行时被
    PRAGMA foreign_keys=ON 强制执行 → 必须重建表（copy_from，不反射）。
    PG 则按实际约束名直接 drop。
    """
    dialect = op.get_bind().dialect.name
    fks = _fks()
    if not fks:
        return
    if dialect == "sqlite":
        with op.batch_alter_table(TABLE, recreate="always",
                                  copy_from=_table_without_fk()):
            pass
        return
    for fk in fks:
        name = fk.get("name")
        if name:
            op.drop_constraint(name, TABLE, type_="foreignkey")


def downgrade() -> None:
    """恢复 FK 前要求所有 project_id 都能在 legacy projects 中找到。"""
    bind = op.get_bind()
    missing = bind.execute(sa.text(
        f"SELECT COUNT(*) FROM {TABLE} c LEFT JOIN projects p ON p.id = c.{COL} "
        f"WHERE c.{COL} IS NOT NULL AND p.id IS NULL")).scalar()
    if missing:
        raise RuntimeError(
            f"拒绝降级：{missing} 条澄清函的 project_id 不在 legacy projects 中")
    if _fks():
        return
    if op.get_bind().dialect.name == "sqlite":
        m = sa.MetaData()
        t = _table_without_fk()
        t.append_constraint(sa.ForeignKeyConstraint([COL], ["projects.id"]))
        with op.batch_alter_table(TABLE, recreate="always", copy_from=t):
            pass
        return
    op.create_foreign_key("clarification_letters_project_id_fkey",
                          TABLE, "projects", [COL], ["id"])
