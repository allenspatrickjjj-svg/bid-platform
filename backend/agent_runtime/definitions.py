"""Agent Definition Manager (Phase C-2) — manage Agent configurations.

Responsible for:
- CRUD operations for Agent definitions
- Tenant isolation enforcement
- Status management (active/inactive)
- Capability validation
"""
from __future__ import annotations

from typing import List, Optional, Dict
from sqlalchemy.orm import Session

from .models import AgentDefinition


class AgentDefinitionManager:
    """Agent Definition Manager — manage Agent configurations.
    
    All methods enforce tenant isolation.
    """
    
    def __init__(self, db: Session, tenant_id: int):
        self._db = db
        self._tenant_id = tenant_id
    
    def create_definition(
        self,
        name: str,
        display_name: str,
        description: str,
        capabilities: List[str],
        config: Optional[Dict] = None,
        enabled: bool = True,
    ) -> AgentDefinition:
        """Create a new Agent definition for current tenant.
        
        Args:
            name: Unique Agent identifier
            display_name: Human-readable name
            description: Agent purpose and behavior
            capabilities: List of capabilities (e.g., ["analysis", "scoring"])
            config: Optional runtime configuration
            enabled: Whether Agent is available for execution
        
        Returns:
            Created AgentDefinition record
        
        Raises:
            ValueError: If Agent name already exists for this tenant
        """
        # Check for duplicate Agent name
        existing = self._db.query(AgentDefinition).filter(
            AgentDefinition.tenant_id == self._tenant_id,
            AgentDefinition.name == name,
        ).first()
        if existing:
            raise ValueError(f"Agent definition '{name}' already exists for tenant {self._tenant_id}")
        
        agent = AgentDefinition(
            tenant_id=self._tenant_id,
            name=name,
            display_name=display_name,
            description=description,
            capabilities=capabilities,
            config=config or {},
            enabled=enabled,
            status="active" if enabled else "inactive",
        )
        self._db.add(agent)
        self._db.commit()
        self._db.refresh(agent)
        return agent
    
    def get_definition(self, agent_id: int) -> Optional[AgentDefinition]:
        """Get an Agent definition by ID for current tenant.
        
        Returns None if not found or disabled.
        """
        return self._db.query(AgentDefinition).filter(
            AgentDefinition.tenant_id == self._tenant_id,
            AgentDefinition.id == agent_id,
            AgentDefinition.enabled == True,
        ).first()
    
    def get_definition_by_name(self, name: str) -> Optional[AgentDefinition]:
        """Get an Agent definition by name for current tenant.
        
        Returns None if not found or disabled.
        """
        return self._db.query(AgentDefinition).filter(
            AgentDefinition.tenant_id == self._tenant_id,
            AgentDefinition.name == name,
            AgentDefinition.enabled == True,
        ).first()
    
    def list_definitions(self, include_disabled: bool = False) -> List[AgentDefinition]:
        """List all Agent definitions for current tenant.
        
        Args:
            include_disabled: Whether to include disabled Agents
        
        Returns:
            List of AgentDefinition records
        """
        query = self._db.query(AgentDefinition).filter(
            AgentDefinition.tenant_id == self._tenant_id,
        )
        if not include_disabled:
            query = query.filter(AgentDefinition.enabled == True)
        return query.all()
    
    def update_definition(
        self,
        agent_id: int,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
        config: Optional[Dict] = None,
        enabled: Optional[bool] = None,
    ) -> Optional[AgentDefinition]:
        """Update an Agent definition.
        
        Args:
            agent_id: Agent ID to update
            display_name: New display name
            description: New description
            capabilities: New capabilities list
            config: New configuration
            enabled: New enabled status
        
        Returns:
            Updated AgentDefinition, None if not found
        """
        agent = self.get_definition(agent_id)
        if not agent:
            return None
        
        if display_name is not None:
            agent.display_name = display_name
        if description is not None:
            agent.description = description
        if capabilities is not None:
            agent.capabilities = capabilities
        if config is not None:
            agent.config = config
        if enabled is not None:
            agent.enabled = enabled
            agent.status = "active" if enabled else "inactive"
        
        self._db.commit()
        self._db.refresh(agent)
        return agent
    
    def delete_definition(self, agent_id: int) -> bool:
        """Delete an Agent definition (soft delete: mark as disabled).
        
        Args:
            agent_id: Agent ID to delete
        
        Returns:
            True if deleted, False if not found
        """
        agent = self.get_definition(agent_id)
        if not agent:
            return False
        agent.enabled = False
        agent.status = "deleted"
        self._db.commit()
        return True
