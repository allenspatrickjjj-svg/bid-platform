"""Context Intelligence Database Models (Phase C-3) — context snapshot and related tables.

Strictly follows all security rules:
- All tables contain tenant_id (Tenant Isolation)
- All foreign keys reference existing tables
- All queries must enforce Tenant Resolver
- No sensitive data stored (only references/summaries)
"""
from __future__ import annotations

from time_utils import utcnow
from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    ForeignKey,
    JSON,
    Boolean,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from database import Base


class AgentContextSnapshot(Base):
    """Agent Context Snapshot — records Agent execution context for audit and explainability.
    
    Strict Tenant Isolation: all operations must filter by tenant_id.
    Immutable after creation: only status can be updated (not core data).
    """
    __tablename__ = "agent_context_snapshots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "snapshot_id", name="uq_context_snapshot_tenant_id"),
        Index("ix_context_snapshot_tenant", "tenant_id"),
        Index("ix_context_snapshot_project", "project_id"),
        Index("ix_context_snapshot_execution", "execution_id"),
        Index("ix_context_snapshot_created", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    # D-15 裁决：project_id FK 靶由 legacy `projects.id` 改指 canonical
    # `biz_projects.id`——canonical 租户（生产默认 tenant 3）只存在
    # biz_projects 行，legacy projects 无行，原 FK 在生产写路径不可达。
    # 与平台 canonical 收敛范式（ProjectMember/ Tender 等已用 biz_projects.id）一致。
    project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=False)
    
    # Snapshot identification
    snapshot_id = Column(String(100), nullable=False)  # Unique snapshot ID
    execution_id = Column(String(100), nullable=False)  # Reference to AgentTask.request_id
    
    # Source versions (metadata for traceability)
    # W2-B03 P0 修复：原为 `source_versions = JSON,`（裸类型对象 + 拖尾逗号
    # 构成 tuple，根本不是列）→ ORM 静默丢失该字段，与迁移 900001 建出的
    # source_versions 列漂移，snapshot.py 的写入也随之丢失。
    source_versions = Column(JSON, nullable=True)  # { "project": "1.2.0", "tender": "1.3.1", "score": "2.1.0" }
    context_hash = Column(String(40), nullable=True)  # SHA-1 hash of context for integrity verification

    # Snapshot Versioning（D-14 scope ④，迁移 144003，additive 加列）：
    # version = 版本号（存量行 NULL，服务层按缺省 1 处理）；previous_hash =
    # 前一版本 context_hash（版本链追溯坐标，首版本 NULL）。
    version = Column(Integer, nullable=True)
    previous_hash = Column(String(40), nullable=True)

    # Status control
    is_complete = Column(Boolean, default=True)
    is_archived = Column(Boolean, default=False)
    
    # Timestamps
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    
    # Relationships
    tenant = relationship("Tenant", backref="context_snapshots")
    project = relationship("BizProject", backref="context_snapshots")


class ContextCache(Base):
    """Context Cache — project context resolution cache（D-14 scope ②③）。

    Wave2 C-5.6：C5 计划 §3.4「Cache frequently accessed context」落地。
    语义契约：

    - **键唯一性**：``UNIQUE(tenant_id, project_id, context_hash)``——同一
      租户同一项目同一 context_hash 的解析结果只存一份（put 走 upsert
      语义：同键刷新，禁重复行）；
    - **过期 = 读时过滤**（诚实空态）：``expires_at`` 到期即视为不存在，
      **不引入定时 purge**（D-14 scope ③）——清理走显式
      ``invalidate_project`` 或后续单独授权；
    - **tenant 强制**：服务层构造注入 tenant_id（镜像
      ContextSnapshotManager），禁调用方传租户参数；
    - **无敏感数据**：只存解析后的 context 包（references/summaries）。
    """
    __tablename__ = "context_cache"
    __table_args__ = (
        UniqueConstraint("tenant_id", "project_id", "context_hash",
                         name="uq_context_cache_tenant_project_hash"),
        Index("ix_context_cache_tenant", "tenant_id"),
        Index("ix_context_cache_project", "project_id"),
        Index("ix_context_cache_expires", "expires_at"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    # D-15 裁决：FK 靶同 AgentContextSnapshot，由 legacy `projects.id` 改指
    # canonical `biz_projects.id`（见上方同模块注释）。
    project_id = Column(Integer, ForeignKey("biz_projects.id"), nullable=False)

    context_hash = Column(String(40), nullable=False)  # SHA-1 hash of resolved context
    cached_data = Column(JSON, nullable=True)  # Resolved context package (safe, filtered)

    created_at = Column(DateTime, default=utcnow)
    expires_at = Column(DateTime, nullable=True)  # NULL = 不过期（读时过滤的诚实空态）

    # Relationships
    tenant = relationship("Tenant", backref="context_cache_entries")
    project = relationship("BizProject", backref="context_cache_entries")
