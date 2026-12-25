"""REPAIR-47A-11 — 分析版本状态 CHECK 补入 REJECTED

Revision ID: 144033
Revises: 144032
Create Date: 2026-12-06

背景
    ``analysis_service.reject_version()``（``POST /api/analysis-versions/{id}/reject``）
    把版本状态写成 ``REJECTED``，``confirm_version()`` 也专门为
    ``status == "REJECTED"`` 写了「永不作为权威版本」的拒绝分支，但

    * ``models.ANALYSIS_VERSION_STATUSES`` 只有四态（无 REJECTED）；
    * ``ck_analysis_version_status`` 的 CHECK 也只有四态；
    * ``134001`` 之后的迁移从未放宽该约束。

    结果是该端点**任何一次调用都必然失败**：服务层赋值 ``REJECTED`` →
    ``UPDATE tender_analysis_versions`` → ``IntegrityError`` →
    HTTP 500「服务暂时不可用」。dev PG 实测约束定义确认为四态，
    库内 ``REJECTED`` 行数为 0（写不进去，不是没人用）。

    之所以长期没被发现：全部测试源码对 ``/reject`` **零命中**
    （本轮新增的 ``test_repair47a11_state_machine_negative.py`` 首次锁死）。

    注意 ``analysis_items.status`` 的 CHECK 一直是三态（含 REJECTED），
    条目级拒绝一直可用 —— 缺的只是版本级那一处，属于同一枚举漏配，
    不是设计上禁止版本级拒绝。

变更
    ``ck_analysis_version_status`` 由四态放宽为五态：

        DRAFT / PENDING_REVIEW / CONFIRMED / SUPERSEDED / REJECTED

兼容
    * 纯放宽（superset），不改变任何既有合法值的语义，不动数据；
    * 已含 REJECTED（由新 ``models`` 直接 ``create_all`` 建出的库）则跳过；
    * SQLite 走 batch 重建表，PostgreSQL 直接 DROP/ADD CONSTRAINT。
"""
from alembic import op
import sqlalchemy as sa

revision = "144033"
down_revision = "144032"
branch_labels = None
depends_on = None

TABLE = "tender_analysis_versions"
NAME = "ck_analysis_version_status"
_NEW = ("status IN ('DRAFT', 'PENDING_REVIEW', 'CONFIRMED', "
        "'SUPERSEDED', 'REJECTED')")


def _current_check(bind) -> str | None:
    """返回该 CHECK 的现有表达式；不存在则 None。"""
    try:
        rows = sa.inspect(bind).get_check_constraints(TABLE)
    except Exception:                     # noqa: BLE001 — 方言不支持反射
        return None
    for row in rows:
        if (row.get("name") or "") == NAME:
            return row.get("sqltext") or row.get("sql") or ""
    return None


def upgrade() -> None:
    bind = op.get_bind()
    current = _current_check(bind)
    if current is not None and "REJECTED" in current.upper():
        return                            # 已经是五态，幂等跳过

    if bind.dialect.name == "sqlite":
        # SQLite 不支持 ALTER ... DROP CONSTRAINT，必须整表重建。
        with op.batch_alter_table(TABLE, recreate="always") as batch:
            batch.drop_constraint(NAME, type_="check")
            batch.create_check_constraint(NAME, _NEW)
        return

    op.drop_constraint(NAME, TABLE, type_="check")
    op.create_check_constraint(NAME, TABLE, _NEW)


def downgrade() -> None:
    bind = op.get_bind()
    current = _current_check(bind)
    if current is not None and "REJECTED" not in current.upper():
        return

    # 回滚前必须先把 REJECTED 版本落回一个四态内的合法值，否则重建
    # 收紧约束时既有行会违反 CHECK。语义上"被拒绝"回退为"草稿"
    # （可重新编辑再走评审），不丢内容。
    bind.execute(sa.text(
        f"UPDATE {TABLE} SET status = 'DRAFT' WHERE status = 'REJECTED'"))

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(TABLE, recreate="always") as batch:
            batch.drop_constraint(NAME, type_="check")
            batch.create_check_constraint(
                NAME,
                "status IN ('DRAFT', 'PENDING_REVIEW', 'CONFIRMED', 'SUPERSEDED')")
        return

    op.drop_constraint(NAME, TABLE, type_="check")
    op.create_check_constraint(
        NAME, TABLE,
        "status IN ('DRAFT', 'PENDING_REVIEW', 'CONFIRMED', 'SUPERSEDED')")
