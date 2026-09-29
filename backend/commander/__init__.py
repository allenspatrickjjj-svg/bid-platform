"""Bid Commander application foundation (TASK-AI-CORE-006B-R2).

Pure, non-authoritative, dependency-injected application layer. No FastAPI,
SQLAlchemy ORM writes, provider SDK, WorkBuddy client, MCP transport, or
migration logic is imported by this package.

Public surface:
- contracts: typed models, enums, AccessContext, errors
- registry: frozen 13-command registry + validation
- ports: abstract source-provider protocols (wired by 006C-R)
- orchestrator: Situation / Attention / Next-Action derivation + command resolution
"""

from commander.contracts import (
    AccessContext,
    AttentionItem,
    AuthorizationError,
    CommandAvailability,
    CommandDefinition,
    CommanderError,
    CommandResolution,
    CommandType,
    FailClosedError,
    FailClosedReason,
    NextAction,
    SideEffectClass,
    SourceAvailability,
    SourceSnapshot,
    Situation,
    SITUATION_DIMENSIONS,
    COMMAND_IDS,
    EXPECTED_COMMAND_COUNT,
)
from commander.registry import (
    AVAILABLE_COMMANDS,
    PARTIAL_COMMANDS,
    UNAVAILABLE_COMMANDS,
    get_command,
    list_commands,
    validate_registry,
)
from commander.orchestrator import CommanderOrchestrator

__all__ = [
    # contracts
    "AccessContext",
    "AttentionItem",
    "AuthorizationError",
    "CommandDefinition",
    "CommanderError",
    "CommandResolution",
    "CommandType",
    "CommandAvailability",
    "FailClosedError",
    "FailClosedReason",
    "NextAction",
    "SideEffectClass",
    "SourceAvailability",
    "SourceSnapshot",
    "Situation",
    "SITUATION_DIMENSIONS",
    "COMMAND_IDS",
    "EXPECTED_COMMAND_COUNT",
    # registry
    "AVAILABLE_COMMANDS",
    "PARTIAL_COMMANDS",
    "UNAVAILABLE_COMMANDS",
    "get_command",
    "list_commands",
    "validate_registry",
    # orchestrator
    "CommanderOrchestrator",
]
