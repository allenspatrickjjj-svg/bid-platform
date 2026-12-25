"""REPAIR-24 — 飞轮复盘持久化（retrospectives / retrospective_findings）

Revision ID: 144029
Revises: 144028
Create Date: 2026-12-05

背景
----
REPAIR-21 的飞轮只能把「招标标题 + 评审/模拟摘要」拼成一段文本写进知识库，
**没有任何表能承载**成功经验 / 失败原因 / 问题风险 / 改进措施，
也无法表达「草稿 → 待审 → 人工确认 → 已沉淀」的状态机。

本次新增两张表：

1. ``retrospectives``
   - 唯一键 ``(tenant_id, tender_id)``：同一招标只允许一份复盘，防重复回流；
   - ``status`` 状态机 DRAFT/PENDING_REVIEW/CONFIRMED/REJECTED（CHECK 约束）；
   - ``outcome`` 仅接受 won/lost/invalid/abandoned/unknown；
   - ``knowledge_status`` + ``knowledge_document_id`` 记录回流结果（不新建知识文档表）。

2. ``retrospective_findings``
   - kind ∈ success/failure/risk/improvement（CHECK 约束）；
   - 证据通过 ``evidence_kind`` + ``evidence_id`` 指向真实对象，禁止自由文本伪造来源。

兼容性
------
- 纯新增表，不改任何既有表列；
- 知识沉淀仍复用 ``knowledge_documents``（``source_type='retrospective'``），
  按既有唯一约束 ``(tenant_id, source_type, source_id)`` 幂等；
- 历史飞轮文档 ``source_type IS NULL``，不受影响。

幂等性（REPAIR-47A-37）
-----------------------
旧库（无 ``alembic_version`` 但有业务表）走 ``init_db`` 的 legacy 分支：
先 ``ensure_columns`` 补列，再 ``command.stamp(cfg, "3f1c0b7a9d24")``，然后增量
``upgrade head``。此时 ``Base.metadata.create_all`` 可能已经预建了本迁移要创建的
表/索引，直接 ``op.create_table`` 会抛 ``table retrospectives already exists``。

因此 upgrade 的行为是：

- 表不存在 → 正常建表，列/约束/索引定义与本迁移原始版本**逐字一致**；
- 表已存在 → **核实必要列**：列齐全则跳过建表（保留既有数据），
  缺列则**明确失败**（抛 ``RuntimeError``），不静默放行、不擅自 ``ALTER`` 既有表；
- 索引不存在 → 建；已存在 → 核实列一致，不一致同样明确失败。

downgrade 的行为是：索引/表存在才删，缺失则跳过，可重复执行。

Downgrade 数据风险
------------------
本迁移的 downgrade 语义就是删除两张新表（**连同表内既有数据**），这是 144029
原始定义，本次幂等化**不改变该语义、也不扩大删除范围**，仅在对象缺失时不报错。
"""

from alembic import op
import sqlalchemy as sa

revision = "144029"
down_revision = "144028"
branch_labels = None
depends_on = None

TABLE_RETRO = "retrospectives"
TABLE_FINDING = "retrospective_findings"
IDX_RETRO = "ix_retrospective_project"
IDX_FINDING = "ix_retrospective_finding_parent"

COLUMNS_RETRO = (
    "id", "tenant_id", "biz_project_id", "tender_id", "outcome", "status",
    "summary", "created_by", "submitted_by", "submitted_at", "confirmed_by",
    "confirmed_at", "rejected_reason", "knowledge_status",
    "knowledge_document_id", "deposited_at", "created_at", "updated_at",
)
COLUMNS_FINDING = (
    "id", "tenant_id", "retrospective_id", "kind", "title", "content",
    "evidence_kind", "evidence_id", "evidence_note", "order_no", "created_at",
)
INDEX_COLUMNS_RETRO = ("tenant_id", "biz_project_id")
INDEX_COLUMNS_FINDING = ("tenant_id", "retrospective_id")


def _has_table(bind, name: str) -> bool:
    return name in sa.inspect(bind).get_table_names()


def _verify_columns(bind, table: str, required) -> None:
    """表已存在时核实必要列；缺列明确失败，不静默放行。"""
    existing = {c["name"] for c in sa.inspect(bind).get_columns(table)}
    missing = [c for c in required if c not in existing]
    if missing:
        raise RuntimeError(
            "144029 幂等校验失败：表 %r 已存在但缺少列 %r。"
            "本迁移不会自动补列（可能与既有数据或字段语义冲突），请人工核对后重试。"
            % (table, missing))


def _index_columns(bind, table: str, name: str):
    """返回已有索引的列元组；索引不存在返回 None。"""
    try:
        for ix in sa.inspect(bind).get_indexes(table):
            if ix.get("name") == name:
                return tuple(ix.get("column_names") or ())
    except Exception:                     # noqa: BLE001 — 方言不支持反射
        return None
    return None


def _ensure_index(bind, table: str, name: str, columns) -> None:
    current = _index_columns(bind, table, name)
    if current is None:
        op.create_index(name, table, list(columns))
        return
    if current != tuple(columns):
        raise RuntimeError(
            "144029 幂等校验失败：索引 %r 已存在但列不匹配 %r != %r，请人工核对后重试。"
            % (name, list(current), list(columns)))


def upgrade() -> None:
    bind = op.get_bind()

    if _has_table(bind, TABLE_RETRO):
        _verify_columns(bind, TABLE_RETRO, COLUMNS_RETRO)
    else:
        op.create_table(
            "retrospectives",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("biz_project_id", sa.Integer(), sa.ForeignKey("biz_projects.id"), nullable=False),
            sa.Column("tender_id", sa.Integer(), sa.ForeignKey("tenders.id"), nullable=False),
            sa.Column("outcome", sa.String(), nullable=False, server_default="unknown"),
            sa.Column("status", sa.String(), nullable=False, server_default="DRAFT"),
            sa.Column("summary", sa.Text()),
            sa.Column("created_by", sa.String()),
            sa.Column("submitted_by", sa.String()),
            sa.Column("submitted_at", sa.String()),
            sa.Column("confirmed_by", sa.String()),
            sa.Column("confirmed_at", sa.String()),
            sa.Column("rejected_reason", sa.Text()),
            sa.Column("knowledge_status", sa.String(), server_default="NONE"),
            sa.Column("knowledge_document_id", sa.Integer()),
            sa.Column("deposited_at", sa.String()),
            sa.Column("created_at", sa.String()),
            sa.Column("updated_at", sa.String()),
            sa.UniqueConstraint("tenant_id", "tender_id", name="uq_retrospective_tender"),
            sa.CheckConstraint(
                "status IN ('DRAFT', 'PENDING_REVIEW', 'CONFIRMED', 'REJECTED')",
                name="ck_retrospective_status"),
            sa.CheckConstraint(
                "outcome IN ('won', 'lost', 'invalid', 'abandoned', 'unknown')",
                name="ck_retrospective_outcome"),
        )
    _ensure_index(bind, TABLE_RETRO, IDX_RETRO, INDEX_COLUMNS_RETRO)

    if _has_table(bind, TABLE_FINDING):
        _verify_columns(bind, TABLE_FINDING, COLUMNS_FINDING)
    else:
        op.create_table(
            "retrospective_findings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("retrospective_id", sa.Integer(),
                      sa.ForeignKey("retrospectives.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(), nullable=False),
            sa.Column("title", sa.String()),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("evidence_kind", sa.String()),
            sa.Column("evidence_id", sa.Integer()),
            sa.Column("evidence_note", sa.Text()),
            sa.Column("order_no", sa.Integer(), server_default="0"),
            sa.Column("created_at", sa.String()),
            sa.CheckConstraint(
                "kind IN ('success', 'failure', 'risk', 'improvement')",
                name="ck_retrospective_finding_kind"),
        )
    _ensure_index(bind, TABLE_FINDING, IDX_FINDING, INDEX_COLUMNS_FINDING)


def downgrade() -> None:
    bind = op.get_bind()

    for table, index in ((TABLE_FINDING, IDX_FINDING), (TABLE_RETRO, IDX_RETRO)):
        if not _has_table(bind, table):
            continue
        if _index_columns(bind, table, index) is not None:
            op.drop_index(index, table_name=table)
        op.drop_table(table)
