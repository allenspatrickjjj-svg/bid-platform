"""V1.0-45 / Phase 10.1 Workflow Engine。"""
from __future__ import annotations

import inspect
import threading

import pytest

from workflow import (
    WorkflowContextError,
    WorkflowDefinition,
    WorkflowDefinitionError,
    WorkflowEngine,
    WorkflowExecutionContext,
    WorkflowNode,
    WorkflowNodeStatus,
    WorkflowRegistrationError,
    WorkflowRegistry,
)


def execution_context(**overrides):
    values = {"tenant_id": 1, "user_id": 2, "task_id": "task-1"}
    values.update(overrides)
    return WorkflowExecutionContext(**values)


class TestWorkflowDefinition:

    def test_deterministic_topological_layers(self):
        workflow = WorkflowDefinition("w1", "测试", (
            WorkflowNode("finish", "finish", ("left", "right")),
            WorkflowNode("right", "work", ("start",)),
            WorkflowNode("start", "start"),
            WorkflowNode("left", "work", ("start",)),
        ))
        assert [[node.node_id for node in layer]
                for layer in workflow.topological_layers()] == [
                    ["start"], ["left", "right"], ["finish"]]

    @pytest.mark.parametrize("nodes", [
        (WorkflowNode("a", "x"), WorkflowNode("a", "y")),
        (WorkflowNode("a", "x", ("missing",)),),
        (WorkflowNode("a", "x", ("b",)), WorkflowNode("b", "x", ("a",))),
    ])
    def test_invalid_dag_rejected(self, nodes):
        with pytest.raises(WorkflowDefinitionError):
            WorkflowDefinition("bad", "错误", nodes)

    def test_missing_identity_or_task_scope_rejected(self):
        with pytest.raises(WorkflowContextError):
            execution_context(user_id=0)
        with pytest.raises(WorkflowContextError):
            execution_context(task_id="")


class TestWorkflowRegistry:

    def test_duplicate_and_missing_registration_rejected(self):
        registry = WorkflowRegistry()
        registry.register_action("read", lambda ctx: {})
        with pytest.raises(WorkflowRegistrationError):
            registry.register_action("read", lambda ctx: {})
        with pytest.raises(WorkflowRegistrationError):
            registry.action("missing")

    def test_all_references_resolved_before_any_node_runs(self):
        calls = []
        registry = WorkflowRegistry()
        registry.register_action("first", lambda ctx: calls.append("first") or {})
        workflow = WorkflowDefinition("w", "预检", (
            WorkflowNode("first", "first"),
            WorkflowNode("second", "missing", ("first",)),
        ))
        with pytest.raises(WorkflowRegistrationError):
            WorkflowEngine(registry).execute(workflow, execution_context())
        assert calls == []


class TestWorkflowExecution:

    def test_dependency_outputs_flow_to_next_node(self):
        registry = WorkflowRegistry()
        registry.register_action("start", lambda ctx: {"value": 3})
        registry.register_action("finish", lambda ctx: {
            "value": ctx.dependency_results["start"]["value"] + 4})
        workflow = WorkflowDefinition("w", "顺序", (
            WorkflowNode("start", "start"),
            WorkflowNode("finish", "finish", ("start",)),
        ))
        result = WorkflowEngine(registry).execute(workflow, execution_context())
        assert result.succeeded
        assert result.get("finish").output == {"value": 7}

    def test_condition_false_skips_without_running_action(self):
        registry = WorkflowRegistry()
        registry.register_action("work", lambda ctx: pytest.fail("must not run"))
        registry.register_condition("disabled", lambda ctx: False)
        workflow = WorkflowDefinition("w", "条件", (
            WorkflowNode("optional", "work", condition="disabled"),))
        result = WorkflowEngine(registry).execute(workflow, execution_context())
        assert result.succeeded
        assert result.get("optional").status == WorkflowNodeStatus.SKIPPED

    def test_failure_blocks_dependants_and_hides_exception_text(self):
        registry = WorkflowRegistry()
        registry.register_action("fail", lambda ctx: (_ for _ in ()).throw(
            RuntimeError("secret payload must not leak")))
        registry.register_action("later", lambda ctx: pytest.fail("must not run"))
        workflow = WorkflowDefinition("w", "失败", (
            WorkflowNode("fail", "fail"),
            WorkflowNode("later", "later", ("fail",)),
        ))
        result = WorkflowEngine(registry).execute(workflow, execution_context())
        assert not result.succeeded
        assert result.get("fail").status == WorkflowNodeStatus.FAILED
        assert result.get("fail").error == "node execution failed"
        assert result.get("later").status == WorkflowNodeStatus.BLOCKED

    def test_condition_exception_fails_closed_and_blocks_dependants(self):
        registry = WorkflowRegistry()
        registry.register_action("work", lambda ctx: {})
        registry.register_condition("broken", lambda ctx: (_ for _ in ()).throw(
            RuntimeError("do not leak")))
        workflow = WorkflowDefinition("w", "条件失败", (
            WorkflowNode("guarded", "work", condition="broken"),
            WorkflowNode("later", "work", ("guarded",)),
        ))
        result = WorkflowEngine(registry).execute(workflow, execution_context())
        assert result.get("guarded").status == WorkflowNodeStatus.FAILED
        assert result.get("guarded").error == "condition evaluation failed"
        assert result.get("later").status == WorkflowNodeStatus.BLOCKED

    def test_independent_nodes_really_run_in_parallel(self):
        barrier = threading.Barrier(2, timeout=2)
        registry = WorkflowRegistry()
        registry.register_action("parallel", lambda ctx: (
            barrier.wait(), {"thread": threading.current_thread().name})[1])
        workflow = WorkflowDefinition("w", "并行", (
            WorkflowNode("left", "parallel"),
            WorkflowNode("right", "parallel"),
        ))
        result = WorkflowEngine(registry, max_workers=2).execute(
            workflow, execution_context())
        assert result.succeeded
        assert all(result.get(node).output["thread"].startswith("workflow")
                   for node in ("left", "right"))

    def test_same_identity_and_task_context_reaches_each_node(self):
        seen = []
        registry = WorkflowRegistry()
        registry.register_action("capture", lambda ctx: seen.append((
            ctx.workflow.tenant_id, ctx.workflow.user_id,
            ctx.workflow.task_id, ctx.workflow.run_id)) or {})
        workflow = WorkflowDefinition("w", "上下文", (
            WorkflowNode("a", "capture"), WorkflowNode("b", "capture")))
        context = execution_context()
        WorkflowEngine(registry).execute(workflow, context)
        assert seen == [(1, 2, "task-1", context.run_id)] * 2

    def test_engine_has_no_database_model_or_network_dependency(self):
        import workflow
        source = inspect.getsource(workflow)
        for forbidden in ("sqlalchemy", ".query(", "ProviderRegistry",
                          "ModelRegistry", "httpx", "requests"):
            assert forbidden not in source
