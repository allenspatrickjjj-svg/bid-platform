"""Phase 10.3 — 投标流程模板（声明式、无存储）。

模板是**服务端权威的声明式定义**：前端只能选择模板并请求服务端实例化，
不能借模板提交自定义节点结构来绕过 10.2 的 DAG 校验或 10.1 的 fail-closed 语义。

边界（沿用 10.1 / 10.2 的 frozen boundaries）：

- 模板**不落库**：本模块只持有进程内不可变蓝图，编排定义体不持久化（不改 schema）。
- 模板里的动作 / 条件必须已由 `workflow_runtime` 注册，否则 `instantiate()`
  自检即失败 —— 模板不是执行体的替身。
- 阶段与 Agent 工具的绑定以 `tool_binding` **声明**；真正执行绑定需要可信的
  legacy `User` ↔ `TenantUser` 身份桥（Phase 9.3 ARCHITECTURE BLOCKER），
  因此本阶段只提供声明 + 与 9.1/9.2 工具目录的一致性校验，
  实际工具执行留给 Phase 10.4（节点挂 AI / 工具能力）。
- 本模块只依赖标准库与 `workflow_runtime`，不接触数据库 / SQL / HTTP / MCP。
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Optional

import workflow_runtime

BID_STANDARD_TEMPLATE_ID = "bid.standard"
BID_LEAN_TEMPLATE_ID = "bid.lean"

MAX_WORKFLOW_ID_CHARS = 64
MAX_WORKFLOW_NAME_CHARS = 120


class BidWorkflowTemplateError(Exception):
    """投标流程模板定义或实例化错误。"""


class BidWorkflowTemplateNotFoundError(BidWorkflowTemplateError):
    """模板不存在。"""


# --------------------------------------------------------------------------- #
# 阶段注册表：每个阶段 = 一个已注册的确定性动作 + 可选的工具绑定声明
# --------------------------------------------------------------------------- #

STAGES: dict[str, dict[str, Any]] = {
    "initiate": {
        "key": "initiate",
        "stage_index": 1,
        "label": "立项",
        "action": "bid.stage.initiate",
        "description": "校验投标项目基础信息齐备，缺项即失败并阻断后续阶段。",
        "input_contract": "input.project = {project_id, project_name, owner, budget?}",
        "tool_binding": "bid.project.lookup",
        "tool_risk": "read",
    },
    "parse": {
        "key": "parse",
        "stage_index": 2,
        "label": "解析",
        "action": "bid.stage.parse",
        "description": "把招标要求文本解析为结构化要点。",
        "input_contract": "input.tender_text = <非空文本>",
        "tool_binding": None,
        "tool_risk": None,
    },
    "select": {
        "key": "select",
        "stage_index": 3,
        "label": "选型",
        "action": "bid.stage.select",
        "description": "按候选产品得分确定性排序并取 Top N。",
        "input_contract": "input.candidates = [{name, score}]，可选 input.top_n",
        "tool_binding": "bid.product.search",
        "tool_risk": "read",
    },
    "quote": {
        "key": "quote",
        "stage_index": 4,
        "label": "报价",
        "action": "bid.stage.quote",
        "description": "按数量 / 成本单价 / 投标单价确定性测算成本与毛利（到分）。",
        "input_contract": "input.items = [{name, quantity, unit_cost, unit_price?}]",
        "tool_binding": "bid.cost.calculate",
        "tool_risk": "read",
    },
    "draft": {
        "key": "draft",
        "stage_index": 5,
        "label": "出稿",
        "action": "bid.stage.draft",
        "description": "组装技术方案大纲并汇总上游选型 / 报价摘要。",
        "input_contract": "可选 input.solution_title / input.sections",
        "tool_binding": "bid.task.create",
        "tool_risk": "write",
    },
    "review": {
        "key": "review",
        "stage_index": 6,
        "label": "复核",
        "action": "bid.stage.review",
        "description": "复核闸门：上游结果齐备 + 报价有效 + 复核清单全通过，否则阻断交付。",
        "input_contract": "可选 input.review_checklist = {检查项: bool}",
        "tool_binding": None,
        "tool_risk": None,
    },
    "deliver": {
        "key": "deliver",
        "stage_index": 7,
        "label": "定稿交付",
        "action": "bid.stage.deliver",
        "description": "交付闸门：复核通过或按规则免复核才放行。",
        "input_contract": "input.review_required = false 表示免复核项目",
        "tool_binding": None,
        "tool_risk": None,
    },
}


# --------------------------------------------------------------------------- #
# 模板蓝图（不可变）：(node_id, stage_key, depends_on, condition)
# --------------------------------------------------------------------------- #

_TEMPLATE_BLUEPRINTS: tuple[dict[str, Any], ...] = (
    {
        "template_id": BID_STANDARD_TEMPLATE_ID,
        "name": "标准投标流程",
        "description": ("立项 → 解析 → 选型 → 报价 → 出稿 → 复核 → 定稿交付；"
                        "复核与交付均为 fail-closed 闸门。"),
        "nodes": (
            ("bid.initiate", "initiate", (), None),
            ("bid.parse", "parse", ("bid.initiate",), None),
            ("bid.select", "select", ("bid.parse",), None),
            ("bid.quote", "quote", ("bid.select",), None),
            ("bid.draft", "draft", ("bid.select", "bid.quote"), None),
            ("bid.review", "review",
             ("bid.parse", "bid.select", "bid.quote", "bid.draft"), "bid.review.enabled"),
            ("bid.deliver", "deliver", ("bid.review",), None),
        ),
    },
    {
        "template_id": BID_LEAN_TEMPLATE_ID,
        "name": "小额快速投标流程",
        "description": ("立项 → 解析 → 选型 → 报价 → 出稿；"
                        "适用于免复核的小额项目，出稿即终态。"),
        "nodes": (
            ("bid.initiate", "initiate", (), None),
            ("bid.parse", "parse", ("bid.initiate",), None),
            ("bid.select", "select", ("bid.parse",), None),
            ("bid.quote", "quote", ("bid.select",), None),
            ("bid.draft", "draft", ("bid.select", "bid.quote"), None),
        ),
    },
)

_BLUEPRINTS_BY_ID = {item["template_id"]: item for item in _TEMPLATE_BLUEPRINTS}


# --------------------------------------------------------------------------- #
# 构造
# --------------------------------------------------------------------------- #

def _build_nodes(blueprint: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    nodes: list[dict[str, Any]] = []
    for node_id, stage_key, depends_on, condition in blueprint["nodes"]:
        stage = STAGES[stage_key]
        nodes.append({
            "node_id": node_id,
            "action": stage["action"],
            "depends_on": list(depends_on),
            "condition": condition,
            "stage_key": stage_key,
            "label": stage["label"],
            "stage_index": stage["stage_index"],
            "description": stage["description"],
            "input_contract": stage["input_contract"],
            "tool_binding": stage["tool_binding"],
            "tool_risk": stage["tool_risk"],
        })
    return tuple(nodes)


def _check_action_registered(action: str) -> None:
    if action not in workflow_runtime.action_names():
        raise BidWorkflowTemplateError(f"模板动作未在装配层注册: {action}")


def _check_condition_registered(condition: Optional[str]) -> None:
    if condition and condition not in workflow_runtime.condition_names():
        raise BidWorkflowTemplateError(f"模板条件未在装配层注册: {condition}")


def _blueprint_view(blueprint: dict[str, Any]) -> dict[str, Any]:
    nodes = _build_nodes(blueprint)
    return {
        "template_id": blueprint["template_id"],
        "name": blueprint["name"],
        "description": blueprint["description"],
        "node_count": len(nodes),
        "stage_count": len({node["stage_key"] for node in nodes}),
        "tool_bindings": sorted({node["tool_binding"] for node in nodes
                                 if node["tool_binding"]}),
        "nodes": [deepcopy(node) for node in nodes],
    }


def _self_check() -> None:
    """导入即自检：模板引用的动作 / 条件必须已注册，节点 id 不得重复。"""
    for blueprint in _TEMPLATE_BLUEPRINTS:
        nodes = _build_nodes(blueprint)
        ids = [node["node_id"] for node in nodes]
        if len(ids) != len(set(ids)):
            raise BidWorkflowTemplateError(
                f"模板 {blueprint['template_id']} 节点 id 重复")
        for node in nodes:
            _check_action_registered(node["action"])
            _check_condition_registered(node["condition"])


_self_check()


# --------------------------------------------------------------------------- #
# 对外接口
# --------------------------------------------------------------------------- #

def list_templates() -> tuple[dict[str, Any], ...]:
    """返回全部模板的声明式视图（JSON 安全、防御性副本）。"""
    return tuple(_blueprint_view(blueprint) for blueprint in _TEMPLATE_BLUEPRINTS)


def get_template(template_id: str) -> dict[str, Any]:
    """按 id 取模板视图；不存在即抛错。"""
    blueprint = _BLUEPRINTS_BY_ID.get(str(template_id or "").strip())
    if blueprint is None:
        raise BidWorkflowTemplateNotFoundError(f"投标流程模板不存在: {template_id!r}")
    return _blueprint_view(blueprint)


def template_tool_bindings(template_id: str) -> tuple[str, ...]:
    """模板声明的 Agent 工具绑定（去重、稳定排序）。"""
    view = get_template(template_id)
    return tuple(view["tool_bindings"])


def instantiate(template_id: str, *, workflow_id: Optional[str] = None,
                name: Optional[str] = None) -> dict[str, Any]:
    """把模板实例化为引擎可校验 / 可运行的定义体（服务端权威构造）。

    只允许覆盖 `workflow_id` 与 `name`；节点结构一律由服务端蓝图决定，
    调用方无法借实例化注入自定义节点绕过 DAG 校验。
    """
    blueprint = _BLUEPRINTS_BY_ID.get(str(template_id or "").strip())
    if blueprint is None:
        raise BidWorkflowTemplateNotFoundError(f"投标流程模板不存在: {template_id!r}")

    resolved_id = _clean_text(workflow_id, "workflow_id", MAX_WORKFLOW_ID_CHARS) \
        or blueprint["template_id"]
    resolved_name = _clean_text(name, "name", MAX_WORKFLOW_NAME_CHARS) \
        or blueprint["name"]

    nodes = _build_nodes(blueprint)
    for node in nodes:
        _check_action_registered(node["action"])
        _check_condition_registered(node["condition"])
    return {
        "workflow_id": resolved_id,
        "name": resolved_name,
        "template_id": blueprint["template_id"],
        "nodes": [
            {
                "node_id": node["node_id"],
                "action": node["action"],
                "depends_on": list(node["depends_on"]),
                "condition": node["condition"],
            }
            for node in nodes
        ],
    }


def _clean_text(value: Optional[str], field: str, max_chars: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise BidWorkflowTemplateError(f"{field} 必须是字符串")
    text = value.strip()
    if len(text) > max_chars:
        raise BidWorkflowTemplateError(f"{field} 超过 {max_chars} 字符上限")
    return text
