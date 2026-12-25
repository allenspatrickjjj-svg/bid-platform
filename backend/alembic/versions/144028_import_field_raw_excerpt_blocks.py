"""MODULE_01C — 导入字段原始文本 + 结构化块（字段级追溯）

Revision ID: 144028
Revises: 144027
Create Date: 2026-12-03

背景
----
144027 已给出 ``import_fields`` 的位置列（page_no/section_title/table_index/
row_index/col_index/sheet_name/cell_range），但当时的解析器只有扁平文本，
这些列**从未被写入**。M1C 的核验界面要能「查看原文出处」，因此需要：

1. ``import_fields.raw_excerpt``：该字段命中的**原始文本片段**。
   存原文而不是模型总结，避免核验时只看得到"结论"。
2. ``import_sources.blocks_json``：按文件类型结构化后的块序列
   （段落/表格单元格/PDF 行/Excel 行），块内自带真实位置。
   解析不到位置的块一律为 null，不伪造页码或坐标。

兼容性
------
- 两列均 nullable：历史记录为 NULL 表示"未记录"，读取侧须回退到 raw_text；
- 不改既有列、不迁移数据、不影响 ``commit_session()`` 幂等性。

Downgrade
---------
删除两列，回到 144027 的 schema。
"""
from alembic import op
import sqlalchemy as sa

revision = "144028"
down_revision = "144027"
branch_labels = None
depends_on = None


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "raw_excerpt" not in _columns("import_fields"):
        op.add_column("import_fields", sa.Column("raw_excerpt", sa.Text(), nullable=True))
    if "blocks_json" not in _columns("import_sources"):
        op.add_column("import_sources", sa.Column("blocks_json", sa.Text(), nullable=True))


def downgrade() -> None:
    if "raw_excerpt" in _columns("import_fields"):
        op.drop_column("import_fields", "raw_excerpt")
    if "blocks_json" in _columns("import_sources"):
        op.drop_column("import_sources", "blocks_json")
