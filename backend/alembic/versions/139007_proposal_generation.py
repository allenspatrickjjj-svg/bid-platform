"""TASK-AI-BID-006 — Proposal Generation Engine 编排元数据建表。

Revision ID: 139007
Revises: 139006
Create Date: 2026-10-15

补登 ``proposal_generation_plans`` 与 ``proposal_section_tasks``
（models_proposal_generation.ProposalGenerationPlan / ProposalSectionTask）。

定位：仅编排元数据/引用/状态/版本/审计，绝不保存另一份完整 Proposal 正文。
- plan：tenant_id + bid_id + solution_id + context_package_id + status +
  generation_strategy + section_plan(JSON) + knowledge_asset_refs(JSON) +
  source_document_refs(JSON) + citation_trace + content_hash + version +
  created_by + timestamps。
- section task：plan_id + tenant_id + solution_id + section_type +
  execution_mode + agent_task_id / solution_content_id /
  external_agent_draft_id（均为只读引用）+ status + input_hash +
  result_hash + validation_findings + citation_trace + confidence +
  reviewed_by/at + version + timestamps。

约束：
- tenant_id 参与关键唯一约束：plan (tenant_id,bid_id,content_hash) 唯一；
  section task (plan_id,section_type) 唯一。
- 索引：plan(tenant_id,bid_id) / plan(tenant_id,status) /
  section(tenant_id,status) / section(plan_id)。
- FK：tenants / solutions / bid_context_packages / users /
  proposal_generation_plans / external_agent_tasks / solution_contents /
  external_agent_drafts。

幂等：建表前 inspect 表集合；additive、不破坏既有表；downgrade 对称删表。
"""
from alembic import op
import sqlalchemy as sa


revision = "139007"
down_revision = "139006"
branch_labels = depends_on = None


def _existing_tables(bind) -> set:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "proposal_generation_plans" not in tables:
        op.create_table(
            "proposal_generation_plans",
            sa.Column("plan_id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("bid_id", sa.Integer(), nullable=False),
            sa.Column("solution_id", sa.Integer(),
                      sa.ForeignKey("solutions.id"), nullable=True),
            sa.Column("context_package_id", sa.Integer(),
                      sa.ForeignKey("bid_context_packages.context_package_id"),
                      nullable=True),
            sa.Column("status", sa.String(), server_default="PENDING"),
            sa.Column("generation_strategy", sa.String(), nullable=True),
            sa.Column("section_plan", sa.JSON(), nullable=True),
            sa.Column("knowledge_asset_refs", sa.JSON(), nullable=True),
            sa.Column("source_document_refs", sa.JSON(), nullable=True),
            sa.Column("citation_trace", sa.Text(), nullable=True),
            sa.Column("content_hash", sa.String(), nullable=True),
            sa.Column("version", sa.Integer(), server_default="1"),
            sa.Column("created_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("tenant_id", "bid_id", "content_hash",
                                name="uq_proposal_plan_input"),
        )
        op.create_index("ix_proposal_plan_tenant_bid",
                        "proposal_generation_plans", ["tenant_id", "bid_id"])
        op.create_index("ix_proposal_plan_tenant_status",
                        "proposal_generation_plans", ["tenant_id", "status"])

    if "proposal_section_tasks" not in tables:
        op.create_table(
            "proposal_section_tasks",
            sa.Column("section_task_id", sa.Integer(), primary_key=True),
            sa.Column("plan_id", sa.Integer(),
                      sa.ForeignKey("proposal_generation_plans.plan_id"),
                      nullable=False),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("solution_id", sa.Integer(),
                      sa.ForeignKey("solutions.id"), nullable=True),
            sa.Column("section_type", sa.String(), nullable=False),
            sa.Column("execution_mode", sa.String(), nullable=True),
            sa.Column("agent_task_id", sa.Integer(),
                      sa.ForeignKey("external_agent_tasks.task_id"),
                      nullable=True),
            sa.Column("solution_content_id", sa.Integer(),
                      sa.ForeignKey("solution_contents.id"), nullable=True),
            sa.Column("external_agent_draft_id", sa.Integer(),
                      sa.ForeignKey("external_agent_drafts.draft_id"),
                      nullable=True),
            sa.Column("status", sa.String(), server_default="PENDING"),
            sa.Column("input_hash", sa.String(), nullable=True),
            sa.Column("result_hash", sa.String(), nullable=True),
            sa.Column("validation_findings", sa.Text(), nullable=True),
            sa.Column("citation_trace", sa.Text(), nullable=True),
            sa.Column("confidence", sa.Float(), nullable=True),
            sa.Column("reviewed_by", sa.Integer(),
                      sa.ForeignKey("users.id"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("version", sa.Integer(), server_default="1"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("plan_id", "section_type",
                                name="uq_proposal_section_per_plan"),
        )
        op.create_index("ix_proposal_section_tenant_status",
                        "proposal_section_tasks", ["tenant_id", "status"])
        op.create_index("ix_proposal_section_plan",
                        "proposal_section_tasks", ["plan_id"])


def downgrade():
    bind = op.get_bind()
    tables = _existing_tables(bind)
    if "proposal_section_tasks" in tables:
        op.drop_index("ix_proposal_section_plan",
                      table_name="proposal_section_tasks")
        op.drop_index("ix_proposal_section_tenant_status",
                      table_name="proposal_section_tasks")
        op.drop_table("proposal_section_tasks")
    if "proposal_generation_plans" in tables:
        op.drop_index("ix_proposal_plan_tenant_status",
                      table_name="proposal_generation_plans")
        op.drop_index("ix_proposal_plan_tenant_bid",
                      table_name="proposal_generation_plans")
        op.drop_table("proposal_generation_plans")
