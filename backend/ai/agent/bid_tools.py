"""Phase 9.2 — 投标场景 Agent 工具。

所有持久化访问都委托既有业务服务；本适配层不构造查询或 SQL。
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

import enterprise
import job
import task_package
from rbac import has_permission

from .entities import AgentDefinition
from .runtime import AgentRuntime
from .tools import (
    AgentToolConfirmationVerifier,
    AgentToolDefinition,
    AgentToolExecutionContext,
    AgentToolRegistry,
    AgentToolRisk,
)


BID_TOOL_NAMES = frozenset({
    "bid.project.lookup",
    "bid.product.search",
    "bid.cost.calculate",
    "bid.task.create",
})


def _money(value: Decimal) -> Decimal:
    """金额舍入：**委托** canonical 定价引擎（AI 不是算术权威）。

    Phase 34.2：唯一算术权威下沉到 ``pricing_service``，此处仅保留同名薄封装，
    语义与 ``pricing_service.money`` 完全一致（ROUND_HALF_UP 到分）。
    """
    from pricing_service import money as _canonical_money
    return _canonical_money(value)


class BidAgentToolService:
    """四个投标工具的业务服务适配器。"""

    def __init__(self, db: Session) -> None:
        self._db = db

    def _scope(self, ctx: AgentToolExecutionContext):
        package = task_package.get_scoped_task_package(
            self._db, int(ctx.tenant_id), str(ctx.task_id))
        if package.agent and package.agent != ctx.agent_id:
            raise task_package.TaskPackageError("Task Scope 未授权给当前 Agent")
        return package

    def project_lookup(self, ctx: AgentToolExecutionContext) -> dict:
        package = self._scope(ctx)
        project_id = int(ctx.arguments["project_id"])
        if package.project_id != project_id:
            raise task_package.TaskPackageError("项目不在当前 Task Scope")
        project = enterprise.get_biz_project(self._db, project_id)
        if project.tenant_id != ctx.tenant_id:
            raise task_package.TaskPackageError("项目不在当前 Task Scope")
        return {"project": enterprise._biz_project_dict(project)}

    def product_search(self, ctx: AgentToolExecutionContext) -> dict:
        self._scope(ctx)
        products = task_package.list_allowed_products(
            self._db,
            int(ctx.tenant_id),
            str(ctx.task_id),
            query=ctx.arguments.get("query", ""),
            limit=ctx.arguments.get("limit", 20),
        )
        return {"products": products, "count": len(products)}

    def cost_calculate(self, ctx: AgentToolExecutionContext) -> dict:
        """成本/报价测算：**委托** canonical 定价引擎（AI_AS_ARITHMETIC_AUTHORITY=0）。

        Phase 34.2：本工具不再自带算术——唯一算术权威是 ``pricing_service``。
        工具只负责把 Task Scope 内的入参规整为引擎输入，并把引擎输出映射回
        既有工具契约（字段名与既有测试断言保持不变）。
        工具口径为「无税」（EXEMPT）：既有契约无税率入参，绝不静默假定税率。
        """
        from pricing_service import calculate as pricing_calculate
        self._scope(ctx)
        items = ctx.arguments["items"]
        if not isinstance(items, list) or not items:
            raise ValueError("items 必须是非空数组")
        engine_items = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("items 每一项都必须是对象")
            unit_cost = item.get("unit_cost")
            if unit_cost is None:
                raise ValueError("items 需要 quantity / unit_cost")
            engine_items.append({
                "name": item.get("name", ""),
                "quantity": item.get("quantity"),
                "unit_cost": unit_cost,
                "pricing_mode": "MANUAL",
                "unit_bid_price": item.get("unit_price", unit_cost),
            })
        result = pricing_calculate(
            {"currency": ctx.arguments.get("currency", "CNY"),
             "tax_mode": "EXEMPT", "default_tax_rate": 0},
            engine_items)
        rows = [{
            "index": index,
            "name": ln.get("name") or "",
            "quantity": float(Decimal(ln["quantity"])),
            "line_cost": float(Decimal(ln["line_cost_excl_tax"])),
            "line_quote": float(Decimal(ln["line_net_excl_tax"])),
        } for index, ln in enumerate(result["lines"])]
        totals = result["totals"]
        return {
            "items": rows,
            "estimated_cost": float(Decimal(totals["total_cost_excl_tax"])),
            "current_quote": float(Decimal(totals["total_excl_tax"])),
            "gross_profit": float(Decimal(totals["gross_profit"])),
            "gross_margin": float(Decimal(totals["margin_pct"])),
            "currency": totals["currency"],
        }

    def task_create(self, ctx: AgentToolExecutionContext) -> dict:
        package = self._scope(ctx)
        created = job.create_job(
            self._db,
            int(ctx.tenant_id),
            "agent_generated_task",
            capability=ctx.arguments.get("capability", ""),
            input_data={
                "objective": ctx.arguments["objective"],
                "project_id": package.project_id,
                "source_task_id": package.task_id,
            },
            priority=ctx.arguments.get("priority", 0),
        )
        return {
            "job_id": created.id,
            "status": created.status,
            "project_id": package.project_id,
            "final": False,
        }


def bid_tool_definitions() -> tuple[AgentToolDefinition, ...]:
    """返回稳定、Provider 中立的四个投标工具定义。"""
    return (
        AgentToolDefinition(
            name="bid.project.lookup",
            description="读取当前 Task Scope 授权的投标项目",
            permission="project.read",
            input_schema={
                "type": "object",
                "properties": {"project_id": {"type": "integer", "minimum": 1}},
                "required": ["project_id"],
                "additionalProperties": False,
            },
        ),
        AgentToolDefinition(
            name="bid.product.search",
            description="搜索当前 Task Package 明确授权的产品引用",
            permission="project.read",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "maxLength": 100},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                },
                "additionalProperties": False,
            },
        ),
        AgentToolDefinition(
            name="bid.cost.calculate",
            description="按数量、成本单价和投标单价确定性测算成本与毛利",
            permission="project.read",
            input_schema={
                "type": "object",
                "properties": {
                    "currency": {"type": "string", "enum": ["CNY"]},
                    "items": {
                        "type": "array", "minItems": 1, "maxItems": 200,
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string", "maxLength": 200},
                                "quantity": {"type": "number", "exclusiveMinimum": 0},
                                "unit_cost": {"type": "number", "minimum": 0},
                                "unit_price": {"type": "number", "minimum": 0},
                            },
                            "required": ["quantity", "unit_cost"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["items"],
                "additionalProperties": False,
            },
        ),
        AgentToolDefinition(
            name="bid.task.create",
            description="经人工确认后为当前授权项目创建 pending AI Job",
            permission="project.write",
            risk=AgentToolRisk.WRITE,
            input_schema={
                "type": "object",
                "properties": {
                    "objective": {"type": "string", "minLength": 1, "maxLength": 1000},
                    "capability": {"type": "string", "maxLength": 100},
                    "priority": {"type": "integer", "minimum": -100, "maximum": 100},
                },
                "required": ["objective"],
                "additionalProperties": False,
            },
        ),
    )


def build_bid_tool_registry(db: Session) -> AgentToolRegistry:
    service = BidAgentToolService(db)
    handlers = {
        "bid.project.lookup": service.project_lookup,
        "bid.product.search": service.product_search,
        "bid.cost.calculate": service.cost_calculate,
        "bid.task.create": service.task_create,
    }
    registry = AgentToolRegistry()
    for definition in bid_tool_definitions():
        registry.register(definition, handlers[definition.name])
    return registry


def build_bid_agent_definition(agent_id: str = "bid-assistant") -> AgentDefinition:
    return AgentDefinition(
        agent_id=agent_id,
        name="投标场景助手",
        description="在明确租户、权限和 Task Scope 内调用投标业务工具",
        tool_names=BID_TOOL_NAMES,
    )


def build_bid_agent_runtime(
    db: Session,
    confirmation_verifier: Optional[AgentToolConfirmationVerifier] = None,
) -> AgentRuntime:
    """装配真实业务服务与 RBAC；写工具无确认器时保持 fail closed。"""
    runtime = AgentRuntime(
        tool_registry=build_bid_tool_registry(db),
        tool_authorizer=lambda definition, ctx: has_permission(
            db, int(ctx.tenant_id), int(ctx.user_id), definition.permission),
        tool_confirmation_verifier=confirmation_verifier,
    )
    runtime.register(build_bid_agent_definition())
    return runtime
