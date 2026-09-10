"""Agent Tool Registry（Phase 9.1）。

该模块只负责模型中立的工具目录和安全执行门禁。实际工具处理器必须由业务层
注入，Registry 不接触数据库、SQL、Provider、Model 或外部网络。
"""
from __future__ import annotations

import re
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

from jsonschema import Draft7Validator, SchemaError


TOOL_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]*$")


class AgentToolRisk(str, Enum):
    """工具的副作用边界；write/external 必须由可信确认器放行。"""

    READ = "read"
    WRITE = "write"
    EXTERNAL = "external"


@dataclass(frozen=True)
class AgentToolDefinition:
    """Provider/Model 中立的工具定义。"""

    name: str
    description: str
    input_schema: dict[str, Any]
    permission: str
    risk: AgentToolRisk = AgentToolRisk.READ
    requires_task_scope: bool = True

    def __post_init__(self) -> None:
        if not TOOL_NAME_PATTERN.fullmatch(self.name or ""):
            raise AgentToolDefinitionError(f"invalid tool name: {self.name!r}")
        if not self.description.strip():
            raise AgentToolDefinitionError("tool description 不能为空")
        if not self.permission.strip():
            raise AgentToolDefinitionError("tool permission 不能为空")
        if not isinstance(self.risk, AgentToolRisk):
            raise AgentToolDefinitionError("tool risk 必须是 AgentToolRisk")
        if not isinstance(self.input_schema, dict):
            raise AgentToolDefinitionError("tool input_schema 必须是 dict")
        try:
            Draft7Validator.check_schema(self.input_schema)
        except SchemaError as exc:
            raise AgentToolDefinitionError("tool input_schema 不是有效 JSON Schema") from exc
        if self.risk in {AgentToolRisk.WRITE, AgentToolRisk.EXTERNAL} \
                and not self.requires_task_scope:
            raise AgentToolDefinitionError("write/external 工具必须启用 Task Scope")
        object.__setattr__(self, "input_schema", deepcopy(self.input_schema))

    def model_spec(self) -> dict[str, Any]:
        """返回防御性副本，供上层按具体模型协议适配。"""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": deepcopy(self.input_schema),
        }


@dataclass
class AgentToolExecutionContext:
    """单次工具执行上下文；身份与 Task Scope 由服务端可信层填充。"""

    agent_id: str
    tool_name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    tenant_id: Optional[int] = None
    user_id: Optional[int] = None
    task_id: Optional[str] = None
    confirmation_ref: Optional[str] = None
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)


class AgentToolError(Exception):
    """Agent 工具层基础错误。"""


class AgentToolDefinitionError(AgentToolError):
    """工具定义无效。"""


class AgentToolAlreadyExistsError(AgentToolError):
    """工具名已注册。"""


class AgentToolNotFoundError(AgentToolError):
    """工具不存在。"""


class AgentToolNotAllowedError(AgentToolError):
    """Agent 未声明该工具。"""


class AgentToolAuthenticationError(AgentToolError):
    """工具调用缺少可信身份。"""


class AgentToolAuthorizationError(AgentToolError):
    """工具调用未通过权限判定。"""


class AgentToolScopeError(AgentToolError):
    """工具调用缺少 Task Scope。"""


class AgentToolConfirmationRequiredError(AgentToolError):
    """写操作或外部边界未通过可信人工确认。"""


class AgentToolInputValidationError(AgentToolError):
    """工具参数不符合注册的 JSON Schema。"""


class AgentToolExecutionError(AgentToolError):
    """工具处理器返回了无效结果。"""


AgentToolHandler = Callable[[AgentToolExecutionContext], dict]
AgentToolAuthorizer = Callable[[AgentToolDefinition, AgentToolExecutionContext], bool]
AgentToolConfirmationVerifier = Callable[
    [AgentToolDefinition, AgentToolExecutionContext], bool
]


@dataclass(frozen=True)
class _RegisteredTool:
    definition: AgentToolDefinition
    handler: AgentToolHandler


class AgentToolRegistry:
    """工具注册、发现与 fail-closed 执行边界。"""

    def __init__(self) -> None:
        self._tools: dict[str, _RegisteredTool] = {}

    def register(self, definition: AgentToolDefinition, handler: AgentToolHandler) -> None:
        if not isinstance(definition, AgentToolDefinition):
            raise AgentToolDefinitionError("definition 必须是 AgentToolDefinition")
        if not callable(handler):
            raise AgentToolDefinitionError("tool handler 必须可调用")
        if definition.name in self._tools:
            raise AgentToolAlreadyExistsError(f"Agent tool 已存在: {definition.name}")
        safe_definition = self._copy_definition(definition)
        self._tools[definition.name] = _RegisteredTool(safe_definition, handler)

    def unregister(self, name: str) -> None:
        if name not in self._tools:
            raise AgentToolNotFoundError(f"Agent tool 不存在: {name}")
        del self._tools[name]

    def get(self, name: str) -> AgentToolDefinition:
        registered = self._tools.get(name)
        if registered is None:
            raise AgentToolNotFoundError(f"Agent tool 不存在: {name}")
        return self._copy_definition(registered.definition)

    def has(self, name: str) -> bool:
        return name in self._tools

    def count(self) -> int:
        return len(self._tools)

    def list(self) -> list[AgentToolDefinition]:
        return [self._copy_definition(self._tools[name].definition)
                for name in sorted(self._tools)]

    def list_for_agent(self, tool_names: frozenset[str]) -> list[AgentToolDefinition]:
        """只暴露 Agent allowlist 中且真实已注册的工具。"""
        return [self._copy_definition(self._tools[name].definition)
                for name in sorted(tool_names)
                if name in self._tools]

    @staticmethod
    def _copy_definition(definition: AgentToolDefinition) -> AgentToolDefinition:
        return AgentToolDefinition(
            name=definition.name,
            description=definition.description,
            input_schema=deepcopy(definition.input_schema),
            permission=definition.permission,
            risk=definition.risk,
            requires_task_scope=definition.requires_task_scope,
        )

    def execute(
        self,
        ctx: AgentToolExecutionContext,
        *,
        allowed_tool_names: frozenset[str],
        authorizer: Optional[AgentToolAuthorizer],
        confirmation_verifier: Optional[AgentToolConfirmationVerifier] = None,
    ) -> dict:
        """经 allowlist、身份、权限、范围、确认与参数校验后调用业务处理器。"""
        registered = self._tools.get(ctx.tool_name)
        if registered is None:
            raise AgentToolNotFoundError(f"Agent tool 不存在: {ctx.tool_name}")
        definition = registered.definition
        if ctx.tool_name not in allowed_tool_names:
            raise AgentToolNotAllowedError(
                f"Agent {ctx.agent_id!r} 未声明工具 {ctx.tool_name!r}")
        if not ctx.tenant_id or not ctx.user_id:
            raise AgentToolAuthenticationError("工具调用缺少 tenant/user 身份")
        if definition.requires_task_scope and not ctx.task_id:
            raise AgentToolScopeError("工具调用缺少 Task Scope")
        if authorizer is None or not authorizer(definition, ctx):
            raise AgentToolAuthorizationError(
                f"无权限调用工具 {ctx.tool_name!r}")
        if definition.risk in {AgentToolRisk.WRITE, AgentToolRisk.EXTERNAL}:
            if confirmation_verifier is None or not confirmation_verifier(definition, ctx):
                raise AgentToolConfirmationRequiredError(
                    f"工具 {ctx.tool_name!r} 需要可信人工确认")
        if not isinstance(ctx.arguments, dict):
            raise AgentToolInputValidationError("工具参数必须是 object")
        errors = sorted(Draft7Validator(definition.input_schema).iter_errors(ctx.arguments),
                        key=lambda error: list(error.absolute_path))
        if errors:
            raise AgentToolInputValidationError("工具参数不符合注册的 JSON Schema")

        result = registered.handler(ctx)
        if not isinstance(result, dict):
            raise AgentToolExecutionError("Agent tool 执行结果必须是 dict")
        return result
