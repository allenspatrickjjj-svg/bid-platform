"""TASK-AI-BID-005 — External Agent Collaboration 建表（Phase2/3）。

Revision ID: 139004
Revises: 139003
Create Date: 2026-10-15

- ``bid_context_packages``：外发上下文包（Human Gate A 前置审阅对象），
  仅引用 Phase5 知识资产 canonical reference（JSON refs），不复制业务数据。
- ``external_agent_tasks``：外部 Agent 任务，状态机
  DRAFT → WAITING_HUMAN_APPROVAL → APPROVED_FOR_DISPATCH → QUEUED → RUNNING
  → SUCCEEDED → WAITING_RESULT_REVIEW → ACCEPTED/REJECTED（异常终态
  FAILED/TIMED_OUT/CANCELLED）。
  Gate A 红线：``approved_context_hash`` 记录审批时 Context Package
  content_hash；审批后内容变更 → 审批自动失效（dispatch 前置校验）。
- ``external_agent_results``：外部 Agent 返回结果，必须经 Human Gate B
  审核；``reviewed_result_hash`` 记录审核时结果内容 hash，结果变更 →
  审核自动失效。Draft-only 导入由路由层强制（ACCEPTED + accepted=True）。

幂等：建表前 inspect 表集合；downgrade 对称删表。
跨方言：SQLite/PostgreSQL 均适用（op.create_table + 内联外键）。
"""
from alembic import op
import sqlalchemy as sa


revision = "139004"
down_revision = "139003"
branch_labels = depends_on = None


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def _existing_columns(bind, table: str) -> set:
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "bid_context_packages" not in tables:
        op.create_table(
            "bid_context_packages",
            sa.Column("context_package_id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("bid_id", sa.Integer(), nullable=False),
            sa.Column("is_external", sa.Boolean(), server_default="1"),
            sa.Column("sensitive_level", sa.String(), server_default="internal"),
            sa.Column("source_document_refs", sa.JSON(), nullable=True),
            sa.Column("project_background", sa.Text(), nullable=True),
            sa.Column("tender_requirements", sa.Text(), nullable=True),
            sa.Column("technical_requirements", sa.Text(), nullable=True),
            sa.Column("commercial_requirements", sa.Text(), nullable=True),
            sa.Column("scoring_criteria", sa.Text(), nullable=True),
            sa.Column("identified_risks", sa.Text(), nullable=True),
            sa.Column("recommended_solution_directions", sa.Text(), nullable=True),
            sa.Column("knowledge_asset_refs", sa.JSON(), nullable=True),
            sa.Column("citation_trace", sa.Text(), nullable=True),
            sa.Column("created_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("schema_version", sa.String(), server_default="1.0"),
            sa.Column("content_hash", sa.String(), nullable=True),
        )
        op.create_index(
            "ix_bid_context_packages_tenant_bid", "bid_context_packages",
            ["tenant_id", "bid_id"])

    if "external_agent_tasks" not in tables:
        op.create_table(
            "external_agent_tasks",
            sa.Column("task_id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("bid_id", sa.Integer(), nullable=False),
            sa.Column("context_package_id", sa.Integer(),
                      sa.ForeignKey("bid_context_packages.context_package_id"),
                      nullable=False),
            sa.Column("provider", sa.String(), nullable=False),
            sa.Column("capability", sa.String(), nullable=False),
            sa.Column("task_instruction", sa.Text(), nullable=False),
            sa.Column("requested_sections", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(), server_default="DRAFT"),
            sa.Column("correlation_id", sa.String(), unique=True),
            sa.Column("idempotency_key", sa.String(), nullable=True),
            sa.Column("requested_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("human_gate_a_approved", sa.Boolean(), server_default="0"),
            sa.Column("human_gate_a_approved_at", sa.DateTime(), nullable=True),
            sa.Column("human_gate_a_approved_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=True),
            sa.Column("approved_context_hash", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("failure_code", sa.String(), nullable=True),
            sa.Column("failure_message", sa.Text(), nullable=True),
            sa.Column("retry_count", sa.Integer(), server_default="0"),
        )
        op.create_index(
            "ix_external_agent_tasks_tenant_status", "external_agent_tasks",
            ["tenant_id", "status"])
        op.create_index(
            "ix_external_agent_tasks_tenant_idem", "external_agent_tasks",
            ["tenant_id", "idempotency_key"])
    else:
        # 既有库（create_all 建立）增量补列：Gate A 审批失效追踪
        cols = _existing_columns(bind, "external_agent_tasks")
        if "approved_context_hash" not in cols:
            op.add_column("external_agent_tasks",
                          sa.Column("approved_context_hash", sa.String(),
                                    nullable=True))

    if "external_agent_results" not in tables:
        op.create_table(
            "external_agent_results",
            sa.Column("result_id", sa.Integer(), primary_key=True),
            sa.Column("task_id", sa.Integer(),
                      sa.ForeignKey("external_agent_tasks.task_id"),
                      nullable=False),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("provider", sa.String(), nullable=False),
            sa.Column("raw_response_ref", sa.String(), nullable=True),
            sa.Column("normalized_content", sa.Text(), nullable=False),
            sa.Column("proposed_sections", sa.JSON(), nullable=True),
            sa.Column("citations", sa.JSON(), nullable=True),
            sa.Column("validation_status", sa.String(), nullable=True),
            sa.Column("validation_findings", sa.Text(), nullable=True),
            sa.Column("received_at", sa.DateTime(), nullable=True),
            sa.Column("reviewed_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("accepted", sa.Boolean(), nullable=True),
            sa.Column("reviewed_result_hash", sa.String(), nullable=True),
        )
        op.create_index(
            "ix_external_agent_results_tenant_task", "external_agent_results",
            ["tenant_id", "task_id"])
    else:
        cols = _existing_columns(bind, "external_agent_results")
        if "reviewed_result_hash" not in cols:
            op.add_column("external_agent_results",
                          sa.Column("reviewed_result_hash", sa.String(),
                                    nullable=True))


def downgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "external_agent_results" in tables:
        op.drop_index("ix_external_agent_results_tenant_task",
                      table_name="external_agent_results")
        op.drop_table("external_agent_results")
    if "external_agent_tasks" in tables:
        op.drop_index("ix_external_agent_tasks_tenant_idem",
                      table_name="external_agent_tasks")
        op.drop_index("ix_external_agent_tasks_tenant_status",
                      table_name="external_agent_tasks")
        op.drop_table("external_agent_tasks")
    if "bid_context_packages" in tables:
        op.drop_index("ix_bid_context_packages_tenant_bid",
                      table_name="bid_context_packages")
        op.drop_table("bid_context_packages")
