"""MODULE_01A — 项目编号唯一性 + 导入字段来源追溯

Revision ID: 144027
Revises: 144026
Create Date: 2026-12-03

发布约束（重要）
----------------
本迁移的 DDL 本身只依赖 144025 的 schema（唯一索引 + 7 个可空列），
但线性迁移链把它挂在 144026（质量整改 dada661）之后：
**在不引入 144026 的前提下无法单独 upgrade 到 144027**。
把 M1C 发布到生产前必须先做发布架构决策（随 144026 一起发 / 另建分支线），
不得在本轮擅自把 144026 带入生产。

背景
----
智能立项需要两件基础能力：
1. 同租户项目编号唯一（避免静默建出重复项目）；
2. 导入字段可追溯到原始文件的页码/章节/表格坐标（否则"查看原文位置"做不到）。

变更内容
--------
A. ``biz_projects`` 增加 ``UNIQUE (tenant_id, code)`` 索引 ``uq_biz_projects_tenant_code``。
   - 跨租户相同编号仍然合法（索引含 tenant_id）。
   - ``code IS NULL`` 视为"未编号"，多个未编号项目并存（PG/SQLite 的唯一索引均把 NULL 视为互不相等）。
   - **空字符串/纯空白不属于 NULL**，会互相冲突。写入方必须把空白编号规范化为 NULL
     （由 M1B 的建项查重逻辑保证），本迁移不代改历史数据。

B. ``import_fields`` 增加来源追溯列：
   ``page_no`` / ``section_title`` / ``table_index`` / ``row_index`` / ``col_index``
   ``sheet_name`` / ``cell_range``（Excel 用）。
   全部 nullable —— 历史记录为 NULL 表示"该字段来源未记录"，不伪造位置。

兼容性
------
- 不修改任何既有列、不迁移数据、不改变评分抽取结果；
- 与 ``ImportSource`` 的关联（``source_id``）保持不变；
- ``commit_session()`` 逻辑不触碰，幂等性不受影响。

Downgrade
---------
删除索引与新增列，回到 144025 的 schema。数据不受影响（新增列本就为 NULL）。
"""
from alembic import op
import sqlalchemy as sa

revision = "144027"
down_revision = "144026"
branch_labels = None
depends_on = None

_INDEX = "uq_biz_projects_tenant_code"
_TRACE_COLUMNS = (
    ("page_no", sa.Integer()),
    ("section_title", sa.String()),
    ("table_index", sa.Integer()),
    ("row_index", sa.Integer()),
    ("col_index", sa.Integer()),
    ("sheet_name", sa.String()),
    ("cell_range", sa.String()),
)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    # A. 项目编号唯一
    if _INDEX not in _indexes("biz_projects"):
        op.create_index(_INDEX, "biz_projects", ["tenant_id", "code"], unique=True)

    # B. 来源追溯列（幂等：已存在则跳过）
    existing = _columns("import_fields")
    for name, coltype in _TRACE_COLUMNS:
        if name not in existing:
            op.add_column("import_fields", sa.Column(name, coltype, nullable=True))


def downgrade() -> None:
    existing = _columns("import_fields")
    for name, _ in reversed(_TRACE_COLUMNS):
        if name in existing:
            op.drop_column("import_fields", name)

    if _INDEX in _indexes("biz_projects"):
        op.drop_index(_INDEX, table_name="biz_projects")
