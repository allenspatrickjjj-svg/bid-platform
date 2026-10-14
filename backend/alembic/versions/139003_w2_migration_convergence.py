"""W2 — 迁移收敛合并点（消除多 head，使 alembic upgrade head 可运行）。

Revision ID: 139003
Revises: 139002, 900001
Create Date: 2026-10-14

背景：
- W2 多任务并行开发在本地工作树遗留了多个未提交迁移分支，于 139001 处分叉为：
  * 139002（C01 Knowledge Traceability）
  * 66d9b17d21e4 → 700001 → 800001 → 900001（其他 W2 运行时/上下文智能分支）
- 这导致 alembic 出现两个 head，``alembic upgrade head`` 报错，进而使
  conftest 会话级 ``database.init_db()`` 在全新测试库上崩溃，整个后端测试套件
  无法初始化。

本迁移为【纯收敛点】：不产生任何新表/列，仅将两支合并为单一 head，使
``upgrade head`` 与下游零漂移测试可运行。各分支自身的 upgrade/downgrade 逻辑
完全保留，不改动任何任务运行时或 WAVE1 封版代码；后续任一分支继续延伸（如
新增 900002）均作为 DAG 子节点，不受影响。

可逆：downgrade 仅移除本合并节点，回到两分支各自 head。
"""
from alembic import op


revision = "139003"
down_revision = ("139002", "900001")
branch_labels = depends_on = None


def upgrade():
    # 纯收敛：不创建任何对象，仅作为两支的统一后继 head。
    pass


def downgrade():
    # 回到分叉前状态（两支各自成为 head）。
    pass
