"""Tool Registry (Phase C-1) — manage registered MCP tools.

Responsible for:
- Registering new tools
- Querying tool definitions
- Enabling/disabling tools
- Tenant isolation (all queries filtered by tenant_id)
- Tool versioning + marketplace view (Phase C-5.1, D-09)
- Tool dependency graph: declare / remove / closure / topological
  order (Phase C-5.2, D-10)
"""
from __future__ import annotations

from typing import Dict, List, Optional
from sqlalchemy.orm import Session

from .models import MCPTool, MCPToolDependency, MCPToolVersion
from .tools import ToolDefinition, UnknownPermissionError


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
        permission_required: Optional[str] = None,
    ) -> MCPToolVersion:
        """Register a new immutable version row for a tool.

        Args:
            tool_name: Existing tool for current tenant
            version: Semantic version string, e.g. "1.1.0"
            changelog: What changed in this version
            permission_required: Optional version-level RBAC code. ``None``
                means "inherit the tool-level code" (explicit inheritance,
                not an unchecked path). Must reference an existing RBAC
                permission (Phase C-5.8, D-17).

        Returns:
            Created MCPToolVersion record

        Raises:
            ToolNotFoundError/ValueError: If tool not found or version
                already registered
            UnknownPermissionError: If ``permission_required`` does not
                reference an existing RBAC permission code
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

        version_permission = self._validate_permission_code(permission_required)

        row = MCPToolVersion(
            tenant_id=self._tenant_id,
            mcp_tool_id=tool.id,
            version=version,
            changelog=changelog,
            deprecated=False,
            permission_required=version_permission,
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

    # ------------------------------------------------------------------
    # Version-level permission (Phase C-5.8, D-17)
    # ------------------------------------------------------------------
    def _validate_permission_code(self, permission_required: Optional[str]) -> Optional[str]:
        """Return the normalized code, or raise for blank/unknown codes.

        Fail closed: an unknown code must never be registered — otherwise the
        version would be permanently denied at execution time while the
        registration looked successful (silent failure, D-17 scope ③).
        """
        if permission_required is None:
            return None
        if not isinstance(permission_required, str):
            raise UnknownPermissionError(
                "permission_required must be a string or null")
        code = permission_required.strip()
        if not code:
            raise UnknownPermissionError("permission_required must not be blank")
        from models import Permission  # local import: avoid module-load cycle

        exists = self._db.query(Permission.id).filter(
            Permission.code == code).first()
        if not exists:
            raise UnknownPermissionError(f"Unknown permission code: '{code}'")
        return code

    def effective_permission(
        self,
        tool: MCPTool,
        version: Optional[MCPToolVersion] = None,
    ) -> str:
        """Permission code that governs executing ``tool`` at ``version``.

        Version-level code wins; ``None`` explicitly inherits the tool-level
        code (which is ``NOT NULL`` in ``mcp_tools``, so the result is never
        empty — this is inheritance, not a "skip the check" path).
        """
        if version is not None and version.permission_required:
            return version.permission_required
        return tool.permission_required

    def resolve_effective_permission(
        self,
        tool_name: str,
        version: Optional[str] = None,
    ) -> Optional[str]:
        """Convenience: effective code by tool name (+ optional version label).

        ``version=None`` resolves the same latest non-deprecated row that the
        executor records on an execution (``_resolve_tool_version``), keeping
        "permission checked" and "version audited" on the same coordinate.
        Returns ``None`` if the tool is not registered for this tenant.
        """
        tool = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()
        if not tool:
            return None
        if version is None:
            row = self.get_latest_version(tool_name)
        else:
            row = self._db.query(MCPToolVersion).filter(
                MCPToolVersion.tenant_id == self._tenant_id,
                MCPToolVersion.mcp_tool_id == tool.id,
                MCPToolVersion.version == version,
            ).first()
            if row is None:
                return None
        return self.effective_permission(tool, row)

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
                # C-5.8 (D-17): code actually enforced at execution time for
                # the latest resolvable version (version-level wins).
                "effective_permission": self.effective_permission(tool, latest),
                "latest_version": latest.version if latest else None,
                "latest_version_permission": (
                    latest.permission_required if latest else None),
                "enabled": tool.enabled,
                "version_count": len(versions),
            })
        return marketplace

    # ------------------------------------------------------------------
    # Tool dependency graph (Phase C-5.2, D-10)
    # ------------------------------------------------------------------

    def _tool_row(self, tool_name: str) -> Optional[MCPTool]:
        """Registered tool row for current tenant (enabled or not)."""
        return self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name == tool_name,
        ).first()

    def _closure_ids(self, tool_id: int) -> set:
        """Transitive dependency closure of a tool id (tool ids).

        Walks ``mcp_tool_id -> depends_on_tool_id`` edges with a visited
        set, so a corrupted (cyclic) graph cannot loop forever — cycles
        are rejected at declaration time, this is defense in depth.
        """
        closure: set = set()
        frontier = [tool_id]
        while frontier:
            current = frontier.pop()
            edges = self._db.query(MCPToolDependency).filter(
                MCPToolDependency.tenant_id == self._tenant_id,
                MCPToolDependency.mcp_tool_id == current,
            ).all()
            for edge in edges:
                if edge.depends_on_tool_id not in closure:
                    closure.add(edge.depends_on_tool_id)
                    frontier.append(edge.depends_on_tool_id)
        return closure

    def get_dependency_closure(self, tool_name: str) -> List[str]:
        """Transitive dependency closure of a tool (tool names, sorted).

        Returns empty list if the tool is not registered for this tenant.
        """
        tool = self._tool_row(tool_name)
        if tool is None:
            return []
        closure_ids = self._closure_ids(tool.id)
        if not closure_ids:
            return []
        rows = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.id.in_(closure_ids),
        ).all()
        return sorted(r.tool_name for r in rows)

    def check_dependencies_available(self, tool_name: str) -> List[str]:
        """Unavailable tools inside the dependency closure (sorted names).

        A dependency is unavailable when it is no longer registered or is
        disabled. Empty list = every transitive dependency is available.
        Fail-closed consumers (the executor gate) treat any non-empty
        result as "tool not executable".
        """
        closure = self.get_dependency_closure(tool_name)
        if not closure:
            return []
        rows = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
            MCPTool.tool_name.in_(closure),
        ).all()
        by_name = {r.tool_name: r for r in rows}
        return sorted(
            name for name in closure
            if name not in by_name or not by_name[name].enabled
        )

    def list_dependencies(self, tool_name: str) -> List[MCPToolDependency]:
        """Direct dependency edges of a tool (as declared, insertion order).

        Returns empty list if the tool is not registered for this tenant.
        """
        tool = self._tool_row(tool_name)
        if tool is None:
            return []
        return self._db.query(MCPToolDependency).filter(
            MCPToolDependency.tenant_id == self._tenant_id,
            MCPToolDependency.mcp_tool_id == tool.id,
        ).order_by(MCPToolDependency.id.asc()).all()

    def add_dependency(self, tool_name: str, depends_on_name: str) -> MCPToolDependency:
        """Declare that ``tool_name`` depends on ``depends_on_name``.

        Fail-closed validation (all errors raise ValueError; the router
        maps them to 404/409):
        - both tools must be registered for the current tenant;
        - self-dependency rejected;
        - duplicate declaration rejected;
        - cycle rejected — adding the edge is refused when
          ``tool_name`` is already inside ``depends_on_name``'s closure
          (that path plus the new edge would close a loop).

        Returns:
            Created MCPToolDependency record
        """
        if tool_name == depends_on_name:
            raise ValueError(f"Tool '{tool_name}' cannot depend on itself")

        tool = self._tool_row(tool_name)
        if tool is None:
            raise ValueError(
                f"Tool '{tool_name}' not registered for tenant {self._tenant_id}")
        dep = self._tool_row(depends_on_name)
        if dep is None:
            raise ValueError(
                f"Tool '{depends_on_name}' not registered for tenant {self._tenant_id}")

        existing = self._db.query(MCPToolDependency).filter(
            MCPToolDependency.tenant_id == self._tenant_id,
            MCPToolDependency.mcp_tool_id == tool.id,
            MCPToolDependency.depends_on_tool_id == dep.id,
        ).first()
        if existing:
            raise ValueError(
                f"Dependency '{tool_name}' -> '{depends_on_name}' already declared")

        # Cycle prevention: dep already (transitively) depends on tool?
        if tool_name in self.get_dependency_closure(depends_on_name):
            raise ValueError(
                f"Circular dependency: '{tool_name}' -> '{depends_on_name}' "
                f"would close a cycle")

        row = MCPToolDependency(
            tenant_id=self._tenant_id,
            mcp_tool_id=tool.id,
            depends_on_tool_id=dep.id,
        )
        self._db.add(row)
        self._db.commit()
        self._db.refresh(row)
        return row

    def remove_dependency(self, tool_name: str, depends_on_name: str) -> bool:
        """Remove a declared dependency edge.

        Returns: True if an edge was deleted, False if not found
        """
        tool = self._tool_row(tool_name)
        dep = self._tool_row(depends_on_name)
        if tool is None or dep is None:
            return False
        edge = self._db.query(MCPToolDependency).filter(
            MCPToolDependency.tenant_id == self._tenant_id,
            MCPToolDependency.mcp_tool_id == tool.id,
            MCPToolDependency.depends_on_tool_id == dep.id,
        ).first()
        if edge is None:
            return False
        self._db.delete(edge)
        self._db.commit()
        return True

    def topological_order(self) -> List[str]:
        """Topological order of the tenant's tool graph (dependencies first).

        Deterministic: ties break by tool_name ascending. Includes
        disabled tools (the plan view reflects the declared graph).
        Raises:
            ValueError: If a cycle exists (defense in depth — declaration
                validation should already prevent cycles).
        """
        tools = self._db.query(MCPTool).filter(
            MCPTool.tenant_id == self._tenant_id,
        ).order_by(MCPTool.tool_name.asc()).all()
        id_to_name = {t.id: t.tool_name for t in tools}

        # in_degree[tool] = number of unmet dependencies
        in_degree: Dict[str, int] = {t.tool_name: 0 for t in tools}
        # dependents[dep] = tools that depend on dep
        dependents: Dict[str, List[str]] = {t.tool_name: [] for t in tools}
        edges = self._db.query(MCPToolDependency).filter(
            MCPToolDependency.tenant_id == self._tenant_id,
        ).all()
        for edge in edges:
            tool_name = id_to_name.get(edge.mcp_tool_id)
            dep_name = id_to_name.get(edge.depends_on_tool_id)
            if tool_name is None or dep_name is None:
                continue  # orphaned edge (should not happen: FK CASCADE)
            in_degree[tool_name] += 1
            dependents[dep_name].append(tool_name)

        ready = sorted(name for name, deg in in_degree.items() if deg == 0)
        order: List[str] = []
        while ready:
            name = ready.pop(0)
            order.append(name)
            newly_ready = []
            for dependent in dependents[name]:
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    newly_ready.append(dependent)
            if newly_ready:
                ready = sorted(ready + newly_ready)

        if len(order) != len(tools):
            raise ValueError("Circular dependency detected in tool graph")
        return order
