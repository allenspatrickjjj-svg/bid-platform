"""Agent Runtime Database Models (Phase C-2).

定义 Agent 执行生命周期相关数据库模型：
- AgentDefinition: 智能体配置
- AgentTask: Agent 执行任务
- AgentExecutionStep: 任务执行步骤

安全约束：
- 所有表必须包含 tenant_id，强制隔离
- 必须关联 tenants.id 外键
- 必须创建索引
- 必须包含 created_at/updated_at 审计时间戳
"""
from __future__ import annotations

from time_utils import utcnow
from typing import Optional
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    Boolean,
    DateTime,
    ForeignKey,
    JSON,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from database import Base


class AgentDefinition(Base):
    """Agent 定义（Phase C-2） — 智能体配置与元数据。
    
    支持不同类型的 Agent：投标分析、评分、方案生成等。
    严格 Tenant 隔离，无法跨租户访问。
    """
    __tablename__ = "agent_definitions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_agent_def_tenant_name"),
        Index("ix_agent_def_tenant", "tenant_id"),
        Index("ix_agent_def_status", "status"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    
    # Agent 基本信息
    name = Column(String(100), nullable=False)
    display_name = Column(String(200))
    description = Column(Text)
    
    # Agent 配置
    # W2-B03 P0 修复：原为 `capabilities = JSON()` / `config = JSON()`
    # （裸类型调用，非 Column）→ ORM 不建列，definitions.py 的写入与
    # planner.py 的读取静默失效，且与迁移 800001 已建列漂移。
    capabilities = Column(JSON, nullable=True)  # 支持的能力列表，如 ["analysis", "scoring", "solution"]
    config = Column(JSON, nullable=True)  # Agent 运行时配置（工具选择、超时、重试等）
    
    # 状态控制
    status = Column(String(20), nullable=False, default="active")  # active / inactive
    enabled = Column(Boolean, default=True)
    
    # 审计字段
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    
    # Relationships
    tenant = relationship("Tenant", backref="agent_definitions")


class AgentTask(Base):
    """Agent 执行任务（Phase C-2） — Agent 运行时任务记录。
    
    记录 Agent 执行的完整生命周期，支持幂等执行。
    严格 Tenant 隔离，无法跨租户访问。
    """
    __tablename__ = "agent_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "request_id", name="uq_agent_task_tenant_request"),
        Index("ix_agent_task_tenant", "tenant_id"),
        Index("ix_agent_task_agent", "agent_id"),
        Index("ix_agent_task_status", "status"),
        Index("ix_agent_task_created", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agent_definitions.id"), nullable=False)
    
    # 任务关联（项目/招标）
    # agent-execution canonicalization：project_id 实存 canonical biz_project id
    # （canonical 租户只存在 biz_projects 行，legacy projects 无行），故 FK 靶
    # 改指 biz_projects.id，与平台 canonical 收敛范式（ProjectMember / Tender /
    # context_cache / agent_context_snapshots 一致）。legacy 语义见 docs 裁决 D-15+。
    project_id = Column(Integer, ForeignKey("biz_projects.id"))
    tender_id = Column(Integer, ForeignKey("tenders.id"))
    
    # 幂等支持：外部请求唯一标识，用于避免重复执行
    # 与迁移 800001 对齐：PG 侧为 NOT NULL（真实 DB 强制），ORM 缺失声明属漂移，
    # 补齐 nullable=False 以让 SQLite 同样在 flush 期强制（避免测试假绿）。
    request_id = Column(String(100), nullable=False)
    
    # 执行状态（生命周期）
    status = Column(String(30), nullable=False, default="CREATED")
    # 状态：CREATED → PLANNING → RUNNING → WAITING_HUMAN → COMPLETED / FAILED
    
    # 上下文与结果
    input_context_hash = Column(String(64))  # 输入上下文 SHA-256 摘要
    output_summary = Column(Text)  # 结果摘要（安全格式，无敏感数据）
    
    # 时间统计
    created_at = Column(DateTime, default=utcnow)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    duration_ms = Column(Integer)  # 执行耗时（毫秒）
    
    # 错误信息（仅失败时）
    error_code = Column(String(50))
    error_message = Column(Text)
    
    # Relationships
    tenant = relationship("Tenant", backref="agent_tasks")
    agent = relationship("AgentDefinition", backref="tasks")
    steps = relationship("AgentExecutionStep", back_populates="task")


class AgentExecutionStep(Base):
    """Agent 执行步骤（Phase C-2） — 任务的单个执行步骤。
    
    记录 Agent 执行的每个步骤（规划、Tool 调用、聚合），支持审计与重试。
    """
    __tablename__ = "agent_execution_steps"
    __table_args__ = (
        Index("ix_agent_step_task", "task_id"),
        Index("ix_agent_step_type", "step_type"),
        Index("ix_agent_step_status", "status"),
        Index("ix_agent_step_created", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("agent_tasks.id", ondelete="CASCADE"), nullable=False)
    
    # 步骤类型
    step_type = Column(String(30), nullable=False)  # planning / tool / aggregation / human_gate
    
    # Tool 信息（仅 tool 类型步骤）
    tool_name = Column(String(100))
    
    # 执行状态
    status = Column(String(20), nullable=False, default="created")  # created / running / completed / failed
    
    # 步骤输入与结果
    input_params = Column(JSON)  # 步骤输入参数
    result_summary = Column(Text)  # 步骤结果摘要
    result_metadata = Column(JSON)  # 额外结果元数据
    
    # 时间统计
    created_at = Column(DateTime, default=utcnow)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    duration_ms = Column(Integer)
    
    # 错误信息（仅失败时）
    error_code = Column(String(50))
    error_message = Column(Text)
    
    # Relationships
    task = relationship("AgentTask", back_populates="steps")
