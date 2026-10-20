"""Execution Intelligence Runtime (Phase C5-2) - Controlled Agent Execution Pipeline.

Core Components:
1. Graph Scheduler: Execute steps in valid order, handle pause/resume
2. Node Executor: Execute individual step types (CONTEXT_BUILD, MCP_TOOL_CALL, etc.)
3. Retry Policy: Exponential backoff with max retry limits
4. Execution Checkpoint: Crash recovery and resume capability
5. Agent Decision Loop: Observe → Evaluate → Execute → Review → Continue/Stop
6. Timeline API: Execution status timeline

Security Constraints:
- Strict Tenant Isolation: all operations bound to tenant_id
- Human Gate enforcement: all outputs marked AI_GENERATED, default WAITING_HUMAN
- No direct Provider calls: all Tool execution via MCP Runtime
- Canonical Authority: read-only access to business data
- No automatic business data modification: all requires approval
"""
from .scheduler import GraphScheduler
from .executor import NodeExecutor
from .retry import RetryPolicy
from .checkpoint import ExecutionCheckpoint
from .decision_loop import AgentDecisionLoop

__all__ = [
    "GraphScheduler",
    "NodeExecutor",
    "RetryPolicy",
    "ExecutionCheckpoint",
    "AgentDecisionLoop",
]
