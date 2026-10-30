"""Tool Registry (Phase C-1) — manage registered MCP tools.

Responsible for:
- Registering new tools
- Querying tool definitions
- Enabling/disabling tools
- Tenant isolation (all queries filtered by tenant_id)
- Tool versioning + marketplace view (Phase C-5.1, D-09)
"""
from __future__ import annotations

from typing import Dict, List, Optional
from sqlalchemy.orm import Session

from .models import MCPTool, MCPToolVersion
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
    
    def tool_exists(self, tool_name: str) -> bool:
        """Whether a tool is registered for current tenant (enabled or not).

        Version/audit surfaces must resolve disabled tools too: their
        version history stays readable and deprecatable.
        """
        return self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first() is not None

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

    # ------------------------------------------------------------------
    # Tool versioning (Phase C-5.1, D-09)
    # ------------------------------------------------------------------

    def register_version(
        self,
        tool_name: str,
        version: str,
        changelog: str = "",
    ) -> MCPToolVersion:
        """Register a new immutable version row for a tool.

        Args:
            tool_name: Existing tool for current tenant
            version: Semantic version string, e.g. "1.1.0"
            changelog: What changed in this version

        Returns:
            Created MCPToolVersion record

        Raises:
            ValueError: If tool not found or version already registered
        """
        tool = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if not tool:
            raise ValueError(
                f"Tool '{tool_name}' not registered for tenant {self._tenant_id}")

        existing = self._db.query(MCPToolVersion).filter(
            MCPToolVersion.tenant_id == self._tenant_id,
            MCPToolVersion.mcp_tool_id == tool.id,
            MCPToolVersion.version == version,
        ).first()
        if existing:
            raise ValueError(
                f"Version '{version}' already registered for tool '{tool_name}'")

        row = MCPToolVersion(
            tenant_id=self._tenant_id,
            mcp_tool_id=tool.id,
            version=version,
            changelog=changelog,
            deprecated=False,
        )
        self._db.add(row)
        self._db.commit()
        self._db.refresh(row)
        return row

    def list_versions(self, tool_name: str) -> List[MCPToolVersion]:
        """List all versions of a tool (newest first).

        Returns empty list if tool not found.
        """
        tool = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if not tool:
            return []
        return self._db.query(MCPToolVersion).filter(
            MCPToolVersion.tenant_id == self._tenant_id,
            MCPToolVersion.mcp_tool_id == tool.id,
        ).order_by(MCPToolVersion.id.desc()).all()

    def get_latest_version(
        self,
        tool_name: str,
        include_deprecated: bool = False,
    ) -> Optional[MCPToolVersion]:
        """Newest version of a tool (deprecated excluded by default).

        Returns None if tool not found or has no resolvable version row.
        """
        tool = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if not tool:
            return None
        query = self._db.query(MCPToolVersion).filter(
            MCPToolVersion.tenant_id == self._tenant_id,
            MCPToolVersion.mcp_tool_id == tool.id,
        )
        if not include_deprecated:
            query = query.filter(MCPToolVersion.deprecated == False)  # noqa: E712
        return query.order_by(MCPToolVersion.id.desc()).first()

    def deprecate_version(self, tool_name: str, version: str) -> Optional[MCPToolVersion]:
        """Mark a version as deprecated.

        Returns: Updated version row, None if tool/version not found
        """
        tool = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if not tool:
            return None
        row = self._db.query(MCPToolVersion).filter(
            MCPToolVersion.tenant_id == self._tenant_id,
            MCPToolVersion.mcp_tool_id == tool.id,
            MCPToolVersion.version == version,
        ).first()
        if not row:
            return None
        row.deprecated = True
        self._db.commit()
        self._db.refresh(row)
        return row

    def list_marketplace(self) -> List[Dict]:
        """Marketplace discovery view for current tenant.

        One entry per registered tool (including disabled ones, flagged)
        with its latest resolvable version and total version count.
        Tenant-isolated: never returns other tenants' tools.
        """
        tools = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
        ).order_by(MCPTool.tool_name.asc()).all()

        marketplace: List[Dict] = []
        for tool in tools:
            versions = self._db.query(MCPToolVersion).filter(
                MCPToolVersion.tenant_id == self._tenant_id,
                MCPToolVersion.mcp_tool_id == tool.id,
            ).order_by(MCPToolVersion.id.desc()).all()
            latest = next((v for v in versions if not v.deprecated), None)
            marketplace.append({
                "tool_name": tool.tool_name,
                "display_name": tool.display_name,
                "description": tool.description,
                "permission_required": tool.permission_required,
                "enabled": tool.enabled,
                "latest_version": latest.version if latest else None,
                "version_count": len(versions),
            })
        return marketplace
