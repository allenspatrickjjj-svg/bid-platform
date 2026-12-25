"""Bid Knowledge Asset Center Models（TASK-AI-BID-003）
基于 W2-C01/C02/C03，仅新增投标知识资产模型，复用 canonical 实体，严格遵循：
1. 仅 canonical reference，不创建第二知识权威
2. 租户隔离（tenant_id NOT NULL）
3. lifecycle status + human approval boundary
"""
from sqlalchemy import Column, Integer, String, Text, ForeignKey, Float, DateTime, Boolean, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from models import Base, Tenant, KnowledgeDocument, User


class BidCase(Base):
    """投标案例（核心知识资产）
    仅引用 canonical 实体，不创建业务数据副本
    """
    __tablename__ = "bid_cases"
    __table_args__ = (
        UniqueConstraint("tenant_id", "case_code", name="uq_bid_case_code"),
        # REPAIR-24A：同一复盘只投影一条案例
        UniqueConstraint("tenant_id", "source_retrospective_id",
                         name="uq_bid_cases_source_retro"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    # 引用 canonical 业务实体（Bid 相关，不创建副本）
    project_id = Column(Integer, nullable=False, comment="关联 Bid 项目 ID")
    # REPAIR-24A：复盘溯源与 canonical 归属（旧行保持 NULL）
    source_retrospective_id = Column(Integer, comment="来源复盘 id（幂等键）")
    biz_project_id = Column(Integer, comment="canonical 项目 id")
    tender_id = Column(Integer, comment="来源招标 id")
    # 投标核心属性
    case_code = Column(String, nullable=False, comment="案例编号")
    case_name = Column(String, nullable=False, comment="项目名称")
    industry = Column(String, comment="行业（如：电力/通信）")
    region = Column(String, comment="区域（如：华东/华北）")
    total_amount = Column(Float, comment="中标金额（元）")
    bidding_unit = Column(String, comment="招标单位")
    winning_rate = Column(Float, comment="中标概率（历史平均）")
    # 生命周期 + 人工审核边界
    lifecycle_status = Column(String, default="DRAFT", comment="DRAFT/APPROVED/REJECTED/ARCHIVED")
    human_approval_state = Column(String, default="PENDING", comment="PENDING/APPROVED/REJECTED")
    approved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    # 时间戳
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    # 租户隔离：tenant_id 外键
    tenant = relationship("Tenant", foreign_keys=[tenant_id])
    approved_user = relationship("User", foreign_keys=[approved_by])


class FailureCase(Base):
    """未中标案例（失败经验）
    引用 canonical，记录丢分原因与改进建议
    """
    __tablename__ = "failure_cases"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source_execution_id", name="uq_failure_case_execution"),
        UniqueConstraint("tenant_id", "source_retrospective_id",
                         name="uq_failure_cases_source_retro"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    source_execution_id = Column(Integer, comment="关联执行 ID（canonical ExternalExecution）")
    # REPAIR-24A：复盘溯源与 canonical 归属（旧行保持 NULL）
    source_retrospective_id = Column(Integer, comment="来源复盘 id（幂等键）")
    biz_project_id = Column(Integer, comment="canonical 项目 id")
    tender_id = Column(Integer, comment="来源招标 id")
    
    # 失败核心属性
    project_name = Column(String, nullable=False)
    competition_analysis = Column(Text, comment="竞争情况分析")
    failure_reasons = Column(Text, comment="主要失败原因（json 数组文本）")
    scoring_details = Column(Text, comment="丢分项明细")
    improvement_suggestions = Column(Text, comment="改进建议")
    # 人工审核边界
    human_approval_state = Column(String, default="PENDING")
    created_at = Column(DateTime, default=func.now())


class SolutionTemplate(Base):
    """方案模板（复用资产）
    引用 canonical 方案，记录评分效果与使用次数
    """
    __tablename__ = "solution_templates"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    template_code = Column(String, nullable=False)
    template_type = Column(String, comment="方案类型：技术方案/商务方案/报价方案")
    industry = Column(String)
    technical_direction = Column(String, comment="技术方向")
    chapter_structure = Column(Text, comment="章节结构（JSON）")
    usage_count = Column(Integer, default=0, comment="使用次数")
    score_effect = Column(Float, comment="历史平均评分效果")
    human_approval_state = Column(String, default="PENDING")
    created_at = Column(DateTime, default=func.now())


class ProductKnowledge(Base):
    """产品指标资产（供应商/产品）
    引用 canonical 产品，记录认证/应用案例
    """
    __tablename__ = "product_knowledges"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    product_name = Column(String, nullable=False)
    brand = Column(String)
    model = Column(String)
    technical_specs = Column(Text, comment="技术指标（JSON）")
    certification_info = Column(Text, comment="认证信息")
    application_cases = Column(Text, comment="应用案例（关联 BidCase）")
    human_approval_state = Column(String, default="PENDING")
    created_at = Column(DateTime, default=func.now())
