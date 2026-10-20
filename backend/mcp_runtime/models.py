"""MCP Runtime Database Models (Phase C-1).

Defines the database schema for MCP tools and executions,
strictly adhering to security constraints:
- All tables have tenant_id for isolation
- Foreign key to tenants table
- Required audit fields (created_at, updated_at)
"""
from __future__ import annotations

import datetime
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
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    
    # Relationships
    tenant = relationship("Tenant", backref="mcp_tools")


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
    
    # Audit fields
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    
    # Relationships
    tenant = relationship("Tenant", backref="mcp_executions")
