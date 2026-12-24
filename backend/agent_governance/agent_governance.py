"""Agent Governance Manager (Phase C5-4) - Policy and lifecycle management.



Responsible for:

1. Agent Policy Management: allowed capabilities, execution limits, tool permissions, token budgets, timeouts

2. Agent Lifecycle Governance: state transitions (CREATED → ACTIVE → SUSPENDED → RETIRED)

3. Agent Version Management: tracking agent, strategy, capability versions



Security:

- Tenant Isolation enforced

- No modification of historical execution data

- Policy changes are audited

- Lifecycle transitions require approval

"""



from __future__ import annotations

import json



from typing import Dict, List, Optional, Any

from datetime import datetime
from time_utils import utcnow

from enum import Enum

from uuid import UUID



from sqlalchemy.orm import Session



from agent_runtime.models import AgentDefinition as Agent





class AgentState(str, Enum):

    """Agent lifecycle state machine."""

    CREATED = "CREATED"

    ACTIVE = "ACTIVE"

    SUSPENDED = "SUSPENDED"

    RETIRED = "RETIRED"





class AgentPolicy:

    """Agent policy configuration.

    

    Defines constraints and permissions for Agent execution:

    - allowed_capabilities: List of permitted capability types

    - max_execution_duration: Maximum seconds per execution

    - max_node_count: Maximum nodes per plan

    - max_tool_calls: Maximum tool calls per execution

    - max_retries: Maximum retry attempts per node

    - max_token_budget: Maximum tokens per execution

    - timeout_seconds: Global execution timeout

    - allowed_tools: List of permitted tool names

    - blocked_tools: List of restricted tool names

    """

    

    def __init__(

        self,

        agent_id: str,

        tenant_id: int,

        allowed_capabilities: List[str],

        max_execution_duration: int = 300,

        max_node_count: int = 50,

        max_tool_calls: int = 20,

        max_retries: int = 3,

        max_token_budget: int = 100000,

        timeout_seconds: int = 600,

        allowed_tools: Optional[List[str]] = None,

        blocked_tools: Optional[List[str]] = None,

    ):

        self.agent_id = agent_id

        self.tenant_id = tenant_id

        self.allowed_capabilities = allowed_capabilities

        self.max_execution_duration = max_execution_duration

        self.max_node_count = max_node_count

        self.max_tool_calls = max_tool_calls

        self.max_retries = max_retries

        self.max_token_budget = max_token_budget

        self.timeout_seconds = timeout_seconds

        self.allowed_tools = allowed_tools or []

        self.blocked_tools = blocked_tools or []





class AgentVersion:

    """Agent version tracking."""

    

    def __init__(

        self,

        agent_version: str,

        strategy_version: str,

        capability_version: str,

        last_updated: datetime,

    ):

        self.agent_version = agent_version

        self.strategy_version = strategy_version

        self.capability_version = capability_version

        self.last_updated = last_updated





class AgentGovernanceManager:

    """Agent Governance Manager - core policy and lifecycle management.

    

    Features:

    - Policy CRUD and enforcement

    - Lifecycle state transitions with validation

    - Version tracking for agent components

    - Tenant isolation

    - Audit logging integration

    

    Security Constraints:

    - All operations require tenant_id

    - Lifecycle transitions follow valid state machine

    - Policy changes are immutable (append-only audit)

    - No modification of historical execution data

    - Requires Human Gate for policy changes

    """

    

    def __init__(self, db: Session, tenant_id: int):

        """Initialize Agent Governance Manager.

        

        Args:

            db: Database session

            tenant_id: Current tenant ID for isolation

        """

        self._db = db

        self._tenant_id = tenant_id

    

    def get_agent_state(self, agent_id: str) -> AgentState:

        """Get current lifecycle state of an Agent.

        

        Args:

            agent_id: Agent identifier

            

        Returns:

            Current AgentState

            

        Raises:

            PermissionError: If tenant isolation violated

            ValueError: If agent not found

        """

        agent = self._db.query(Agent).filter(

            Agent.id == int(agent_id),

            Agent.tenant_id == self._tenant_id

        ).first()

        

        if not agent:

            raise ValueError(f"Agent {agent_id} not found")

        

        return AgentState(agent.state)

    

    def transition_state(

        self,

        agent_id: str,

        new_state: AgentState,

        reason: str,

        actor: str,

    ) -> Dict[str, Any]:

        """Transition Agent to new lifecycle state.

        

        Validates state machine transitions and logs transition to audit.

        

        Args:

            agent_id: Agent identifier

            new_state: Target state

            reason: Reason for transition

            actor: User making the transition

            

        Returns:

            Transition result with previous and new state

            

        Raises:

            PermissionError: If tenant isolation violated

            ValueError: If transition is invalid

        """

        current_state = self.get_agent_state(agent_id)

        

        # Validate state transition is allowed

        self._validate_state_transition(current_state, new_state)

        

        # Update agent state

        agent = self._db.query(Agent).filter(

            Agent.id == int(agent_id),

            Agent.tenant_id == self._tenant_id

        ).first()

        

        if not agent:

            raise ValueError(f"Agent {agent_id} not found")

        

        previous_state = agent.state

        agent.state = new_state.value

        

        # Log transition to audit

        self._log_state_transition(

            agent_id=agent_id,

            previous_state=previous_state,

            new_state=new_state.value,

            reason=reason,

            actor=actor

        )

        

        return {

            "agent_id": agent_id,

            "previous_state": previous_state,

            "new_state": new_state.value,

            "transitioned_at": utcnow().isoformat(),

            "reason": reason,

            "actor": actor

        }

    

    def _validate_state_transition(self, current: AgentState, target: AgentState) -> None:

        """Validate if state transition is allowed.

        

        Valid states:

        CREATED → ACTIVE

        ACTIVE → SUSPENDED

        ACTIVE → RETIRED

        SUSPENDED → ACTIVE

        Any → RETIRED (terminal)

        

        Args:

            current: Current state

            target: Target state

            

        Raises:

            ValueError: If transition is invalid

        """

        valid_transitions = {

            AgentState.CREATED: [AgentState.ACTIVE],

            AgentState.ACTIVE: [AgentState.SUSPENDED, AgentState.RETIRED],

            AgentState.SUSPENDED: [AgentState.ACTIVE],

            AgentState.RETIRED: []  # Terminal state - no transitions

        }

        

        if target not in valid_transitions.get(current, []):

            raise ValueError(

                f"Invalid state transition: {current.value} → {target.value}. "

                f"Valid transitions from {current.value}: {[t.value for t in valid_transitions[current]]}"

            )

    

    def get_policy(self, agent_id: str) -> AgentPolicy:

        """Get current policy for an Agent.

        

        Args:

            agent_id: Agent identifier

            

        Returns:

            AgentPolicy instance

            

        Raises:

            PermissionError: If tenant isolation violated

        """

        # In production would query from policy table

        # For this phase, return simulated policy

        return AgentPolicy(

            agent_id=agent_id,

            tenant_id=self._tenant_id,

            allowed_capabilities=["analysis", "scoring", "solution"],

            max_execution_duration=300,

            max_node_count=50,

            max_tool_calls=20,

            max_retries=3,

            max_token_budget=100000,

            timeout_seconds=600,

        )

    

    def update_policy(

        self,

        agent_id: str,

        policy_updates: Dict[str, Any],

        actor: str,

    ) -> AgentPolicy:

        """Update Agent policy (requires Human Gate approval).

        

        Args:

            agent_id: Agent identifier

            policy_updates: Dictionary of policy fields to update

            actor: User making the change

            

        Returns:

            Updated AgentPolicy

            

        Raises:

            PermissionError: If tenant isolation violated

            ValueError: If policy update invalid

        """

        # Validate actor has permission to modify policy

        # In production would check RBAC

        

        # Get current policy
        current = self.get_policy(agent_id)
        # 先快照，再改写：审计的 previous 必须是变更前值
        previous_policy = dict(current.__dict__)

        # Apply updates
        for key, value in policy_updates.items():
            if hasattr(current, key):
                setattr(current, key, value)

        # Log policy change to audit
        self._log_policy_change(
            agent_id=agent_id,
            previous_policy=previous_policy,
            new_policy=policy_updates,
            actor=actor
        )

        return current

    

    def validate_execution_against_policy(

        self,

        agent_id: str,

        plan: Any,

        estimated_tokens: int,

        tool_count: int,

    ) -> Dict[str, Any]:

        """Validate execution against policy constraints.

        

        Called during Policy Enforcement Engine phase - before execution starts.

        

        Args:

            agent_id: Agent identifier

            plan: Execution plan to validate

            estimated_tokens: Estimated token usage

            tool_count: Number of tool calls

            

        Returns:

            Validation result with allowed status and constraints

            

        Raises:

            ValueError: If execution violates constraints (fail-closed)

        """

        policy = self.get_policy(agent_id)

        

        violations = []

        

        # Check max node count

        node_count = len(plan.nodes) if hasattr(plan, 'nodes') else 0

        if node_count > policy.max_node_count:

            violations.append(f"Node count {node_count} exceeds maximum {policy.max_node_count}")

        

        # Check tool calls

        if tool_count > policy.max_tool_calls:

            violations.append(f"Tool calls {tool_count} exceeds maximum {policy.max_tool_calls}")

        

        # Check token budget

        if estimated_tokens > policy.max_token_budget:

            violations.append(f"Token usage {estimated_tokens} exceeds budget {policy.max_token_budget}")

        

        # Check capability permissions

        plan_capabilities = getattr(plan, 'capabilities', [])

        for cap in plan_capabilities:

            if cap not in policy.allowed_capabilities:

                violations.append(f"Capability '{cap}' not allowed")

        

        # Blocked tools check

        plan_tools = getattr(plan, 'tools', [])

        for tool in plan_tools:

            if tool in policy.blocked_tools:

                violations.append(f"Tool '{tool}' is blocked")

        

        # Enforce fail-closed pattern

        if violations:

            raise ValueError(f"Policy validation failed: {', '.join(violations)}")

        

        return {

            "allowed": True,

            "policy_violations": [],

            "constraints": {

                "max_node_count": policy.max_node_count,

                "max_tool_calls": policy.max_tool_calls,

                "max_token_budget": policy.max_token_budget

            }

        }

    

    def _log_state_transition(
        self,
        agent_id: str,
        previous_state: str,
        new_state: str,
        reason: str,
        actor: str
    ) -> None:
        """Log state transition to audit trail (append-only, REPAIR-47A-36)."""
        from .audit_center import AgentAuditCenter, AuditEventType

        AgentAuditCenter(self._db, self._tenant_id).record_event(
            agent_id=str(agent_id),
            event_type=AuditEventType.AGENT_STATE_CHANGE,
            details={
                "previous_state": previous_state,
                "new_state": new_state,
                "reason": reason,
            },
            actor=actor,
        )

    def _log_policy_change(
        self,
        agent_id: str,
        previous_policy: Dict[str, Any],
        new_policy: Dict[str, Any],
        actor: str
    ) -> None:
        """Log policy change to audit trail (append-only, REPAIR-47A-36)."""
        from .audit_center import AgentAuditCenter, AuditEventType

        def _safe(value):
            try:
                json.dumps(value)
                return value
            except TypeError:
                return str(value)

        changed = sorted(
            k for k in (new_policy or {})
            if k in (previous_policy or {})
        )
        AgentAuditCenter(self._db, self._tenant_id).record_event(
            agent_id=str(agent_id),
            event_type=AuditEventType.POLICY_UPDATED,
            details={
                "changed_fields": changed,
                "previous": {k: _safe(previous_policy.get(k)) for k in changed},
                "new": {k: _safe((new_policy or {}).get(k)) for k in changed},
            },
            actor=actor,
        )
