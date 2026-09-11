"""Phase 10.2 — Workflow 装配层：把可信动作 / 条件注册进 10.1 引擎。

10.1 的 `workflow.WorkflowEngine` 是纯编排内核：它不认识业务、数据库或网络。
节点动作与条件**必须**由可信装配层显式注册后引擎才能解析执行，本模块就是这一
装配点（`build_registry()`）。

边界（与 docs/V1.0-45-workflow-engine.md 的 frozen boundaries 一致）：

- 10.2 只注册**确定性、无副作用、不接触 DB / SQL / HTTP / Provider / Model /
  Adapter / MCP** 的编排原语，用于驱动可视化编排的 DAG 校验、条件跳过与
  fail-closed 语义演示。
- 10.3「投标流程模板」与 10.4「与 AI Agent 联动」应继续通过本装配点注册真实
  动作；其中涉及工具调用的动作**必须**经 Agent Tool Registry，不得在本模块
  直连数据库或外部 HTTP。

因此本模块中的动作是**编排原语**（pass-through / 断言 / 文本处理），
不是对任何外部业务服务的替身。
"""
from __future__ import annotations

from typing import Any

from workflow import (
    WorkflowError,
    WorkflowNodeContext,
    WorkflowRegistry,
)

# 运行入参上限（与 routers/workflow.py 的校验共用同一常量语义）
MAX_INPUT_CHARS = 20000


# --------------------------------------------------------------------------- #
# 动作（action）：签名 Callable[[WorkflowNodeContext], dict]
# --------------------------------------------------------------------------- #

def action_input_echo(context: WorkflowNodeContext) -> dict:
    """把本次运行的输入原样输出（流程起点 / 传递节点）。"""
    return {"input": dict(context.workflow.input)}


def action_context_info(context: WorkflowNodeContext) -> dict:
    """输出经服务端校验的执行身份（tenant/user/task），供链路核对。"""
    wf = context.workflow
    return {
        "tenant_id": wf.tenant_id,
        "user_id": wf.user_id,
        "task_id": wf.task_id,
        "run_id": wf.run_id,
        "trace_id": wf.trace_id,
    }


def action_text_uppercase(context: WorkflowNodeContext) -> dict:
    """把 input.text 转大写（确定性文本处理示例）。"""
    return {"text": str(context.workflow.input.get("text", "")).upper()}


def action_text_length(context: WorkflowNodeContext) -> dict:
    """统计 input.text 字符数。"""
    return {"length": len(str(context.workflow.input.get("text", "")))}


def action_merge_dependencies(context: WorkflowNodeContext) -> dict:
    """合并全部上游节点的输出（依赖结果传递示例）。"""
    merged = {node_id: output for node_id, output in context.dependency_results.items()}
    return {"merged": merged, "count": len(merged)}


def action_assert_required(context: WorkflowNodeContext) -> dict:
    """校验 input.fields 是否覆盖 input.required 列出的必填项。

    缺失即抛出 → 该节点 FAILED → 依赖它的节点 BLOCKED（fail closed）。
    这是本阶段演示 fail-closed 语义的**真实**断言动作，而非测试替身。
    """
    payload = context.workflow.input
    required = payload.get("required") or []
    fields = payload.get("fields") or {}
    if not isinstance(required, list) or not isinstance(fields, dict):
        raise WorkflowError("assert.required 需要 input.required(list) 与 input.fields(dict)")
    missing = [str(name) for name in required
               if str(name) not in fields or fields[str(name)] in (None, "")]
    if missing:
        raise WorkflowError(f"缺少必填字段: {missing}")
    return {"ok": True, "checked": len(required)}


# --------------------------------------------------------------------------- #
# 条件（condition）：签名 Callable[[WorkflowNodeContext], bool]
# --------------------------------------------------------------------------- #

def condition_always(context: WorkflowNodeContext) -> bool:
    return True


def condition_input_flag(context: WorkflowNodeContext) -> bool:
    """input.flag 为真时执行该节点（条件跳过示例）。"""
    return bool(context.workflow.input.get("flag"))


def condition_has_dependencies(context: WorkflowNodeContext) -> bool:
    """仅当该节点存在上游依赖时执行。"""
    return bool(context.node.depends_on)


# --------------------------------------------------------------------------- #
# 目录元数据（前端调色板展示；服务端权威）
# --------------------------------------------------------------------------- #

ACTION_SPECS: tuple[dict[str, Any], ...] = (
    {
        "name": "input.echo",
        "label": "回显运行入参",
        "description": "把本次运行输入原样输出，用作流程起点或传递节点。",
        "category": "基础",
    },
    {
        "name": "context.info",
        "label": "输出执行身份",
        "description": "输出服务端校验后的 tenant / user / task 身份，便于链路核对。",
        "category": "基础",
    },
    {
        "name": "text.uppercase",
        "label": "文本转大写",
        "description": "把 input.text 转为大写，演示确定性文本处理。",
        "category": "文本",
    },
    {
        "name": "text.length",
        "label": "文本长度",
        "description": "统计 input.text 的字符数。",
        "category": "文本",
    },
    {
        "name": "merge.dependencies",
        "label": "合并上游结果",
        "description": "把全部上游节点的输出合并为一份结果，演示依赖结果传递。",
        "category": "聚合",
    },
    {
        "name": "assert.required",
        "label": "必填校验",
        "description": "校验 input.fields 覆盖 input.required；缺失则失败并阻断下游（fail closed）。",
        "category": "校验",
    },
)

CONDITION_SPECS: tuple[dict[str, Any], ...] = (
    {
        "name": "always",
        "label": "总是执行",
        "description": "无条件执行该节点。",
    },
    {
        "name": "input.flag",
        "label": "input.flag 为真",
        "description": "仅当本次运行输入 input.flag 为真时执行，否则跳过。",
    },
    {
        "name": "has.dependencies",
        "label": "存在上游依赖",
        "description": "仅当该节点配置了上游依赖时执行。",
    },
)

_ACTIONS = {
    "input.echo": action_input_echo,
    "context.info": action_context_info,
    "text.uppercase": action_text_uppercase,
    "text.length": action_text_length,
    "merge.dependencies": action_merge_dependencies,
    "assert.required": action_assert_required,
}

_CONDITIONS = {
    "always": condition_always,
    "input.flag": condition_input_flag,
    "has.dependencies": condition_has_dependencies,
}


def action_names() -> tuple[str, ...]:
    return tuple(_ACTIONS)


def condition_names() -> tuple[str, ...]:
    return tuple(_CONDITIONS)


def build_registry() -> WorkflowRegistry:
    """构造已装配动作 / 条件的注册中心（每次调用返回独立实例）。"""
    registry = WorkflowRegistry()
    for name, action in _ACTIONS.items():
        registry.register_action(name, action)
    for name, condition in _CONDITIONS.items():
        registry.register_condition(name, condition)
    return registry
