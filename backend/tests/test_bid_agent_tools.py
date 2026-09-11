"""V1.0-44 / Phase 9.2 — 投标场景工具集。"""
from __future__ import annotations

import inspect
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import enterprise
import job
import rbac
import task_package
import tenant
from ai.agent import (
    AgentToolAuthorizationError,
    AgentToolConfirmationRequiredError,
    AgentToolExecutionContext,
)
from ai.agent.bid_tools import (
    BID_TOOL_NAMES,
    bid_tool_definitions,
    build_bid_agent_runtime,
)


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    session = Session()
    yield session
    session.close()
    tmp_engine.dispose()


def make_scope(db, code="t1", *, read=True, write=True, products=None):
    rbac.ensure_system_rbac(db)
    current_tenant = tenant.create_tenant(db, code, f"租户{code}")
    org = tenant.create_organization(db, current_tenant.id, f"org-{code}", "部门")
    user = tenant.create_tenant_user(
        db, current_tenant.id, f"user-{code}", "pw123456")
    role = rbac.create_role(db, current_tenant.id, f"agent-{code}", "Agent Operator")
    if read:
        rbac.assign_permission_to_role(db, role.id, "project.read")
    if write:
        rbac.assign_permission_to_role(db, role.id, "project.write")
    tenant.add_membership(
        db, current_tenant.id, org.id, user.id, role_code=role.code)
    project = enterprise.create_biz_project(
        db, current_tenant.id, f"项目-{code}", code=f"P-{code}")
    package = task_package.create_task_package(
        db,
        current_tenant.id,
        project_id=project.id,
        agent="bid-assistant",
        objective="投标辅助",
        task_id=f"task-{code}",
        allowed_context={"products": products or []},
    )
    return current_tenant, user, project, package


def call(scope, tool_name, arguments, **overrides):
    current_tenant, user, _project, package = scope
    values = {
        "agent_id": "bid-assistant",
        "tool_name": tool_name,
        "arguments": arguments,
        "tenant_id": current_tenant.id,
        "user_id": user.id,
        "task_id": package.task_id,
    }
    values.update(overrides)
    return AgentToolExecutionContext(**values)


class TestBidToolDefinitions:

    def test_four_tools_have_stable_names_and_boundaries(self):
        definitions = {item.name: item for item in bid_tool_definitions()}
        assert set(definitions) == BID_TOOL_NAMES
        assert definitions["bid.project.lookup"].permission == "project.read"
        assert definitions["bid.product.search"].permission == "project.read"
        assert definitions["bid.cost.calculate"].permission == "project.read"
        assert definitions["bid.task.create"].permission == "project.write"
        assert definitions["bid.task.create"].risk.value == "write"

    def test_adapter_has_no_query_or_sql_execution(self):
        import ai.agent.bid_tools as module
        source = inspect.getsource(module)
        assert ".query(" not in source
        assert ".execute(" not in source
        assert "SELECT " not in source.upper()


class TestBidReadTools:

    def test_project_lookup_uses_real_scoped_business_service(self, db):
        scope = make_scope(db)
        runtime = build_bid_agent_runtime(db)
        result = runtime.execute_tool(call(
            scope, "bid.project.lookup", {"project_id": scope[2].id}))
        assert result["project"]["id"] == scope[2].id
        assert result["project"]["tenant_id"] == scope[0].id

    def test_project_outside_task_scope_is_rejected(self, db):
        scope = make_scope(db)
        other = enterprise.create_biz_project(db, scope[0].id, "未授权项目")
        runtime = build_bid_agent_runtime(db)
        with pytest.raises(task_package.TaskPackageError, match="Task Scope"):
            runtime.execute_tool(call(
                scope, "bid.project.lookup", {"project_id": other.id}))

    def test_product_search_only_returns_package_allowlist(self, db):
        products = [
            {"id": "p1", "name": "安全网关", "brand": "Alpha"},
            {"id": "p2", "name": "存储阵列", "brand": "Beta"},
        ]
        scope = make_scope(db, products=products)
        runtime = build_bid_agent_runtime(db)
        result = runtime.execute_tool(call(
            scope, "bid.product.search", {"query": "网关", "limit": 10}))
        assert result == {"products": [products[0]], "count": 1}

    def test_cross_tenant_task_scope_is_rejected(self, db):
        scope_a = make_scope(db, "a")
        scope_b = make_scope(db, "b")
        runtime = build_bid_agent_runtime(db)
        ctx = call(scope_b, "bid.product.search", {}, task_id=scope_a[3].task_id)
        with pytest.raises(task_package.TaskPackageError, match="未授权"):
            runtime.execute_tool(ctx)

    def test_task_scope_bound_to_different_agent_is_rejected(self, db):
        scope = make_scope(db)
        scope[3].agent = "another-agent"
        db.commit()
        runtime = build_bid_agent_runtime(db)
        with pytest.raises(task_package.TaskPackageError, match="当前 Agent"):
            runtime.execute_tool(call(scope, "bid.product.search", {}))

    def test_rbac_denial_happens_before_business_handler(self, db):
        scope = make_scope(db, read=False, write=False)
        runtime = build_bid_agent_runtime(db)
        with pytest.raises(AgentToolAuthorizationError):
            runtime.execute_tool(call(
                scope, "bid.project.lookup", {"project_id": scope[2].id}))


class TestBidCostTool:

    def test_cost_calculation_is_deterministic_and_rounded(self, db):
        scope = make_scope(db)
        runtime = build_bid_agent_runtime(db)
        result = runtime.execute_tool(call(scope, "bid.cost.calculate", {
            "currency": "CNY",
            "items": [
                {"name": "设备", "quantity": 3, "unit_cost": 10.005,
                 "unit_price": 15.555},
                {"name": "服务", "quantity": 2, "unit_cost": 20,
                 "unit_price": 30},
            ],
        }))
        assert result["estimated_cost"] == 70.02
        assert result["current_quote"] == 106.67
        assert result["gross_profit"] == 36.65
        assert result["gross_margin"] == 34.36
        assert result["currency"] == "CNY"


class TestBidTaskWriteTool:

    def test_create_task_fails_closed_without_human_confirmation(self, db):
        scope = make_scope(db)
        runtime = build_bid_agent_runtime(db)
        ctx = call(scope, "bid.task.create", {"objective": "复核技术方案"})
        with pytest.raises(AgentToolConfirmationRequiredError):
            runtime.execute_tool(ctx)
        assert job.list_jobs(db, scope[0].id) == []

    def test_confirmed_create_writes_pending_job_not_final(self, db):
        scope = make_scope(db)
        runtime = build_bid_agent_runtime(
            db,
            confirmation_verifier=lambda definition, ctx: (
                definition.name == "bid.task.create"
                and ctx.confirmation_ref == "accept-verified"
            ),
        )
        ctx = call(
            scope,
            "bid.task.create",
            {"objective": "复核技术方案", "capability": "solution_review",
             "priority": 5},
            confirmation_ref="accept-verified",
        )
        result = runtime.execute_tool(ctx)
        created = job.get_job(db, result["job_id"])
        payload = json.loads(created.input_json)
        assert created.status == "pending"
        assert payload == {
            "objective": "复核技术方案",
            "project_id": scope[2].id,
            "source_task_id": scope[3].task_id,
        }
        assert result["final"] is False
