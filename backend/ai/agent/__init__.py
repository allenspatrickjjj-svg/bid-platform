"""Agent 层（TASK-009）：Agent Definition / Capability / Registry / Runtime / Execution Context。

本阶段只建立 Runtime 基础设施，不实现具体业务 Agent。
Agent 层位于 AI 主链 `Business → Agent → AI Gateway → ...`，
通过 AIService（能力驱动门面）委托执行，不硬编码模型 / Provider。

用法：
    from ai.agent import (
        AgentCapability, AgentDefinition, AgentExecutionContext,
        AgentRegistry, AgentRuntime,
        AgentAlreadyExistsError, AgentNotFoundError,
        AgentCapabilityNotSupportedError, AgentRuntimeError,
    )
"""
from .entities import (
    AgentCapability,
    AgentDefinition,
    AgentExecutionContext,
)
from .registry import (
    AgentAlreadyExistsError,
    AgentError,
    AgentNotFoundError,
    AgentRegistry,
)
from .runtime import (
    AgentCapabilityNotSupportedError,
    AgentRuntime,
    AgentRuntimeError,
)
from .tools import (
    AgentToolAlreadyExistsError,
    AgentToolAuthenticationError,
    AgentToolAuthorizationError,
    AgentToolConfirmationRequiredError,
    AgentToolDefinition,
    AgentToolDefinitionError,
    AgentToolError,
    AgentToolExecutionContext,
    AgentToolExecutionError,
    AgentToolInputValidationError,
    AgentToolNotAllowedError,
    AgentToolNotFoundError,
    AgentToolRegistry,
    AgentToolRisk,
    AgentToolScopeError,
)

__all__ = [
    "AgentCapability",
    "AgentDefinition",
    "AgentExecutionContext",
    "AgentRegistry",
    "AgentRuntime",
    "AgentError",
    "AgentAlreadyExistsError",
    "AgentNotFoundError",
    "AgentCapabilityNotSupportedError",
    "AgentRuntimeError",
    "AgentToolDefinition", "AgentToolExecutionContext", "AgentToolRegistry",
    "AgentToolRisk", "AgentToolError", "AgentToolDefinitionError",
    "AgentToolAlreadyExistsError", "AgentToolNotFoundError",
    "AgentToolNotAllowedError", "AgentToolAuthenticationError",
    "AgentToolAuthorizationError", "AgentToolScopeError",
    "AgentToolConfirmationRequiredError", "AgentToolInputValidationError",
    "AgentToolExecutionError",
]
