"""Context Intelligence Database Models (Phase C-3) — context snapshot and related tables.

Strictly follows all security rules:
- All tables contain tenant_id (Tenant Isolation)
- All foreign keys reference existing tables
- All queries must enforce Tenant Resolver
- No sensitive data stored (only references/summaries)
"""
from __future__ import annotations

import datetime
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
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    
    # Snapshot identification
    snapshot_id = Column(String(100), nullable=False)  # Unique snapshot ID
    execution_id = Column(String(100), nullable=False)  # Reference to AgentTask.request_id
    
    # Source versions (metadata for traceability)
    # W2-B03 P0 修复：原为 `source_versions = JSON,`（裸类型对象 + 拖尾逗号
    # 构成 tuple，根本不是列）→ ORM 静默丢失该字段，与迁移 900001 建出的
    # source_versions 列漂移，snapshot.py 的写入也随之丢失。
    source_versions = Column(JSON, nullable=True)  # { "project": "1.2.0", "tender": "1.3.1", "score": "2.1.0" }
    context_hash = Column(String(40), nullable=True)  # SHA-1 hash of context for integrity verification
    
    # Status control
    is_complete = Column(Boolean, default=True)
    is_archived = Column(Boolean, default=False)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    
    # Relationships
    tenant = relationship("Tenant", backref="context_snapshots")
    project = relationship("Project", backref="context_snapshots")
