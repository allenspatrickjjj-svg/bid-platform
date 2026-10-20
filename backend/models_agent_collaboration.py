"""External Agent Collaboration Domain Models（TASK-AI-BID-005）
基于现有 MCP Runtime 和 Agent Execution 扩展，遵循：
1. 复用 Phase5 Knowledge Center canonical reference，不创建新权威
2. 外部 Agent 协同状态机，与 Agent Execution 兼容
3. 严格 Human Gate 隔离，无绕过机制
"""
from sqlalchemy import Column, Integer, String, Text, ForeignKey, DateTime, Boolean, JSON, Float
from sqlalchemy.orm import relationship
from datetime import datetime
from models import Base, Tenant, User

class BidContextPackage(Base):
    """投标上下文包 - 外部 Agent 的输入上下文

    仅引用 Phase5 知识资产 canonical reference，不复制数据
    所有关键结论可追溯至招标文件或知识资产
    """
    __tablename__ = "bid_context_packages"

    context_package_id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    bid_id = Column(Integer, nullable=False, comment="关联 Bid 项目 ID")

    # 外发控制与敏感字段
    is_external = Column(Boolean, default=True, comment="是否可外发到外部 Agent")
    sensitive_level = Column(String, default="internal", comment="internal/confidential/restricted")

    # 招标文档引用
    source_document_refs = Column(JSON, comment="关联招标文件引用（source_type:bid_tender，source_id）")
    project_background = Column(Text, comment="项目背景摘要")
    tender_requirements = Column(Text, comment="招标需求摘要")
    technical_requirements = Column(Text, comment="技术需求摘要")
    commercial_requirements = Column(Text, comment="商务需求摘要")
    scoring_criteria = Column(Text, comment="评分标准摘要")
    identified_risks = Column(Text, comment="已识别风险摘要")
    recommended_solution_directions = Column(Text, comment="推荐方案方向")

    # 知识资产引用 - Phase5 canonical reference
    knowledge_asset_refs = Column(JSON, comment="关联知识资产 IDs（type: asset_type, id: asset_id）")
    citation_trace = Column(Text, comment="引用追溯（JSON 格式）")

    # 审计字段
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    schema_version = Column(String, default="1.0")
    content_hash = Column(String, comment="上下文包哈希，用于幂等判断与重复提交检测")

    # 关系
    tenant = relationship("Tenant")
    creator = relationship("User")

class ExternalAgentTask(Base):
    """外部 Agent 任务 - 与 Agent Execution 状态机兼容

    状态机：
    DRAFT → WAITING_HUMAN_APPROVAL → APPROVED_FOR_DISPATCH → QUEUED → RUNNING → SUCCEEDED → WAITING_RESULT_REVIEW → ACCEPTED/REJECTED
    异常终态：FAILED/TIMED_OUT/CANCELLED
    """
    __tablename__ = "external_agent_tasks"

    task_id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    bid_id = Column(Integer, nullable=False)
    context_package_id = Column(Integer, ForeignKey("bid_context_packages.context_package_id"), nullable=False)

    # Agent 配置
    provider = Column(String, nullable=False, comment="外部 Agent 提供商（如：workbuddy/doubao）")
    capability = Column(String, nullable=False, comment="能力类型（如：bid_strategy/solution_design）")
    task_instruction = Column(Text, nullable=False, comment="任务指令")
    requested_sections = Column(JSON, comment="请求生成的章节列表")

    # 状态与控制
    status = Column(String, default="DRAFT", comment="任务状态，遵循指定状态机")
    correlation_id = Column(String, unique=True, comment="关联 ID，用于追踪与审计")
    idempotency_key = Column(String, comment="幂等键，防止重复提交")

    # 审批与 Human Gate
    requested_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    human_gate_a_approved = Column(Boolean, default=False, comment="Human Gate A（外发前）审批通过")
    human_gate_a_approved_at = Column(DateTime)
    human_gate_a_approved_by = Column(Integer, ForeignKey("users.id"))
    approved_context_hash = Column(String, comment="Gate A 审批时 Context Package 的 content_hash；context 变化后审批自动失效")

    # 执行时间
    created_at = Column(DateTime, default=datetime.utcnow)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)

    # 失败处理
    failure_code = Column(String)
    failure_message = Column(Text)
    retry_count = Column(Integer, default=0)

    # 关系
    tenant = relationship("Tenant")
    creator = relationship("User", foreign_keys=[requested_by])
    context_package = relationship("BidContextPackage")

class ExternalAgentResult(Base):
    """外部 Agent 返回结果

    必须经过 Human Gate B 审核，未经审核不得用于业务流程
    """
    __tablename__ = "external_agent_results"

    result_id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("external_agent_tasks.task_id"), nullable=False)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)

    # Agent 信息
    provider = Column(String, nullable=False)
    raw_response_ref = Column(String, comment="原始结果引用（如：MCP 存储路径）")
    normalized_content = Column(Text, nullable=False, comment="标准化内容（去敏感、格式化）")
    proposed_sections = Column(JSON, comment="建议生成的章节内容")

    # 引用与可追溯
    citations = Column(JSON, comment="引用关系（asset_id/类型/位置）")
    validation_status = Column(String, comment="验证状态：PASSED/FAILED/WARNING")
    validation_findings = Column(Text, comment="验证发现问题")

    # 审核与 Human Gate B
    received_at = Column(DateTime, default=datetime.utcnow)
    reviewed_by = Column(Integer, ForeignKey("users.id"))
    reviewed_at = Column(DateTime)
    accepted = Column(Boolean, comment="是否通过 Human Gate B 审核")
    reviewed_result_hash = Column(String, comment="Gate B 审核时结果内容 hash；结果变化后审核自动失效")

    # 关系
    task = relationship("ExternalAgentTask")
    reviewer = relationship("User", foreign_keys=[reviewed_by])


class ExternalAgentDraft(Base):
    """外部 Agent 结果导入的持久化 Draft（TASK-E Import as Draft 真实语义）。

    仅承载「导入为草稿」的最小标记对象：
    - 与 task/result/bid/context 建立关联，保存 citation_trace；
    - 强制标记 AI_GENERATED / EXTERNAL_AGENT_GENERATED / HUMAN_REVIEW_REQUIRED；
    - 绝不写入正式 Proposal / ACTIVE Knowledge Asset（草稿态，须人工复核后另行走正式沉淀）。
    """
    __tablename__ = "external_agent_drafts"

    draft_id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    task_id = Column(Integer, ForeignKey("external_agent_tasks.task_id"), nullable=False)
    result_id = Column(Integer, ForeignKey("external_agent_results.result_id"), nullable=False)
    bid_id = Column(Integer, nullable=False)
    context_package_id = Column(Integer, ForeignKey("bid_context_packages.context_package_id"), nullable=False)
    chapter_id = Column(Integer, comment="目标章节（可选）")

    content = Column(Text, comment="草稿正文（来自 result.normalized_content）")
    proposed_sections = Column(JSON, comment="建议章节内容")
    citation_trace = Column(Text, comment="引用追溯（JSON：task/result/bid/context/citations）")
    generation_flags = Column(JSON, comment="生成标记：AI_GENERATED/EXTERNAL_AGENT_GENERATED/HUMAN_REVIEW_REQUIRED")
    status = Column(String, default="DRAFT", comment="草稿态（DRAFT；不进入正式 Proposal）")
    idempotency_key = Column(String, unique=True, comment="幂等键：import-draft-{task_id}-{result_id}")
    imported_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    imported_at = Column(DateTime, default=datetime.utcnow)

    # 关系
    tenant = relationship("Tenant")
    task = relationship("ExternalAgentTask")
    result = relationship("ExternalAgentResult")
    importer = relationship("User", foreign_keys=[imported_by])
