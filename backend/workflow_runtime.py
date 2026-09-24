"""Phase 10.2 — Workflow 装配层：把可信动作 / 条件注册进 10.1 引擎。

10.1 的 `workflow.WorkflowEngine` 是纯编排内核：它不认识业务、数据库或网络。
节点动作与条件**必须**由可信装配层显式注册后引擎才能解析执行，本模块就是这一
装配点（`build_registry()`）。

边界（与 docs/V1.0-45-workflow-engine.md 的 frozen boundaries 一致）：

- 10.2 只注册**确定性、无副作用、不接触 DB / SQL / HTTP / Provider / Model /
  Adapter / MCP** 的编排原语，用于驱动可视化编排的 DAG 校验、条件跳过与
  fail-closed 语义演示。
- 10.3「投标流程模板」在本模块注册投标六阶段的**真实确定性动作**
  （`bid.stage.*`）：它们对运行入参做真实的校验、解析、排序、测算与闸门判定，
  失败即抛错 → 引擎 fail-closed。这些动作**不**访问数据库 / 网络，因此不触碰
  任何业务表，也不产生持久化副作用。
- 10.4「与 AI Agent 联动」涉及工具调用的动作**必须**经 Agent Tool Registry，
  不得在本模块直连数据库或外部 HTTP。本模块因此**不 import** 数据层。

因此本模块中的动作分为两类：通用**编排原语**（pass-through / 断言 / 文本处理）
与投标流程的**阶段动作**，二者都不访问外部业务服务。
"""
from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable, Optional, Protocol, runtime_checkable

from workflow import (
    WorkflowError,
    WorkflowNodeContext,
    WorkflowRegistry,
)


@runtime_checkable
class PrincipalResolver(Protocol):
    """身份桥解析契约（依赖倒置）：给定 legacy 用户与租户，返回已绑定 TenantUser 摘要。

    本模块（编排装配层）**只**依赖此抽象，**不** import 数据层（models / database /
    identity_bridge / sqlalchemy）。真实实现位于 ``identity_bridge.DbPrincipalResolver``，
    由路由层（持有 db 会话）在构建注册表时注入。这样 Workflow → Agent 工具身份链路
    可使用解析出的 principal，而装配层保持纯编排、无 DB 耦合。
    """

    def resolve(self, user_id: int, tenant_id: int) -> Optional[dict]:
        """返回 ``{"id": int, "status": str}`` 或 None（未绑定 / 未授权）。"""
        ...


@runtime_checkable
class AgentToolInvoker(Protocol):
    """Agent 工具调用契约（依赖倒置）：以**已解析的 principal** 身份执行工具。

    本模块（编排装配层）**只**依赖此抽象，**不** import 数据层与 agent 业务实现。
    真实实现位于 ``agent_tool_bridge.AgentToolBridge``，由路由层持有 db 会话时注入。

    关键安全语义：``principal_id`` 必须是身份桥解析出的 **TenantUser 主键**，
    **绝不可**回退为 legacy ``User.id``（``permissions_of_user`` 按 TenantUser 主键查，
    数字碰撞会直接越权）。
    """

    def invoke(
        self,
        *,
        agent_id: str,
        tool_name: str,
        arguments: dict,
        tenant_id: int,
        principal_id: int,
        task_id: str,
        trace_id: Optional[str] = None,
    ) -> dict:
        """执行工具并返回业务 dict；权限/范围/确认等门禁失败应抛错。"""
        ...

# 运行入参上限（与 routers/workflow.py 的校验共用同一常量语义）
MAX_INPUT_CHARS = 20000


# --------------------------------------------------------------------------- #
# Phase 10.4-G3 — server-owned 读工具参数绑定 DSL（ADR 决策/§5）
# --------------------------------------------------------------------------- #
# 只允许以 ``input`` 或 ``dependencies.<node_id>.output`` 为根的显式路径；
# 禁止任意表达式 / 代码 / 模板 / SQL / HTTP。占位符形态：``{"$bind": "<path>"}``。
# 执行前解析 → 尺寸/深度上限 → 结果再交工具层注册的 JSON Schema 校验。

BIND_KEY = "$bind"
BIND_MAX_DEPTH = 6            # 路径最大段数（防超深引用）
BIND_MAX_RESOLVED_CHARS = 4000  # 解析结果序列化上限（防超大注入）


class BindResolutionError(WorkflowError):
    """参数绑定解析失败（路径非法 / 引用缺失 / 超限）。"""


def _is_bind_marker(value: Any) -> bool:
    return isinstance(value, dict) and set(value.keys()) == {BIND_KEY}


def _lookup_path(root: Any, segments: list[str], full_path: str) -> Any:
    cur = root
    for seg in segments:
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        elif isinstance(cur, list) and seg.isdigit() and int(seg) < len(cur):
            cur = cur[int(seg)]
        else:
            raise BindResolutionError(f"绑定路径不可解析: {full_path}（缺失 {seg!r}）")
    return cur


def _resolve_bind_path(path: str, context: WorkflowNodeContext) -> Any:
    """解析单条绑定路径（仅 input / dependencies.<node>.output 两棵根）。"""
    path = path.strip()
    if not path:
        raise BindResolutionError("绑定路径不能为空")
    segments = [s for s in path.split(".") if s != ""]
    if not segments:
        raise BindResolutionError(f"绑定路径非法: {path!r}")
    if len(segments) > BIND_MAX_DEPTH:
        raise BindResolutionError(f"绑定路径超过深度上限 {BIND_MAX_DEPTH}: {path!r}")
    root = segments[0]
    if root == "input":
        return _lookup_path(context.workflow.input, segments[1:], path)
    if root == "dependencies":
        # dependencies.<node_id>.output.<sub...>
        if len(segments) < 3 or segments[2] != "output":
            raise BindResolutionError(
                f"dependencies 绑定必须形如 dependencies.<node_id>.output.<path>: {path!r}")
        node_id = segments[1]
        if node_id not in context.dependency_results:
            raise BindResolutionError(f"引用的上游节点无输出: {node_id!r}")
        return _lookup_path(context.dependency_results[node_id], segments[3:], path)
    raise BindResolutionError(
        f"绑定路径根必须为 input 或 dependencies，实际 {root!r}: {path!r}")


def resolve_arguments(arguments: Any, context: WorkflowNodeContext) -> Any:
    """递归解析 ``config.arguments`` 中的绑定占位符，返回解析后的参数对象。

    - 非绑定值原样保留（字面量）。
    - ``{"$bind": path}`` 解析为对应值；结果再施加尺寸上限。
    - 任何解析失败抛 ``BindResolutionError``（fail closed，不落半个未解析对象）。
    """
    if _is_bind_marker(arguments):
        value = _resolve_bind_path(str(arguments[BIND_KEY]), context)
        encoded = json.dumps(value, ensure_ascii=False, default=str)
        if len(encoded) > BIND_MAX_RESOLVED_CHARS:
            raise BindResolutionError(
                f"绑定解析结果超过 {BIND_MAX_RESOLVED_CHARS} 字符上限")
        return value
    if isinstance(arguments, dict):
        return {k: resolve_arguments(v, context) for k, v in arguments.items()}
    if isinstance(arguments, list):
        return [resolve_arguments(v, context) for v in arguments]
    return arguments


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


def _make_resolve_principal_action(
    resolver: Optional[PrincipalResolver],
) -> Callable[[WorkflowNodeContext], dict]:
    """构造 ``identity.resolve_principal`` 动作：把注入的解析器闭包进工作流节点。

    动作本身**不** import 数据层，只调用注入进来的 ``PrincipalResolver`` 抽象。
    """
    def action(context: WorkflowNodeContext) -> dict:
        if resolver is None:
            return {"resolved": False,
                    "reason": "principal_resolver_not_configured"}
        principal = resolver.resolve(
            context.workflow.user_id, context.workflow.tenant_id)
        if principal is None:
            return {"resolved": False, "reason": "no_bound_tenant_user"}
        return {
            "resolved": True,
            "principal_id": principal.get("id"),
            "principal_status": principal.get("status"),
        }
    return action


def _make_invoke_tool_action(
    resolver: Optional[PrincipalResolver],
    invoker: Optional[AgentToolInvoker],
) -> Callable[[WorkflowNodeContext], dict]:
    """构造 ``agent.invoke_tool`` 动作：以已解析 principal 身份调用 Agent 工具。

    参数来自节点级 ``config``（agent_id / tool_name / arguments）。
    解析不到 principal **绝不**回退为 legacy ``User.id``——直接 fail closed。
    工具侧门禁（权限 / Task Scope / 写操作人工确认 / 入参 Schema）失败时
    **向上抛出**，由引擎将该节点标记为 FAILED，避免"门禁拒绝却报整跑成功"。
    """
    def action(context: WorkflowNodeContext) -> dict:
        config = context.node.config or {}
        agent_id = config.get("agent_id")
        tool_name = config.get("tool_name")
        arguments = config.get("arguments", {})
        if not isinstance(agent_id, str) or not agent_id.strip():
            return {"invoked": False, "reason": "invalid_tool_config",
                    "detail": "config.agent_id 必须是非空字符串"}
        if not isinstance(tool_name, str) or not tool_name.strip():
            return {"invoked": False, "reason": "invalid_tool_config",
                    "detail": "config.tool_name 必须是非空字符串"}
        if not isinstance(arguments, dict):
            return {"invoked": False, "reason": "invalid_tool_config",
                    "detail": "config.arguments 必须是对象"}
        # Phase 10.4-G3：解析 server-owned 绑定占位符（input / dependencies.*.output）。
        # 解析失败 → 向上抛，由引擎标记 FAILED（fail closed，不用半个未解析参数调用）。
        try:
            resolved_arguments = resolve_arguments(arguments, context)
        except BindResolutionError as exc:
            raise WorkflowError(f"工具参数绑定解析失败: {exc}") from exc
        if not isinstance(resolved_arguments, dict):
            return {"invoked": False, "reason": "invalid_tool_config",
                    "detail": "config.arguments 解析后必须是对象"}
        if resolver is None:
            return {"invoked": False, "reason": "principal_resolver_not_configured"}
        principal = resolver.resolve(
            context.workflow.user_id, context.workflow.tenant_id)
        if not principal or not principal.get("id"):
            # 身份桥未绑定：拒绝以任何身份调用工具（fail closed）
            return {"invoked": False, "reason": "no_bound_tenant_user"}
        if invoker is None:
            return {"invoked": False, "reason": "agent_tool_invoker_not_configured"}
        result = invoker.invoke(
            agent_id=agent_id.strip(),
            tool_name=tool_name.strip(),
            arguments=resolved_arguments,
            tenant_id=context.workflow.tenant_id,
            principal_id=int(principal["id"]),
            task_id=context.workflow.task_id,
            trace_id=context.workflow.trace_id,
        )
        return {
            "invoked": True,
            "agent_id": agent_id.strip(),
            "tool_name": tool_name.strip(),
            "principal_id": int(principal["id"]),
            "result": result,
        }
    return action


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
# Phase 10.3 — 投标流程模板的六阶段真实动作（确定性、无持久化副作用）
#
# 每个动作都对运行入参做**真实**的校验与计算：入参不合法即抛错 → 该节点 FAILED
# → 依赖它的下游节点 BLOCKED（引擎 fail closed）。动作只读 `context.workflow.input`
# 与上游 `dependency_results`，不写库、不发 HTTP。
# --------------------------------------------------------------------------- #

BID_INITIATE_REQUIRED = ("project_id", "project_name", "owner")
BID_REVIEW_REQUIRED_STAGES = ("parse", "select", "quote", "draft")

_MAX_PARSE_ITEMS = 200
_MAX_SELECT_TOP_N = 20
_BID_DRAFT_SECTIONS = (
    "项目理解与需求响应",
    "技术方案与产品选型",
    "实施与服务保障",
    "商务报价与付款条件",
    "风险与合规说明",
)


def _bid_money(value: Decimal) -> Decimal:
    """金额统一到分（四舍五入）——**委托** canonical 定价引擎。

    Phase 34.2：唯一算术权威下沉到 ``pricing_service``，此处保留同名薄封装，
    语义与 ``pricing_service.money`` 完全一致（ROUND_HALF_UP 到分）。
    """
    from pricing_service import money as _canonical_money
    return _canonical_money(value)


def _bid_stage_outputs(context: WorkflowNodeContext) -> dict[str, dict]:
    """按阶段名索引上游结果；非阶段输出（如通用原语）被忽略。"""
    found: dict[str, dict] = {}
    for output in context.dependency_results.values():
        if isinstance(output, dict) and isinstance(output.get("stage"), str):
            found[output["stage"]] = output
    return found


def action_bid_initiate(context: WorkflowNodeContext) -> dict:
    """立项：校验投标项目基础信息齐备（缺项即失败 → fail closed）。"""
    project = context.workflow.input.get("project") or {}
    if not isinstance(project, dict):
        raise WorkflowError("bid.stage.initiate 需要 input.project 对象")
    missing = [name for name in BID_INITIATE_REQUIRED
               if project.get(name) in (None, "")]
    if missing:
        raise WorkflowError(f"立项信息不完整，缺少: {missing}")
    budget = project.get("budget")
    if budget is not None:
        try:
            budget = float(budget)
        except (TypeError, ValueError) as exc:
            raise WorkflowError("input.project.budget 必须是数值") from exc
        if budget < 0:
            raise WorkflowError("input.project.budget 不能为负")
    return {
        "stage": "initiate",
        "stage_label": "立项",
        "project_id": project.get("project_id"),
        "project_name": str(project["project_name"]),
        "owner": str(project["owner"]),
        "budget": budget,
        "checked": list(BID_INITIATE_REQUIRED),
        "ok": True,
    }


def action_bid_parse(context: WorkflowNodeContext) -> dict:
    """解析：把招标要求文本切成结构化要点（空输入即失败）。"""
    text = context.workflow.input.get("tender_text")
    if not isinstance(text, str) or not text.strip():
        raise WorkflowError("bid.stage.parse 需要非空 input.tender_text")
    items: list[str] = []
    for raw in text.splitlines():
        line = raw.strip().lstrip("-•*·0123456789.、)） ").strip()
        if not line:
            continue
        items.append(line[:200])
        if len(items) >= _MAX_PARSE_ITEMS:
            break
    if not items:
        raise WorkflowError("招标要求解析后为空")
    return {
        "stage": "parse",
        "stage_label": "解析",
        "item_count": len(items),
        "items": items,
        "char_count": len(text),
    }


def action_bid_select(context: WorkflowNodeContext) -> dict:
    """选型：对候选产品确定性排序并取 Top N（无候选即失败）。"""
    payload = context.workflow.input
    candidates = payload.get("candidates") or []
    if not isinstance(candidates, list) or not candidates:
        raise WorkflowError("bid.stage.select 需要非空 input.candidates 列表")
    top_n = payload.get("top_n", 3)
    if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n < 1:
        raise WorkflowError("input.top_n 必须是正整数")
    top_n = min(top_n, _MAX_SELECT_TOP_N)

    normalized: list[dict] = []
    for index, item in enumerate(candidates):
        if not isinstance(item, dict):
            raise WorkflowError("input.candidates 每一项都必须是对象")
        name = str(item.get("name") or "").strip()
        if not name:
            raise WorkflowError("input.candidates 每项都需要 name")
        try:
            score = float(item.get("score", 0))
        except (TypeError, ValueError) as exc:
            raise WorkflowError("input.candidates.score 必须是数值") from exc
        normalized.append({"name": name, "score": score, "index": index})
    normalized.sort(key=lambda entry: (-entry["score"], entry["name"], entry["index"]))
    selected = normalized[:top_n]
    return {
        "stage": "select",
        "stage_label": "选型",
        "selected": selected,
        "selected_names": [entry["name"] for entry in selected],
        "considered": len(normalized),
    }


def action_bid_quote(context: WorkflowNodeContext) -> dict:
    """报价：按数量 / 成本单价 / 投标单价确定性测算成本与毛利（到分）。"""
    payload = context.workflow.input
    items = payload.get("items") or []
    if not isinstance(items, list) or not items:
        raise WorkflowError("bid.stage.quote 需要非空 input.items 列表")
    currency = payload.get("currency", "CNY")
    if currency != "CNY":
        raise WorkflowError("bid.stage.quote 目前只支持 CNY")

    # Phase 34.2：算术**委托** canonical 定价引擎（AI/工作流都不是算术权威）。
    # 入参校验仍由本节点负责（消息与既有契约一致），测算交给 pricing_service。
    from pricing_service import calculate as pricing_calculate
    engine_items: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            raise WorkflowError("input.items 每一项都必须是对象")
        try:
            quantity = Decimal(str(item["quantity"]))
            unit_cost = Decimal(str(item["unit_cost"]))
            unit_price = Decimal(str(item.get("unit_price", item["unit_cost"])))
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise WorkflowError(
                "input.items 需要 quantity / unit_cost（可选 unit_price）") from exc
        if quantity <= 0:
            raise WorkflowError("input.items.quantity 必须为正数")
        if unit_cost < 0 or unit_price < 0:
            raise WorkflowError("input.items 单价不能为负")
        engine_items.append({
            "name": str(item.get("name") or ""),
            "quantity": str(quantity),
            "unit_cost": str(unit_cost),
            "pricing_mode": "MANUAL",
            "unit_bid_price": str(unit_price),
        })

    result = pricing_calculate(
        {"currency": "CNY", "tax_mode": "EXEMPT", "default_tax_rate": 0},
        engine_items)
    rows = [{
        "index": index,
        "name": str(ln.get("name") or ""),
        "quantity": float(Decimal(ln["quantity"])),
        "line_cost": float(Decimal(ln["line_cost_excl_tax"])),
        "line_quote": float(Decimal(ln["line_net_excl_tax"])),
    } for index, ln in enumerate(result["lines"])]
    totals = result["totals"]
    return {
        "stage": "quote",
        "stage_label": "报价",
        "items": rows,
        "estimated_cost": float(Decimal(totals["total_cost_excl_tax"])),
        "current_quote": float(Decimal(totals["total_excl_tax"])),
        "gross_profit": float(Decimal(totals["gross_profit"])),
        "gross_margin": float(Decimal(totals["margin_pct"])),
        "currency": "CNY",
    }


def action_bid_draft(context: WorkflowNodeContext) -> dict:
    """出稿：组装技术方案大纲，并汇总上游选型 / 报价摘要。"""
    payload = context.workflow.input
    title = str(payload.get("solution_title") or "").strip() or "投标技术方案"
    extra = payload.get("sections") or []
    if not isinstance(extra, list) or any(not isinstance(entry, str) for entry in extra):
        raise WorkflowError("input.sections 必须是字符串数组")
    outline = list(_BID_DRAFT_SECTIONS) + [
        entry.strip() for entry in extra if entry.strip()]

    upstream = _bid_stage_outputs(context)
    selection = upstream.get("select") or {}
    quote = upstream.get("quote") or {}
    return {
        "stage": "draft",
        "stage_label": "出稿",
        "title": title,
        "outline": outline,
        "summary": {
            "selected_count": len(selection.get("selected_names") or []),
            "quote_total": quote.get("current_quote"),
            "currency": quote.get("currency"),
        },
    }


def action_bid_review(context: WorkflowNodeContext) -> dict:
    """复核闸门：上游阶段结果齐备 + 报价有效 + 复核清单全通过，否则失败。"""
    checklist = context.workflow.input.get("review_checklist") or {}
    if not isinstance(checklist, dict):
        raise WorkflowError("input.review_checklist 必须是对象")

    upstream = _bid_stage_outputs(context)
    missing = [stage for stage in BID_REVIEW_REQUIRED_STAGES if stage not in upstream]
    if missing:
        raise WorkflowError(f"复核缺少上游阶段结果: {missing}")
    if not upstream["draft"].get("outline"):
        raise WorkflowError("方案大纲为空，复核不通过")
    quote_total = upstream["quote"].get("current_quote")
    if not isinstance(quote_total, (int, float)) or quote_total <= 0:
        raise WorkflowError("报价总额无效，复核不通过")

    failed = [str(name) for name, passed in checklist.items() if not passed]
    if failed:
        raise WorkflowError(f"复核清单未通过项: {failed}")
    return {
        "stage": "review",
        "stage_label": "复核",
        "passed": True,
        "checked_stages": sorted(upstream),
        "checked_items": len(checklist),
    }


def action_bid_deliver(context: WorkflowNodeContext) -> dict:
    """定稿交付闸门：仅在复核通过（或按规则免复核）时放行。

    本动作只**判定编排闸门**并返回可追溯的编排引用，不产生真实文件或数据库记录
    （真实交付写库属后续 Phase 的业务动作，须另经可信装配层注册）。
    """
    upstream = _bid_stage_outputs(context)
    review = upstream.get("review")
    if review is None and context.workflow.input.get("review_required") is not False:
        # 复核既未执行、又没有显式豁免 → 不允许放行（fail closed）
        raise WorkflowError("缺少复核结果，不允许定稿交付")
    return {
        "stage": "deliver",
        "stage_label": "定稿交付",
        "gate_passed": True,
        "review_passed": bool(review and review.get("passed")),
        "review_skipped": review is None,
        "package_ref": f"{context.workflow.tenant_id}/{context.workflow.task_id}"
                       f"#{context.workflow.run_id}",
    }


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


def condition_bid_review_enabled(context: WorkflowNodeContext) -> bool:
    """复核闸门开关：`input.review_required` 显式为 false 时跳过复核（免复核项目）。"""
    value = context.workflow.input.get("review_required")
    return True if value is None else bool(value)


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
        "name": "identity.resolve_principal",
        "label": "解析身份桥主体",
        "description": "解析当前 legacy 用户在目标租户下绑定的 TenantUser 身份（principal_id / status）；未绑定返回 resolved=False。供下游 Agent 工具节点作为身份上下文。",
        "category": "身份",
    },
    {
        "name": "agent.invoke_tool",
        "label": "调用 Agent 工具",
        "description": "以身份桥解析出的 TenantUser 主体调用 Agent 已声明的工具（config: agent_id / tool_name / arguments）。arguments 支持 server-owned 绑定占位符 {\"$bind\": \"input.x\" | \"dependencies.<node>.output.y\"}（仅限该两棵根，无表达式/模板），执行前解析并过 JSON Schema。未绑定主体一律拒绝；权限/范围/写操作确认等门禁失败则该节点 FAILED。",
        "category": "Agent",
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
    {
        "name": "bid.stage.initiate",
        "label": "投标·立项",
        "description": "校验投标项目基础信息（project_id / project_name / owner）齐备，缺项即失败。",
        "category": "投标",
        "stage_index": 1,
    },
    {
        "name": "bid.stage.parse",
        "label": "投标·解析",
        "description": "把 input.tender_text 解析为结构化要点，空文本即失败。",
        "category": "投标",
        "stage_index": 2,
    },
    {
        "name": "bid.stage.select",
        "label": "投标·选型",
        "description": "对 input.candidates 按得分确定性排序并取 Top N，无候选即失败。",
        "category": "投标",
        "stage_index": 3,
    },
    {
        "name": "bid.stage.quote",
        "label": "投标·报价",
        "description": "按 input.items 确定性测算成本 / 报价 / 毛利（到分），空清单即失败。",
        "category": "投标",
        "stage_index": 4,
    },
    {
        "name": "bid.stage.draft",
        "label": "投标·出稿",
        "description": "组装方案大纲并汇总上游选型 / 报价摘要。",
        "category": "投标",
        "stage_index": 5,
    },
    {
        "name": "bid.stage.review",
        "label": "投标·复核",
        "description": "复核闸门：上游结果齐备 + 报价有效 + 复核清单全通过，否则失败阻断交付。",
        "category": "投标",
        "stage_index": 6,
    },
    {
        "name": "bid.stage.deliver",
        "label": "投标·定稿交付",
        "description": "交付闸门：复核通过或按规则免复核才放行，否则失败（fail closed）。",
        "category": "投标",
        "stage_index": 7,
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
    {
        "name": "bid.review.enabled",
        "label": "投标·需要复核",
        "description": "默认执行复核；仅当运行入参 input.review_required 显式为 false 时跳过（免复核项目）。",
    },
)

_ACTIONS = {
    "input.echo": action_input_echo,
    "context.info": action_context_info,
    "text.uppercase": action_text_uppercase,
    "text.length": action_text_length,
    "merge.dependencies": action_merge_dependencies,
    "assert.required": action_assert_required,
    "bid.stage.initiate": action_bid_initiate,
    "bid.stage.parse": action_bid_parse,
    "bid.stage.select": action_bid_select,
    "bid.stage.quote": action_bid_quote,
    "bid.stage.draft": action_bid_draft,
    "bid.stage.review": action_bid_review,
    "bid.stage.deliver": action_bid_deliver,
}

_CONDITIONS = {
    "always": condition_always,
    "input.flag": condition_input_flag,
    "has.dependencies": condition_has_dependencies,
    "bid.review.enabled": condition_bid_review_enabled,
}


def action_names() -> tuple[str, ...]:
    return tuple(_ACTIONS)


def condition_names() -> tuple[str, ...]:
    return tuple(_CONDITIONS)


def build_registry(
    principal_resolver: Optional[PrincipalResolver] = None,
    tool_invoker: Optional[AgentToolInvoker] = None,
) -> WorkflowRegistry:
    """构造已装配动作 / 条件的注册中心（每次调用返回独立实例）。

    principal_resolver 可选：注入后注册 ``identity.resolve_principal`` 动作，使工作流
    节点可在运行时解析当前 legacy 用户在目标租户下绑定的 TenantUser 身份。不传则动作
    返回 ``principal_resolver_not_configured``（fail-closed 占位，不抛异常）。

    tool_invoker 可选（Phase 10.4-F）：注入后注册 ``agent.invoke_tool`` 动作，使工作流
    节点可以已解析的 principal 身份调用 Agent 工具。不传则动作返回
    ``agent_tool_invoker_not_configured``。
    """
    registry = WorkflowRegistry()
    for name, action in _ACTIONS.items():
        registry.register_action(name, action)
    for name, condition in _CONDITIONS.items():
        registry.register_condition(name, condition)
    registry.register_action(
        "identity.resolve_principal",
        _make_resolve_principal_action(principal_resolver),
    )
    registry.register_action(
        "agent.invoke_tool",
        _make_invoke_tool_action(principal_resolver, tool_invoker),
    )
    return registry
