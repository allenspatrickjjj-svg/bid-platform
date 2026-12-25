"""REPAIR-47A-08 — 知识库编码唯一性收敛到租户内

Revision ID: 144032
Revises: 144031
Create Date: 2026-12-06

背景
    ``knowledge_bases.code`` 原为**全局**唯一（``knowledge_bases_code_key``），
    而业务语义是按租户区分的知识库编码（``flywheel._ensure_knowledge_base``
    按 (tenant_id, code) 查询、``legacy_rag`` 使用 ``legacy-sources-{tenant_id}``）。
    结果是第二个租户沉淀复盘时必然命中 ``DuplicateKnowledgeBaseError``，
    在 HTTP 层表现为 500「知识库编码已存在: bid-experience」——多租户知识沉淀不可用。

变更
    * 删除全局唯一索引/约束 ``knowledge_bases_code_key``（若存在）；
    * 建立复合唯一约束 ``uq_knowledge_base_tenant_code (tenant_id, code)``。

兼容
    两处变更均按「存在才操作」处理，SQLite / PostgreSQL 均可重复执行。
"""
from alembic import op
import sqlalchemy as sa

revision = "144032"
down_revision = "144031"
branch_labels = None
depends_on = None


def _indexes(bind, table: str) -> set:
    return {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}


def _uniques(bind, table: str) -> set:
    return {u["name"] for u in sa.inspect(bind).get_unique_constraints(table)}


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # 1) 去掉全局唯一
    #    PostgreSQL 里 unique=True 生成的是**唯一约束**（同名索引由约束持有），
    #    必须先 DROP CONSTRAINT；只 DROP INDEX 会报 DependentObjectsStillExist。
    idx = _indexes(bind, "knowledge_bases")
    uniq = _uniques(bind, "knowledge_bases")
    if "knowledge_bases_code_key" in uniq:
        op.drop_constraint("knowledge_bases_code_key", "knowledge_bases",
                           type_="unique")
    elif "knowledge_bases_code_key" in idx:
        op.drop_index("knowledge_bases_code_key", table_name="knowledge_bases")
    elif dialect == "sqlite":
        # SQLite 的 batch DDL 在 with 退出时才真正执行，必须连同 with 一起捕获，
        # 否则「本来就没有该约束」的新库会被 ValueError 打断。
        try:
            with op.batch_alter_table("knowledge_bases") as batch:
                batch.drop_constraint("knowledge_bases_code_key", type_="unique")
        except Exception:      # noqa: BLE001 — 旧库可能本就没有该约束
            pass

    # 2) 建立 (tenant_id, code) 复合唯一
    idx = _indexes(bind, "knowledge_bases")
    uniq = _uniques(bind, "knowledge_bases")
    if "uq_knowledge_base_tenant_code" not in idx | uniq:
        op.create_index("uq_knowledge_base_tenant_code", "knowledge_bases",
                        ["tenant_id", "code"], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    idx = _indexes(bind, "knowledge_bases")
    if "uq_knowledge_base_tenant_code" in idx:
        op.drop_index("uq_knowledge_base_tenant_code", table_name="knowledge_bases")
    if "knowledge_bases_code_key" not in _indexes(bind, "knowledge_bases"):
        op.create_index("knowledge_bases_code_key", "knowledge_bases",
                        ["code"], unique=True)
