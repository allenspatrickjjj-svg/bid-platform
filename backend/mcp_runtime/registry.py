"""Tool Registry (Phase C-1) — manage registered MCP tools.

Responsible for:
- Registering new tools
- Querying tool definitions
- Enabling/disabling tools
- Tenant isolation (all queries filtered by tenant_id)
"""
from __future__ import annotations

from typing import Dict, List, Optional
from sqlalchemy.orm import Session

from .models import MCPTool
from .tools import ToolDefinition


class ToolRegistry:
    """Tool Registry — MCP tool management.
    
    All methods enforce tenant isolation.
    """
    
    def __init__(self, db: Session, tenant_id: int):
        self._db = db
        self._tenant_id = tenant_id
    
    def register_tool(
        self,
        tool_name: str,
        display_name: str,
        description: str,
        parameters: dict,
        permission_required: str,
        enabled: bool = True,
    ) -> MCPTool:
        """Register a new tool for the current tenant.
        
        Args:
            tool_name: Unique tool identifier
            display_name: Human-readable name
            description: Tool purpose
            parameters: JSON schema for input validation
            permission_required: RBAC permission needed
            enabled: Whether tool is available for use
        
        Returns:
            Created MCPTool record
        
        Raises:
            ValueError: If tool already exists for this tenant
        """
        # Check if tool already exists
        existing = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if existing:
            raise ValueError(f"Tool '{tool_name}' already registered for tenant {self._tenant_id}")
        
        tool = MCPTool(
            tenant_id=self._tenant_id,
            tool_name=tool_name,
            display_name=display_name,
            description=description,
            parameters=parameters,
            permission_required=permission_required,
            enabled=enabled,
        )
        self._db.add(tool)
        self._db.commit()
        self._db.refresh(tool)
        return tool
    
    def get_tool(self, tool_name: str) -> Optional[MCPTool]:
        """Get a tool by name for current tenant.
        
        Returns None if tool not found or disabled.
        """
        return self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
            MCPTool.enabled == True,
        ).first()
    
    def list_tools(self, include_disabled: bool = False) -> List[MCPTool]:
        """List all tools for current tenant.
        
        Args:
            include_disabled: Whether to include disabled tools
        
        Returns:
            List of MCPTool records
        """
        query = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
        )
        if not include_disabled:
            query = query.filter(MCPTool.enabled == True)
        return query.all()
    
    def enable_tool(self, tool_name: str) -> Optional[MCPTool]:
        """Enable a tool for current tenant.
        
        Returns: Updated tool record, None if not found
        """
        tool = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if not tool:
            return None
        tool.enabled = True
        self._db.commit()
        self._db.refresh(tool)
        return tool
    
    def disable_tool(self, tool_name: str) -> Optional[MCPTool]:
        """Disable a tool for current tenant.
        
        Returns: Updated tool record, None if not found
        """
        tool = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if not tool:
            return None
        tool.enabled = False
        self._db.commit()
        self._db.refresh(tool)
        return tool
    
    def unregister_tool(self, tool_name: str) -> bool:
        """Unregister a tool from current tenant.
        
        Returns: True if deleted, False if not found
        """
        tool = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if not tool:
            return False
        self._db.delete(tool)
        self._db.commit()
        return True
