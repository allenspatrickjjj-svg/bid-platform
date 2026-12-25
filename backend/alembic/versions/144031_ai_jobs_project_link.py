"""REPAIR-28 — AI 任务项目归属（ai_jobs 增量列）

Revision ID: 144031
Revises: 144030
Create Date: 2026-12-05

REPAIR-47A-38（2026-12-13）：``upgrade()`` 的索引创建改为「先探测、后创建」。
索引已存在时**校验列与顺序及唯一性**，一致才跳过，不一致时明确失败，避免
重复执行抛 ``index ix_ai_jobs_project already exists``，也避免「名字对但结构
不对」被静默放过。

downgrade 同属 **REPAIR-47A-39**：先探测索引与列是否存在，再决定删除，
重复执行不再抛 ``no such index`` / 无列可删；仅删除本迁移负责的对象。

幂等性（REPAIR-47A-38 / 47A-39）
--------------------------------
``upgrade()`` 的三种情形：

1. 列与索引均缺失 → 新增四列并建索引（原始语义）；
2. 列已存在、索引缺失 → 只补建索引，不改列、不回填；
3. 索引已存在 → 校验 ``(tenant_id, biz_project_id)`` 且非唯一；一致则跳过，
   列不同 / 顺序不同 / 被建成唯一索引 → ``RuntimeError`` 明确失败。

数据回填语义保持不变：只填 ``tender_id IS NULL`` 的行（取 ``input_json`` 中
已存在的 ``tender_id``）、只填 ``biz_project_id IS NULL`` 的行（经
``tenders`` 的既有归属映射），**不按 id 相等猜归属，不覆盖已有合法来源**。

downgrade 的数据风险
--------------------
本迁移的 ``downgrade()`` 会删除 ``biz_project_id`` / ``tender_id`` /
``source`` / ``created_by`` 四列，**列内数据随之永久丢失**。这是原始定义，
本次不改变语义、不扩大删除范围，仅在对象缺失时跳过。
"""
from alembic import op
import sqlalchemy as sa

revision = "144031"
down_revision = "144030"
branch_labels = None
depends_on = None

TABLE = "ai_jobs"
IDX_NAME = "ix_ai_jobs_project"
IDX_COLUMNS = ("tenant_id", "biz_project_id")
# 新增顺序（upgrade）与删除顺序（downgrade，取逆序以还原原始列序）
ADDED_COLUMNS = ("biz_project_id", "tender_id", "source", "created_by")
DROP_ORDER = ("created_by", "source", "tender_id", "biz_project_id")


def _table_names(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def _cols(bind, table: str) -> set:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _index_definition(bind, table: str, name: str):
    """返回 (列元组, 是否唯一)；索引不存在返回 None。"""
    for ix in sa.inspect(bind).get_indexes(table):
        if ix.get("name") == name:
            return tuple(ix.get("column_names") or ()), bool(ix.get("unique"))
    return None


def _assert_index_compatible(current, where: str) -> None:
    columns, unique = current
    if columns != IDX_COLUMNS or unique:
        raise RuntimeError(
            "144031 幂等校验失败（%s）：索引 %r 已存在但定义不匹配——"
            "实际列 %r、unique=%r；期望列 %r、unique=False。"
            "本迁移不会自动重建或删除该索引（可能与手工 DDL 或其他会话冲突），"
            "请人工核对后重试。"
            % (where, IDX_NAME, list(columns), unique, list(IDX_COLUMNS)))


def _ensure_index(bind) -> None:
    current = _index_definition(bind, TABLE, IDX_NAME)
    if current is None:
        op.create_index(IDX_NAME, TABLE, list(IDX_COLUMNS))
        return
    _assert_index_compatible(current, "upgrade")


def upgrade() -> None:
    bind = op.get_bind()
    existing = _cols(bind, TABLE)
    with op.batch_alter_table(TABLE) as batch:
        if "biz_project_id" not in existing:
            batch.add_column(sa.Column("biz_project_id", sa.Integer()))
        if "tender_id" not in existing:
            batch.add_column(sa.Column("tender_id", sa.Integer()))
        if "source" not in existing:
            batch.add_column(sa.Column("source", sa.String()))
        if "created_by" not in existing:
            batch.add_column(sa.Column("created_by", sa.String()))
    _ensure_index(bind)

    # 回填：只取 input_json 中已存在的 tender_id，不做任何猜测。
    # SQLite 不支持 ->> 与 FROM 更新，测试库跳过（数据为空，无需回填）。
    if bind.dialect.name == "postgresql":
        op.execute("""
            UPDATE ai_jobs SET tender_id = NULLIF(input_json::json->>'tender_id','')::int
            WHERE tender_id IS NULL AND input_json IS NOT NULL
              AND input_json ~ '^\\s*\\{'
        """)
        op.execute("""
            UPDATE ai_jobs j SET biz_project_id = t.biz_project_id
            FROM tenders t WHERE j.tender_id = t.id AND j.biz_project_id IS NULL
        """)


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE not in _table_names(bind):
        return

    current = _index_definition(bind, TABLE, IDX_NAME)
    if current is not None:
        _assert_index_compatible(current, "downgrade")
        op.drop_index(IDX_NAME, table_name=TABLE)

    existing = _cols(bind, TABLE)
    to_drop = [name for name in DROP_ORDER if name in existing]
    if to_drop:
        with op.batch_alter_table(TABLE) as batch:
            for name in to_drop:
                batch.drop_column(name)
