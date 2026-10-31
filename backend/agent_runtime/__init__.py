"""Agent Execution Runtime (Phase C-2) — Controlled Agent Execution Lifecycle.

Core Components:
1. Agent Definition: Agent configuration and metadata management
2. Task Planner: Decompose requests into executable steps
3. Context Builder: Read-only project context aggregation (Canonical Authority)
4. Tool Selector: MCP Tool selection and routing (Phase C-1 integration)
5. Execution Runner: Full task lifecycle management (state transitions, idempotency)
6. Result Collector: Aggregate and format safe results
7. Human Gate: Enforce manual review for all AI output

Security Constraints:
- All operations Tenant-isolated via Tenant Resolver
- No direct business data modification (read-only operations only)
- All AI output must be marked `AI_GENERATED`
- All results start in `WAITING_HUMAN` state, requiring manual approval
- No modification to WAVE1封版代码
- No real network calls (all Tool calls via MCP Runtime)
"""
from .models import (
    AgentDefinition,
    AgentTask,
    AgentExecutionStep,
)
from .definitions import AgentDefinitionManager
from .planner import TaskPlanner
from .context import ContextBuilder
from .selector import ToolSelector
from .executor import AgentExecutor
from .collector import ResultCollector
from .gate import HumanGate
from .batch_gate import BatchHumanGate, MAX_BATCH

__all__ = [
    # Models
    "AgentDefinition",
    "AgentTask",
    "AgentExecutionStep",
    # Managers
    "AgentDefinitionManager",
    # Core Components
    "TaskPlanner",
    "ContextBuilder",
    "ToolSelector",
    "AgentExecutor",
    "ResultCollector",
    "HumanGate",
    "BatchHumanGate",
    "MAX_BATCH",
]
