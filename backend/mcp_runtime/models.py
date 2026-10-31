"""MCP Runtime Database Models (Phase C-1 / C-5.2).

Defines the database schema for MCP tools, executions, and the
tool dependency graph (C-5.2, D-10), strictly adhering to security
constraints:
- All tables have tenant_id for isolation
- Foreign key to tenants table
- Required audit fields (created_at, updated_at)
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


class MCPTool(Base):
    """MCP Tool Definition (Phase C-1).
    
    Stores registered tool metadata, parameters, and permissions.
    Strictly tenant-isolated, no sensitive credential storage.
    """
    __tablename__ = "mcp_tools"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tool_name", name="uq_mcp_tool_tenant_name"),
        Index("ix_mcp_tool_tenant", "tenant_id"),
        Index("ix_mcp_tool_name", "tool_name"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    
    # Tool identity
    tool_name = Column(String(100), nullable=False)  # e.g., "get_task_package"
    display_name = Column(String(200))  # Human-readable name
    description = Column(Text)  # What this tool does
    
    # Tool definition
    # W2-B03 P0 修复：原为 `parameters = JSON,`（裸类型 + 拖尾逗号，非列）
    # → registry.py 构造 MCPTool(parameters=...) 时静默丢弃 JSON schema。
    parameters = Column(JSON, nullable=True)  # JSON schema for input validation
    permission_required = Column(String(100), nullable=False)  # RBAC permission: "tender.read" etc.
    enabled = Column(Boolean, default=True)
    
    # Audit fields
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    
    # Relationships
    tenant = relationship("Tenant", backref="mcp_tools")


class MCPToolVersion(Base):
    """MCP Tool Version Record (Phase C-5.1, D-09).

    Semantic version history for registered tools. A tool keeps its
    identity in ``mcp_tools``; every definition change produces a new
    immutable version row here. Existing tools were backfilled with the
    ``1.0.0`` baseline by migration 143001. Strictly tenant-isolated.
    """
    __tablename__ = "mcp_tool_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "mcp_tool_id", "version",
                         name="uq_mcp_tool_version_tenant_tool_version"),
        Index("ix_mcp_tool_version_tenant", "tenant_id"),
        Index("ix_mcp_tool_version_tool", "mcp_tool_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    mcp_tool_id = Column(Integer, ForeignKey("mcp_tools.id"), nullable=False)

    version = Column(String(50), nullable=False)  # e.g. "1.0.0" / "1.1.0"
    changelog = Column(Text)  # What changed in this version
    deprecated = Column(Boolean, default=False)  # Excluded from latest-version resolution; flagged in marketplace
    # C-5.8 (D-17): version-level permission. NULL = inherit the tool-level
    # `mcp_tools.permission_required` (explicit inheritance, never "no check").
    permission_required = Column(String(100), nullable=True)

    # Audit fields
    created_at = Column(DateTime, default=utcnow)

    # Relationships
    tenant = relationship("Tenant", backref="mcp_tool_versions")
    tool = relationship("MCPTool", backref="versions")


class MCPToolDependency(Base):
    """MCP Tool Dependency Edge (Phase C-5.2, D-10).

    One row per declared edge "tool depends on another tool" (both in the
    same tenant). Edges are declared before execution; the executor gates
    execution on the transitive closure of these edges (a tool is not
    executable while any tool it transitively depends on is missing or
    disabled). Cycles are rejected at declaration time (fail closed), so
    the persisted graph is always a DAG. Strictly tenant-isolated.
    """
    __tablename__ = "mcp_tool_dependencies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "mcp_tool_id", "depends_on_tool_id",
                         name="uq_mcp_tool_dep_tenant_pair"),
        Index("ix_mcp_tool_dep_tenant", "tenant_id"),
        Index("ix_mcp_tool_dep_tool", "mcp_tool_id"),
        Index("ix_mcp_tool_dep_depends_on", "depends_on_tool_id"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    mcp_tool_id = Column(Integer, ForeignKey("mcp_tools.id"), nullable=False)
    depends_on_tool_id = Column(Integer, ForeignKey("mcp_tools.id"), nullable=False)

    # Audit fields
    created_at = Column(DateTime, default=utcnow)

    # Relationships
    tenant = relationship("Tenant", backref="mcp_tool_dependencies")
    tool = relationship("MCPTool", foreign_keys=[mcp_tool_id],
                        backref="dependencies")
    depends_on_tool = relationship("MCPTool", foreign_keys=[depends_on_tool_id],
                                   backref="dependents")


class MCPExecution(Base):
    """MCP Tool Execution Record (Phase C-1).
    
    Logs all tool executions for audit, idempotency, and debugging.
    Strictly tenant-isolated, no sensitive data stored.
    """
    __tablename__ = "mcp_executions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "execution_id", name="uq_mcp_execution_tenant_exec"),
        Index("ix_mcp_execution_tenant", "tenant_id"),
        Index("ix_mcp_execution_tool", "tool_name"),
        Index("ix_mcp_execution_status", "status"),
        Index("ix_mcp_execution_created", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    
    # Idempotency: unique execution ID per request
    execution_id = Column(String(100), nullable=False)
    
    # Tool being executed
    tool_name = Column(String(100), nullable=False)
    
    # Execution lifecycle status
    status = Column(String(20), nullable=False)  # running / success / failed
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    duration_ms = Column(Integer)  # Execution time in milliseconds
    
    # Error tracking (only on failure)
    error_code = Column(String(50))
    error_message = Column(Text)
    
    # Result summary (safe for logging, no sensitive data)
    result_summary = Column(Text)
    
    # C-5.1 audit extensions (D-09: additive columns replacing the
    # contradictory parallel mcp_execution_audit table; nullable so
    # pre-C-5.1 execution rows keep working untouched)
    tool_version = Column(String(50))  # Tool version at execution time
    token_count = Column(Integer)  # Tokens consumed (when applicable)
    success = Column(Boolean)  # True/False; NULL for legacy rows

    # Audit fields
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    
    # Relationships
    tenant = relationship("Tenant", backref="mcp_executions")
