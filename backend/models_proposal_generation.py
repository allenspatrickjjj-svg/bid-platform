"""TASK-AI-BID-006 — Proposal Generation Engine 领域模型（编排元数据权威）。

定位与红线（遵循 TASK-AI-BID-006-REUSE-MAP.md）：
- 本模块两个模型只保存【编排元数据 / 引用 / 状态 / 版本 / 审计】，
  **绝不保存另一份完整 Proposal 正文**。正文权威仍是 Solution/SolutionContent
  （ai_draft/human_edit/final）与 ExternalAgentDraft（外部草稿）。
- 仅 canonical 引用：bid_id / solution_id / context_package_id / agent_task_id /
  solution_content_id / external_agent_draft_id 均为只读外键或引用，不复制业务数据。
- 不创建第二 Proposal/Solution 权威、第二质量权威、第二 Agent Runtime。
- tenant_id 参与关键唯一性约束；跨租户默认拒绝（fail closed）。
- 状态只能由服务层（ProposalGenerationOrchestrator）按状态机流转；
  客户端不得直接设置服务端状态。
"""
from datetime import datetime

from sqlalchemy import (Column, DateTime, Float, ForeignKey, Index, Integer,
                        String, Text, UniqueConstraint)
from sqlalchemy import JSON
from sqlalchemy.orm import relationship

from models import Base, Tenant, User


# ----------------------------------------------------------------------
# 章节类型（8 种默认章节）
# ----------------------------------------------------------------------

SECTION_TYPES = (
    "PROJECT_UNDERSTANDING",
    "TECHNICAL_SOLUTION",
    "IMPLEMENTATION_PLAN",
    "PERSONNEL_ORGANIZATION",
    "SERVICE_ASSURANCE",
    "RISK_CONTROL",
    "COMMERCIAL_RESPONSE",
    "SCORING_CRITERIA_RESPONSE",
)

# ----------------------------------------------------------------------
# 状态机（Plan 与 Section Task 共用词汇，迁移约束在编排器强制）
# ----------------------------------------------------------------------

# 正常主链
STATUS_PENDING = "PENDING"
STATUS_READY = "READY"
STATUS_WAITING_HUMAN_APPROVAL = "WAITING_HUMAN_APPROVAL"
STATUS_QUEUED = "QUEUED"
STATUS_GENERATING = "GENERATING"
STATUS_GENERATED = "GENERATED"
STATUS_VALIDATING = "VALIDATING"
STATUS_WAITING_HUMAN_REVIEW = "WAITING_HUMAN_REVIEW"
STATUS_ACCEPTED = "ACCEPTED"
STATUS_REJECTED = "REJECTED"
STATUS_ASSEMBLED = "ASSEMBLED"
# 异常终态
STATUS_FAILED = "FAILED"
STATUS_TIMED_OUT = "TIMED_OUT"
STATUS_CANCELLED = "CANCELLED"

TERMINAL_STATUSES = (
    STATUS_ACCEPTED, STATUS_REJECTED, STATUS_ASSEMBLED,
    STATUS_FAILED, STATUS_TIMED_OUT, STATUS_CANCELLED,
)

# 合法状态迁移表（服务层唯一权威；客户端不得直接设置状态）
# key: 当前状态；value: 允许的下一状态集合
ALLOWED_TRANSITIONS = {
    STATUS_PENDING: {STATUS_READY, STATUS_CANCELLED, STATUS_FAILED},
    STATUS_READY: {STATUS_WAITING_HUMAN_APPROVAL, STATUS_QUEUED, STATUS_CANCELLED, STATUS_FAILED},
    STATUS_WAITING_HUMAN_APPROVAL: {STATUS_QUEUED, STATUS_CANCELLED, STATUS_FAILED},
    STATUS_QUEUED: {STATUS_GENERATING, STATUS_TIMED_OUT, STATUS_CANCELLED, STATUS_FAILED},
    STATUS_GENERATING: {STATUS_GENERATED, STATUS_FAILED, STATUS_TIMED_OUT, STATUS_CANCELLED},
    STATUS_GENERATED: {STATUS_VALIDATING, STATUS_FAILED, STATUS_CANCELLED},
    STATUS_VALIDATING: {STATUS_WAITING_HUMAN_REVIEW, STATUS_FAILED, STATUS_CANCELLED},
    STATUS_WAITING_HUMAN_REVIEW: {STATUS_ACCEPTED, STATUS_REJECTED, STATUS_CANCELLED},
    STATUS_ACCEPTED: {STATUS_ASSEMBLED, STATUS_CANCELLED},
    STATUS_REJECTED: {STATUS_PENDING, STATUS_CANCELLED},  # 拒绝后可重建章节任务
    STATUS_ASSEMBLED: set(),  # 终态
    STATUS_FAILED: {STATUS_QUEUED, STATUS_CANCELLED},     # 允许重试
    STATUS_TIMED_OUT: {STATUS_QUEUED, STATUS_CANCELLED},  # 允许重试
    STATUS_CANCELLED: set(),  # 终态
}


class ProposalGenerationPlan(Base):
    """投标方案生成计划（编排元数据，非正文）。

    一次「Bid Analysis → Proposal Draft」编排的顶层实体。section_plan /
    knowledge_asset_refs / source_document_refs / citation_trace 均以 JSON
    引用保存，content_hash 用于「输入变化后既有生成/审批结果失效」检测。
    """
    __tablename__ = "proposal_generation_plans"
    __table_args__ = (
        # 幂等/唯一性：同一租户同一 bid 同一输入哈希只保留一条生效计划
        # （历史版本由 version 区分；content_hash 参与唯一约束）。
        UniqueConstraint("tenant_id", "bid_id", "content_hash",
                         name="uq_proposal_plan_input"),
        Index("ix_proposal_plan_tenant_bid", "tenant_id", "bid_id"),
        Index("ix_proposal_plan_tenant_status", "tenant_id", "status"),
    )

    plan_id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    bid_id = Column(Integer, nullable=False, comment="关联 Bid 项目 ID")
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=True,
                         comment="目标方案（既有 Solution 权威，草稿落点）")
    context_package_id = Column(
        Integer, ForeignKey("bid_context_packages.context_package_id"),
        nullable=True, comment="输入上下文包（TASK-005 权威，只读引用）")

    status = Column(String, default=STATUS_PENDING, comment="编排状态机")
    generation_strategy = Column(String, comment="生成策略：internal/external/mixed")
    section_plan = Column(JSON, comment="章节规划（JSON：8 章节 + 顺序 + 执行模式）")
    knowledge_asset_refs = Column(JSON, comment="Phase5 知识资产引用（canonical reference）")
    source_document_refs = Column(JSON, comment="招标文档引用（canonical reference）")
    citation_trace = Column(Text, comment="引用追溯（JSON 文本）")
    content_hash = Column(String, comment="计划输入哈希；输入变化后既有结果失效")
    version = Column(Integer, default=1, comment="计划版本（输入变化重建递增）")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    tenant = relationship("Tenant")
    creator = relationship("User", foreign_keys=[created_by])
    section_tasks = relationship(
        "ProposalSectionTask", back_populates="plan",
        cascade="all, delete-orphan",
        primaryjoin="ProposalGenerationPlan.plan_id==ProposalSectionTask.plan_id")


class ProposalSectionTask(Base):
    """章节级生成任务（编排元数据，非正文）。

    每章节独立状态机；execution_mode ∈ internal / external。
    内部路径 → solution_content_id（SolutionContent.ai_draft）；
    外部路径 → external_agent_draft_id（ExternalAgentDraft）+ agent_task_id
    （ExternalAgentTask，TASK-005 权威）。三者均为只读引用，绝不复制正文。
    """
    __tablename__ = "proposal_section_tasks"
    __table_args__ = (
        # 幂等/唯一性：同一计划内同一章节类型唯一（一个章节一条任务）。
        UniqueConstraint("plan_id", "section_type",
                         name="uq_proposal_section_per_plan"),
        Index("ix_proposal_section_tenant_status", "tenant_id", "status"),
        Index("ix_proposal_section_plan", "plan_id"),
    )

    section_task_id = Column(Integer, primary_key=True)
    plan_id = Column(Integer,
                     ForeignKey("proposal_generation_plans.plan_id"),
                     nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    solution_id = Column(Integer, ForeignKey("solutions.id"), nullable=True,
                         comment="目标方案（既有 Solution 权威）")
    section_type = Column(String, nullable=False, comment="8 种章节类型之一")
    execution_mode = Column(String, comment="internal / external")

    # 执行引用（只读；不复制正文）
    agent_task_id = Column(Integer, ForeignKey("external_agent_tasks.task_id"),
                           nullable=True, comment="外部路径：TASK-005 Agent Task")
    solution_content_id = Column(Integer, ForeignKey("solution_contents.id"),
                                 nullable=True, comment="内部路径：SolutionContent.ai_draft")
    external_agent_draft_id = Column(Integer,
                                     ForeignKey("external_agent_drafts.draft_id"),
                                     nullable=True, comment="外部路径：ExternalAgentDraft")

    status = Column(String, default=STATUS_PENDING, comment="章节状态机")
    input_hash = Column(String, comment="本章节输入哈希；输入变化后结果失效")
    result_hash = Column(String, comment="本章节结果哈希；审批锚定（变化失效）")
    validation_findings = Column(Text, comment="验证发现问题（JSON 文本）")
    citation_trace = Column(Text, comment="引用追溯（JSON 文本）")
    confidence = Column(Float, comment="生成置信度（0~1；低置信度触发 Quality Gate）")
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    version = Column(Integer, default=1, comment="章节任务版本")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    plan = relationship("ProposalGenerationPlan", back_populates="section_tasks")
    tenant = relationship("Tenant")
    reviewer = relationship("User", foreign_keys=[reviewed_by])

# ---------------------------------------------------------------------------
# 外部执行端回传的待审核正文（多执行端编写的暂存区）
# ---------------------------------------------------------------------------

STATUS_DRAFT_PENDING = "PENDING"
STATUS_DRAFT_ACCEPTED = "ACCEPTED"
STATUS_DRAFT_REJECTED = "REJECTED"


class ProposalSectionDraft(Base):
    """章节级外部回传正文（暂存，**不是**方案正文）。

    存在的理由：平台红线要求「人工接受后才写 SolutionContent」，
    而外部执行端（WorkBuddy / 豆包 / 中转站 / 本地模型）生成的正文
    必须先有落脚点供人工审核。本表即该暂存区：

    - 提交时写入 PENDING，绝不自动接受、绝不写入方案正文；
    - 人工接受章节后标记 ACCEPTED；
    - 随后由 Assembly 读取 ACCEPTED 草稿，经既有方案服务写入
      SolutionContent(ai_draft)，形成正式方案版本的基础。

    红线：本表内容**永远不直接成为 final**；final 只能由人工确认产生。
    """

    __tablename__ = "proposal_section_drafts"
    __table_args__ = (
        Index("ix_proposal_draft_tenant_section", "tenant_id", "section_task_id"),
        Index("ix_proposal_draft_status", "tenant_id", "status"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    section_task_id = Column(
        Integer, ForeignKey("proposal_section_tasks.section_task_id"),
        nullable=False, comment="所属章节任务")
    content = Column(Text, nullable=False, comment="外部执行端回传的正文")
    executor = Column(String, comment="执行端标识（WorkBuddy / 豆包 / 中转站 / 本地模型）")
    status = Column(String, default=STATUS_DRAFT_PENDING,
                    comment="PENDING / ACCEPTED / REJECTED")
    content_hash = Column(String, comment="正文哈希；用于审核期防篡改")
    submitted_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    submitted_at = Column(DateTime, default=datetime.utcnow)
    reviewed_at = Column(DateTime, nullable=True)

    tenant = relationship("Tenant")
    submitter = relationship("User", foreign_keys=[submitted_by])

# ---------------------------------------------------------------------------
# 章节编写思路与框架大纲（人工可改、确认后作为执行端编写依据）
# ---------------------------------------------------------------------------

OUTLINE_DRAFT = "DRAFT"
OUTLINE_CONFIRMED = "CONFIRMED"


class ProposalOutline(Base):
    """章节级编写思路与框架大纲。

    - thinking：针对本章节相关评分点的编写思路（怎么答才能得分）；
    - outline：本章节的框架大纲（分层标题结构）；
    - status：DRAFT（平台生成，未确认）/ CONFIRMED（人工确认或改写后确认）。

    只有 CONFIRMED 的大纲才会作为执行端（平台 AI / MCP 豆包 / WorkBuddy /
    灵犀）编写该章节时的依据；DRAFT 仅作草稿展示，不参与任务包。
    """

    __tablename__ = "proposal_outlines"
    __table_args__ = (
        UniqueConstraint("plan_id", "section_type",
                         name="uq_proposal_outline_per_plan_section"),
        Index("ix_proposal_outline_tenant_plan", "tenant_id", "plan_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    plan_id = Column(Integer, ForeignKey("proposal_generation_plans.plan_id"),
                     nullable=False)
    section_type = Column(String, nullable=False)
    score_item_ids = Column(JSON, comment="本章节关联的评分项 id 列表")
    thinking = Column(Text, comment="针对评分点的编写思路")
    outline = Column(Text, comment="框架大纲（分层结构）")
    status = Column(String, default=OUTLINE_DRAFT,
                    comment="DRAFT / CONFIRMED")
    generated_at = Column(DateTime, default=datetime.utcnow)
    confirmed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    confirmed_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow,
                        onupdate=datetime.utcnow)

    tenant = relationship("Tenant")
    confirmer = relationship("User", foreign_keys=[confirmed_by])
