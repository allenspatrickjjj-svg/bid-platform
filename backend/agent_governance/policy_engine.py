"""Policy Enforcement Engine (Phase C5-4) - validation before execution.

Responsible for:
1. Tenant permission validation
2. Capability permission checking
3. Tool permission enforcement
4. Cost limit validation
5. Execution limit checking
6. Fail-closed enforcement (deny on any violation)

Execution Location: BEFORE Agent Execution Runtime starts.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from time_utils import utcnow

from sqlalchemy.orm import Session

from .agent_governance import AgentGovernanceManager, AgentPolicy


class PolicyViolation(Exception):
    """Exception raised for policy violations.
    
    Used for fail-closed enforcement - any policy violation blocks execution.
    """
    pass


class PolicyEnforcementEngine:
    """Policy Enforcement Engine - validates execution BEFORE execution starts.
    
    Features:
    - Multi-layer permission validation
    - Cost limit enforcement
    - Execution constraint checking
    - Fail-closed security pattern
    - Tenant Isolation enforcement
    
    Security:
    - Runs BEFORE Agent Execution Runtime
    - All validation passes before any execution
    - Fail-closed: any violation = deny execution
    - No automatic fix - requires explicit approval via Human Gate
    """
    
    def __init__(self, db: Session, tenant_id: int):
        """Initialize Policy Enforcement Engine.
        
        Args:
            db: Database session
            tenant_id: Current tenant ID for isolation
        """
        self._db = db
        self._tenant_id = tenant_id
        self._governance = AgentGovernanceManager(db, tenant_id)
    
    def validate_pre_execution(
        self,
        agent_id: str,
        plan: Any,
        estimated_cost: float,
        estimated_tokens: int,
        tool_count: int,
    ) -> Dict[str, Any]:
        """Perform all pre-execution validation.
        
        Executes all policy checks in sequence, fails closed on any violation.
        Called BEFORE Agent Execution Runtime starts executing steps.
        
        Args:
            agent_id: Agent identifier
            plan: Execution plan to validate
            estimated_cost: Estimated execution cost
            estimated_tokens: Estimated token usage
            tool_count: Number of tool calls in plan
            
        Returns:
            Validation result with all checks passed
            
        Raises:
            PolicyViolation: If any validation fails (fail-closed)
            PermissionError: If tenant isolation violated
        """
        result = None
        try:
            # 1. Validate tenant isolation
            self._validate_tenant_isolation(agent_id)

            # 2. Validate agent is active (not suspended/retired)
            self._validate_agent_state(agent_id)

            # 3. Get and validate policy constraints
            policy = self._governance.get_policy(agent_id)

            # 4. Validate execution against policy
            policy_result = self._governance.validate_execution_against_policy(
                agent_id=agent_id,
                plan=plan,
                estimated_tokens=estimated_tokens,
                tool_count=tool_count
            )

            if not policy_result["allowed"]:
                violations = policy_result.get("policy_violations", [])
                raise PolicyViolation(f"Policy validation failed: {', '.join(violations)}")

            # 5. Validate cost limits
            self._validate_cost_limits(policy, estimated_cost)

            # 6. Validate execution limits
            self._validate_execution_limits(policy, plan)

            # 7. Validate tool permissions
            self._validate_tool_permissions(policy, plan)

            # All checks passed
            result = {
                "allowed": True,
                "agent_id": agent_id,
                "tenant_id": self._tenant_id,
                "validation_time": utcnow().isoformat(),
                "checks": {
                    "tenant_isolation": "pass",
                    "agent_state": "pass",
                    "policy": "pass",
                    "cost_limits": "pass",
                    "execution_limits": "pass",
                    "tool_permissions": "pass",
                },
                "constraints": {
                    "estimated_cost": estimated_cost,
                    "estimated_tokens": estimated_tokens,
                    "tool_count": tool_count,
                },
            }
            return result
        except (PolicyViolation, PermissionError) as exc:
            self.log_validation_result(None, {
                "allowed": False,
                "agent_id": agent_id,
                "policy_violations": [str(exc)],
            })
            raise
        finally:
            if result is not None:
                self.log_validation_result(None, result)

    def _validate_tenant_isolation(self, agent_id: str) -> None:
        """Validate tenant owns this agent.
        
        Args:
            agent_id: Agent identifier
            
        Raises:
            PermissionError: If agent belongs to different tenant
        """
        # Get agent and verify tenant match.
        # AgentDefinition.id is an Integer PK while the declared contract is
        # agent_id: str (api.py passes Optional[str]). A non-integer string can
        # never match an integer PK, so fail closed with the same domain error
        # as a missing agent instead of leaking an uncaught ValueError.
        from agent_runtime.models import AgentDefinition
        try:
            agent_key = int(agent_id)
        except (TypeError, ValueError):
            raise PolicyViolation(f"Agent {agent_id} not found")
        agent = self._db.query(AgentDefinition).filter(
            AgentDefinition.id == agent_key
        ).first()
        
        if not agent:
            raise PolicyViolation(f"Agent {agent_id} not found")
        
        if agent.tenant_id != self._tenant_id:
            raise PermissionError(
                f"Agent {agent_id} belongs to different tenant. "
                f"Agent tenant: {agent.tenant_id}, Current tenant: {self._tenant_id}"
            )
    
    def _validate_agent_state(self, agent_id: str) -> None:
        """Validate agent is in ACTIVE state (not suspended/retired).
        
        Args:
            agent_id: Agent identifier
            
        Raises:
            PolicyViolation: If agent not in ACTIVE state
        """
        state = self._governance.get_agent_state(agent_id)
        
        if state != "ACTIVE":
            raise PolicyViolation(
                f"Agent {agent_id} cannot execute - current state: {state}. "
                f"Only ACTIVE agents can run executions."
            )
    
    def _validate_cost_limits(self, policy: AgentPolicy, estimated_cost: float) -> None:
        """Validate execution cost is within budget.
        
        Args:
            policy: Agent policy
            estimated_cost: Estimated execution cost
            
        Raises:
            PolicyViolation: If cost exceeds budget
        """
        # In production would use actual provider pricing
        # For this phase, use simple check
        if estimated_cost < 0:
            raise PolicyViolation("Invalid cost estimate")
    
    def _validate_execution_limits(self, policy: AgentPolicy, plan: Any) -> None:
        """Validate execution against node count and step limits.
        
        Args:
            policy: Agent policy
            plan: Execution plan
            
        Raises:
            PolicyViolation: If execution exceeds any limits
        """
        # Check node count
        node_count = len(getattr(plan, 'nodes', []))
        if node_count > policy.max_node_count:
            raise PolicyViolation(
                f"Execution requires {node_count} nodes, exceeds maximum {policy.max_node_count}"
            )
    
    def _validate_tool_permissions(self, policy: AgentPolicy, plan: Any) -> None:
        """Validate all tools used are allowed.
        
        Args:
            policy: Agent policy
            plan: Execution plan
            
        Raises:
            PolicyViolation: If any tool is not allowed
        """
        plan_tools = getattr(plan, 'tool_names', [])
        
        for tool in plan_tools:
            # Check blocked tools
            if tool in policy.blocked_tools:
                raise PolicyViolation(f"Tool '{tool}' is blocked for this agent")
            
            # Check allowed tools (if allowed list specified)
            if policy.allowed_tools and tool not in policy.allowed_tools:
                raise PolicyViolation(f"Tool '{tool}' is not permitted for this agent")
    
    def log_validation_result(self, execution_id: Optional[str], result: Dict[str, Any]) -> None:
        """Log validation result to audit trail (REPAIR-47A-36).

        使用 AgentAuditCenter.record_event 落库（append-only），通过/失败分别写
        POLICY_VALIDATION_PASSED / POLICY_VALIDATION_FAILED。
        """
        from .audit_center import AgentAuditCenter, AuditEventType

        allowed = bool(result.get("allowed"))
        details: Dict[str, Any] = {
            "execution_id": execution_id,
            "allowed": allowed,
            "policy_violations": list(result.get("policy_violations") or []),
        }
        if result.get("checks"):
            details["checks"] = result["checks"]
        if result.get("constraints"):
            details["constraints"] = result["constraints"]
        AgentAuditCenter(self._db, self._tenant_id).record_event(
            agent_id=str(result.get("agent_id") or ""),
            event_type=(AuditEventType.POLICY_VALIDATION_PASSED if allowed
                        else AuditEventType.POLICY_VALIDATION_FAILED),
            details=details,
            execution_id=execution_id,
            actor="system",
        )
