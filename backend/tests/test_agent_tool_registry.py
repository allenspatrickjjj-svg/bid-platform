"""V1.0-43 / Phase 9.1 — Agent Tool Registry 安全与执行契约。"""
from __future__ import annotations

import pytest

from ai.agent import (
    AgentDefinition,
    AgentRegistry,
    AgentRuntime,
    AgentToolAlreadyExistsError,
    AgentToolAuthenticationError,
    AgentToolAuthorizationError,
    AgentToolConfirmationRequiredError,
    AgentToolDefinition,
    AgentToolDefinitionError,
    AgentToolExecutionContext,
    AgentToolExecutionError,
    AgentToolInputValidationError,
    AgentToolNotAllowedError,
    AgentToolNotFoundError,
    AgentToolRegistry,
    AgentToolRisk,
    AgentToolScopeError,
)


def definition(name: str = "project.lookup", **overrides) -> AgentToolDefinition:
    values = {
        "name": name,
        "description": "读取 Task Scope 内的项目",
        "input_schema": {
            "type": "object",
            "properties": {"project_id": {"type": "integer", "minimum": 1}},
            "required": ["project_id"],
            "additionalProperties": False,
        },
        "permission": "project.read",
    }
    values.update(overrides)
    return AgentToolDefinition(**values)


def context(name: str = "project.lookup", **overrides) -> AgentToolExecutionContext:
    values = {
        "agent_id": "bid-assistant",
        "tool_name": name,
        "arguments": {"project_id": 7},
        "tenant_id": 2,
        "user_id": 3,
        "task_id": "task-1",
    }
    values.update(overrides)
    return AgentToolExecutionContext(**values)


def allow(_definition, _context) -> bool:
    return True


class TestAgentToolDefinition:

    def test_definition_exports_provider_neutral_defensive_spec(self):
        item = definition()
        spec = item.model_spec()
        assert spec == {
            "name": "project.lookup",
            "description": "读取 Task Scope 内的项目",
            "input_schema": item.input_schema,
        }
        spec["input_schema"]["properties"]["project_id"]["type"] = "string"
        assert item.input_schema["properties"]["project_id"]["type"] == "integer"
        assert "provider" not in spec and "model" not in spec

    @pytest.mark.parametrize("name", ["", "UPPER", "1tool", "tool space"])
    def test_invalid_name_rejected(self, name):
        with pytest.raises(AgentToolDefinitionError):
            definition(name)

    def test_invalid_schema_rejected(self):
        with pytest.raises(AgentToolDefinitionError):
            definition(input_schema={"type": "not-a-json-schema-type"})

    @pytest.mark.parametrize("risk", [AgentToolRisk.WRITE, AgentToolRisk.EXTERNAL])
    def test_side_effect_tool_cannot_disable_task_scope(self, risk):
        with pytest.raises(AgentToolDefinitionError):
            definition(risk=risk, requires_task_scope=False)


class TestAgentToolRegistry:

    def test_register_discover_get_and_unregister(self):
        registry = AgentToolRegistry()
        project = definition()
        hidden = definition("product.lookup")
        registry.register(hidden, lambda ctx: {"product": ctx.arguments})
        registry.register(project, lambda ctx: {"project": ctx.arguments})

        assert registry.count() == 2
        assert registry.get("project.lookup") == project
        assert [item.name for item in registry.list()] == [
            "product.lookup", "project.lookup"]
        assert [item.name for item in registry.list_for_agent(
            frozenset({"project.lookup", "not.registered"}))] == ["project.lookup"]

        registry.unregister("product.lookup")
        assert not registry.has("product.lookup")
        with pytest.raises(AgentToolNotFoundError):
            registry.get("product.lookup")

    def test_registered_schema_cannot_be_mutated_through_caller_or_get(self):
        registry = AgentToolRegistry()
        project = definition()
        registry.register(project, lambda ctx: {"ok": True})
        project.input_schema["properties"]["project_id"]["type"] = "string"
        fetched = registry.get("project.lookup")
        assert fetched.input_schema["properties"]["project_id"]["type"] == "integer"
        fetched.input_schema["properties"]["project_id"]["type"] = "boolean"
        assert registry.get("project.lookup").input_schema[
            "properties"]["project_id"]["type"] == "integer"

    def test_duplicate_registration_rejected(self):
        registry = AgentToolRegistry()
        registry.register(definition(), lambda ctx: {})
        with pytest.raises(AgentToolAlreadyExistsError):
            registry.register(definition(), lambda ctx: {})

    def test_valid_read_execution_calls_business_handler(self):
        calls = []
        registry = AgentToolRegistry()
        registry.register(definition(), lambda ctx: calls.append(ctx) or {"id": 7})
        result = registry.execute(
            context(), allowed_tool_names=frozenset({"project.lookup"}),
            authorizer=allow)
        assert result == {"id": 7}
        assert calls[0].tenant_id == 2 and calls[0].task_id == "task-1"

    def test_unlisted_tool_rejected_before_handler(self):
        registry = AgentToolRegistry()
        registry.register(definition(), lambda ctx: pytest.fail("must not execute"))
        with pytest.raises(AgentToolNotAllowedError):
            registry.execute(context(), allowed_tool_names=frozenset(), authorizer=allow)

    @pytest.mark.parametrize("overrides", [
        {"tenant_id": None}, {"user_id": None}, {"tenant_id": 0}, {"user_id": 0},
    ])
    def test_missing_authenticated_identity_rejected(self, overrides):
        registry = AgentToolRegistry()
        registry.register(definition(), lambda ctx: {})
        with pytest.raises(AgentToolAuthenticationError):
            registry.execute(context(**overrides),
                             allowed_tool_names=frozenset({"project.lookup"}),
                             authorizer=allow)

    def test_missing_task_scope_rejected(self):
        registry = AgentToolRegistry()
        registry.register(definition(), lambda ctx: {})
        with pytest.raises(AgentToolScopeError):
            registry.execute(context(task_id=None),
                             allowed_tool_names=frozenset({"project.lookup"}),
                             authorizer=allow)

    @pytest.mark.parametrize("authorizer", [None, lambda definition, ctx: False])
    def test_missing_or_denied_authorization_fails_closed(self, authorizer):
        registry = AgentToolRegistry()
        registry.register(definition(), lambda ctx: {})
        with pytest.raises(AgentToolAuthorizationError):
            registry.execute(context(),
                             allowed_tool_names=frozenset({"project.lookup"}),
                             authorizer=authorizer)

    def test_arguments_are_validated_before_handler(self):
        registry = AgentToolRegistry()
        registry.register(definition(), lambda ctx: pytest.fail("must not execute"))
        with pytest.raises(AgentToolInputValidationError):
            registry.execute(context(arguments={"project_id": "wrong"}),
                             allowed_tool_names=frozenset({"project.lookup"}),
                             authorizer=allow)

    @pytest.mark.parametrize("risk", [AgentToolRisk.WRITE, AgentToolRisk.EXTERNAL])
    def test_side_effect_boundary_requires_trusted_confirmation(self, risk):
        registry = AgentToolRegistry()
        registry.register(definition("task.create", risk=risk,
                                     permission="task.write"), lambda ctx: {"ok": True})
        ctx = context("task.create", confirmation_ref="human-accept-1")
        allowed = frozenset({"task.create"})
        with pytest.raises(AgentToolConfirmationRequiredError):
            registry.execute(ctx, allowed_tool_names=allowed, authorizer=allow)

        assert registry.execute(
            ctx, allowed_tool_names=allowed, authorizer=allow,
            confirmation_verifier=lambda item, call: (
                item.permission == "task.write"
                and call.confirmation_ref == "human-accept-1"
            ),
        ) == {"ok": True}

    def test_handler_must_return_dict(self):
        registry = AgentToolRegistry()
        registry.register(definition(), lambda ctx: "not-a-dict")
        with pytest.raises(AgentToolExecutionError):
            registry.execute(context(),
                             allowed_tool_names=frozenset({"project.lookup"}),
                             authorizer=allow)


class TestAgentRuntimeToolBoundary:

    def test_runtime_lists_and_executes_only_agent_allowlist(self):
        agents = AgentRegistry()
        agents.register(AgentDefinition(
            agent_id="bid-assistant", name="投标助手",
            tool_names=frozenset({"project.lookup"}),
        ))
        tools = AgentToolRegistry()
        tools.register(definition(), lambda ctx: {"id": ctx.arguments["project_id"]})
        tools.register(definition("product.lookup"), lambda ctx: {"id": 9})
        runtime = AgentRuntime(
            agents, tool_registry=tools, tool_authorizer=allow)

        assert [item.name for item in runtime.list_tools("bid-assistant")] == [
            "project.lookup"]
        assert runtime.execute_tool(context()) == {"id": 7}
        with pytest.raises(AgentToolNotAllowedError):
            runtime.execute_tool(context("product.lookup"))
