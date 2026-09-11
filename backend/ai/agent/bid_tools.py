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
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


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
        self._scope(ctx)
        rows = []
        total_cost = Decimal("0")
        total_quote = Decimal("0")
        for index, item in enumerate(ctx.arguments["items"]):
            quantity = Decimal(str(item["quantity"]))
            unit_cost = Decimal(str(item["unit_cost"]))
            unit_price = Decimal(str(item.get("unit_price", item["unit_cost"])))
            line_cost = _money(quantity * unit_cost)
            line_quote = _money(quantity * unit_price)
            total_cost += line_cost
            total_quote += line_quote
            rows.append({
                "index": index,
                "name": item.get("name", ""),
                "quantity": float(quantity),
                "line_cost": float(line_cost),
                "line_quote": float(line_quote),
            })
        total_cost = _money(total_cost)
        total_quote = _money(total_quote)
        gross_profit = _money(total_quote - total_cost)
        margin = (_money(gross_profit / total_quote * Decimal("100"))
                  if total_quote else Decimal("0.00"))
        return {
            "items": rows,
            "estimated_cost": float(total_cost),
            "current_quote": float(total_quote),
            "gross_profit": float(gross_profit),
            "gross_margin": float(margin),
            "currency": ctx.arguments.get("currency", "CNY"),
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
