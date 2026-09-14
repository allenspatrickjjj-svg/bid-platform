"""Phase 10.1 — 无存储依赖的 Workflow Engine。"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional


class WorkflowError(Exception):
    """Workflow 基础错误。"""


def build_workflow_task_id(workflow_id: str, run_id: str) -> str:
    """Phase 10.4-G1 — 工作流运行的【真实 Task Scope】id。

    裁决（ADR docs/adr-phase-10.4-workflow-confirmation.md §2）：工作流运行不再使用
    裸 ``workflow:{workflow_id}``，而是以 run 级 scope
    ``workflow:{workflow_id}:{run_id}`` 作为唯一 Task Scope 标识；该 id 对应一行
    服务端创建的 ``AITaskPackage``（最小权限）。每次 run 的 ``run_id`` 不同，
    天然避免多次运行共用同一 scope。

    返回值含 ``:``（与确认机制 Task Scope 的字符串 task_id 一致格式）。
    """
    wf = str(workflow_id or "").strip()
    rid = str(run_id or "").strip()
    if not wf or not rid:
        raise WorkflowError("build_workflow_task_id 需要非空 workflow_id 与 run_id")
    return f"workflow:{wf}:{rid}"


class WorkflowDefinitionError(WorkflowError):
    """Workflow DAG 定义无效。"""


class WorkflowRegistrationError(WorkflowError):
    """动作或条件注册错误。"""


class WorkflowContextError(WorkflowError):
    """执行上下文缺少可信身份或 Task Scope。"""


class WorkflowNodeStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class WorkflowNode:
    node_id: str
    action: str
    depends_on: tuple[str, ...] = ()
    condition: Optional[str] = None
    # 节点级参数（Phase 10.4-F）：供参数化动作（如 agent.invoke_tool）读取。
    # 纯增量字段，缺省空字典，既有定义与新前端负载零影响。
    config: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.node_id.strip() or not self.action.strip():
            raise WorkflowDefinitionError("node_id 与 action 不能为空")
        if self.node_id in self.depends_on:
            raise WorkflowDefinitionError(f"节点 {self.node_id!r} 不能依赖自身")
        if len(self.depends_on) != len(set(self.depends_on)):
            raise WorkflowDefinitionError(f"节点 {self.node_id!r} 存在重复依赖")
        if not isinstance(self.config, dict):
            raise WorkflowDefinitionError(f"节点 {self.node_id!r} 的 config 必须是对象")
        if any(not isinstance(key, str) for key in self.config):
            raise WorkflowDefinitionError(
                f"节点 {self.node_id!r} 的 config 键必须是字符串")


@dataclass(frozen=True)
class WorkflowDefinition:
    workflow_id: str
    name: str
    nodes: tuple[WorkflowNode, ...]

    def __post_init__(self) -> None:
        if not self.workflow_id.strip() or not self.name.strip():
            raise WorkflowDefinitionError("workflow_id 与 name 不能为空")
        if not self.nodes:
            raise WorkflowDefinitionError("workflow 至少需要一个节点")
        ids = [node.node_id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise WorkflowDefinitionError("workflow 节点 id 必须唯一")
        known = set(ids)
        for node in self.nodes:
            missing = set(node.depends_on) - known
            if missing:
                raise WorkflowDefinitionError(
                    f"节点 {node.node_id!r} 依赖不存在节点: {sorted(missing)}")
        self.topological_layers()  # 构造时即拒绝循环

    def topological_layers(self) -> tuple[tuple[WorkflowNode, ...], ...]:
        by_id = {node.node_id: node for node in self.nodes}
        remaining = set(by_id)
        completed: set[str] = set()
        layers: list[tuple[WorkflowNode, ...]] = []
        while remaining:
            ready_ids = sorted(
                node_id for node_id in remaining
                if set(by_id[node_id].depends_on) <= completed)
            if not ready_ids:
                raise WorkflowDefinitionError("workflow 存在循环依赖")
            layer = tuple(by_id[node_id] for node_id in ready_ids)
            layers.append(layer)
            remaining.difference_update(ready_ids)
            completed.update(ready_ids)
        return tuple(layers)


@dataclass(frozen=True)
class WorkflowExecutionContext:
    tenant_id: int
    user_id: int
    task_id: str
    input: dict[str, Any] = field(default_factory=dict)
    run_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.tenant_id <= 0 or self.user_id <= 0 or not self.task_id.strip():
            raise WorkflowContextError("workflow 需要 tenant/user/Task Scope")


@dataclass(frozen=True)
class WorkflowNodeContext:
    workflow: WorkflowExecutionContext
    node: WorkflowNode
    dependency_results: dict[str, dict]


@dataclass(frozen=True)
class WorkflowNodeResult:
    node_id: str
    status: WorkflowNodeStatus
    output: Optional[dict] = None
    error: Optional[str] = None


@dataclass(frozen=True)
class WorkflowRunResult:
    workflow_id: str
    run_id: str
    nodes: tuple[WorkflowNodeResult, ...]

    @property
    def succeeded(self) -> bool:
        return all(node.status in {WorkflowNodeStatus.COMPLETED,
                                   WorkflowNodeStatus.SKIPPED}
                   for node in self.nodes)

    def get(self, node_id: str) -> WorkflowNodeResult:
        for node in self.nodes:
            if node.node_id == node_id:
                return node
        raise KeyError(node_id)


WorkflowAction = Callable[[WorkflowNodeContext], dict]
WorkflowCondition = Callable[[WorkflowNodeContext], bool]


class WorkflowRegistry:
    """可信装配层注册动作与条件；Engine 本身不包含业务访问。"""

    def __init__(self) -> None:
        self._actions: dict[str, WorkflowAction] = {}
        self._conditions: dict[str, WorkflowCondition] = {}

    def register_action(self, name: str, action: WorkflowAction) -> None:
        if not name.strip() or not callable(action) or name in self._actions:
            raise WorkflowRegistrationError(f"无法注册 workflow action: {name!r}")
        self._actions[name] = action

    def register_condition(self, name: str, condition: WorkflowCondition) -> None:
        if not name.strip() or not callable(condition) or name in self._conditions:
            raise WorkflowRegistrationError(f"无法注册 workflow condition: {name!r}")
        self._conditions[name] = condition

    def action(self, name: str) -> WorkflowAction:
        try:
            return self._actions[name]
        except KeyError as exc:
            raise WorkflowRegistrationError(f"workflow action 未注册: {name}") from exc

    def condition(self, name: str) -> WorkflowCondition:
        try:
            return self._conditions[name]
        except KeyError as exc:
            raise WorkflowRegistrationError(f"workflow condition 未注册: {name}") from exc


class WorkflowEngine:
    def __init__(self, registry: WorkflowRegistry, max_workers: int = 4) -> None:
        if max_workers < 1:
            raise WorkflowDefinitionError("max_workers 必须大于 0")
        self._registry = registry
        self._max_workers = max_workers

    def execute(self, definition: WorkflowDefinition,
                context: WorkflowExecutionContext) -> WorkflowRunResult:
        # 所有引用先解析，避免执行一半才发现装配缺失。
        for node in definition.nodes:
            self._registry.action(node.action)
            if node.condition:
                self._registry.condition(node.condition)

        results: dict[str, WorkflowNodeResult] = {}
        for layer in definition.topological_layers():
            runnable: list[tuple[WorkflowNode, WorkflowNodeContext]] = []
            for node in layer:
                deps = [results[item] for item in node.depends_on]
                if any(item.status in {WorkflowNodeStatus.FAILED,
                                       WorkflowNodeStatus.BLOCKED} for item in deps):
                    results[node.node_id] = WorkflowNodeResult(
                        node.node_id, WorkflowNodeStatus.BLOCKED,
                        error="dependency failed")
                    continue
                node_context = WorkflowNodeContext(
                    workflow=context,
                    node=node,
                    dependency_results={
                        item.node_id: item.output for item in deps
                        if item.output is not None
                    },
                )
                if node.condition:
                    try:
                        enabled = self._registry.condition(node.condition)(node_context)
                    except Exception:
                        results[node.node_id] = WorkflowNodeResult(
                            node.node_id, WorkflowNodeStatus.FAILED,
                            error="condition evaluation failed")
                        continue
                    if not enabled:
                        results[node.node_id] = WorkflowNodeResult(
                            node.node_id, WorkflowNodeStatus.SKIPPED)
                        continue
                runnable.append((node, node_context))

            if runnable:
                with ThreadPoolExecutor(
                    max_workers=min(self._max_workers, len(runnable)),
                    thread_name_prefix="workflow",
                ) as pool:
                    futures = {
                        pool.submit(self._run_node, node, node_context): node
                        for node, node_context in runnable
                    }
                    for future in as_completed(futures):
                        result = future.result()
                        results[result.node_id] = result

        ordered = tuple(results[node.node_id] for node in definition.nodes)
        return WorkflowRunResult(definition.workflow_id, context.run_id, ordered)

    def _run_node(self, node: WorkflowNode,
                  context: WorkflowNodeContext) -> WorkflowNodeResult:
        try:
            output = self._registry.action(node.action)(context)
            if not isinstance(output, dict):
                raise WorkflowError("workflow action 必须返回 dict")
            return WorkflowNodeResult(
                node.node_id, WorkflowNodeStatus.COMPLETED, output=output)
        except Exception:
            return WorkflowNodeResult(
                node.node_id, WorkflowNodeStatus.FAILED,
                error="node execution failed")
