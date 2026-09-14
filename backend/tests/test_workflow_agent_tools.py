"""Phase 10.4-F — 工作流节点调用 Agent 工具（身份桥主体 + 安全门禁）。

覆盖：
- 节点级 config 解析：合法 / 非法一律拒绝（内核与 HTTP 面）
- agent.invoke_tool：成功时把 **principal_id（TenantUser 主键）** 传入工具
- fail closed：无 resolver / 主体未绑定 / 无 invoker / config 非法 —— 均不调用工具
- 工具侧门禁失败（权限 / 写操作未确认）→ 节点 FAILED 且整跑 not succeeded
  （杜绝"门禁拒绝却报整跑成功"）
- AgentToolBridge：真实 AgentRuntime + 真实工具注册中心，校验执行上下文身份

隔离：独立内存 SQLite + StaticPool，绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
import main as app_main
from agent_tool_bridge import AgentToolBridge
from ai.agent import (
    AgentDefinition,
    AgentRuntime,
    AgentToolAuthorizationError,
    AgentToolConfirmationRequiredError,
    AgentToolDefinition,
    AgentToolError,
    AgentToolRegistry,
    AgentToolRisk,
)
from workflow import (
    WorkflowDefinition,
    WorkflowDefinitionError,
    WorkflowEngine,
    WorkflowExecutionContext,
    WorkflowNode,
)
from workflow_runtime import ACTION_SPECS, AgentToolInvoker, build_registry


# --------------------------------------------------------------------------- #
# 测试替身（仅用于注入抽象；断言仍针对真实行为）
# --------------------------------------------------------------------------- #

class _Resolver:
    def __init__(self, value):
        self.value = value

    def resolve(self, user_id, tenant_id):
        return self.value


class _Invoker:
    def __init__(self, result=None, error=None):
        self.result = result if result is not None else {"ok": True}
        self.error = error
        self.calls: list[dict] = []

    def invoke(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.result


def _run(config, resolver=None, invoker=None):
    registry = build_registry(resolver, invoker)
    definition = WorkflowDefinition(
        "wf-agent", "wf-agent",
        (WorkflowNode("n1", "agent.invoke_tool", config=config),),
    )
    context = WorkflowExecutionContext(
        tenant_id=1, user_id=2, task_id="workflow:wf-agent", trace_id="trace-1")
    return WorkflowEngine(registry).execute(definition, context)


VALID_CONFIG = {"agent_id": "bid-assistant",
                "tool_name": "bid.project.lookup",
                "arguments": {"keyword": "x"}}


# --------------------------------------------------------------------------- #
# 节点级 config（内核）
# --------------------------------------------------------------------------- #

class TestNodeConfig:

    def test_config_defaults_to_empty_dict(self):
        assert WorkflowNode("a", "input.echo").config == {}

    def test_config_accepts_dict(self):
        node = WorkflowNode("a", "input.echo", config={"k": 1})
        assert node.config == {"k": 1}

    def test_non_dict_config_rejected(self):
        with pytest.raises(WorkflowDefinitionError):
            WorkflowNode("a", "input.echo", config=["not", "a", "dict"])

    def test_non_string_keys_rejected(self):
        with pytest.raises(WorkflowDefinitionError):
            WorkflowNode("a", "input.echo", config={1: "x"})


# --------------------------------------------------------------------------- #
# agent.invoke_tool 动作
# --------------------------------------------------------------------------- #

class TestInvokeToolAction:

    def test_invoke_passes_resolved_principal(self):
        resolver = _Resolver({"id": 77, "status": "active"})
        invoker = _Invoker()
        result = _run(VALID_CONFIG, resolver, invoker)

        node = result.nodes[0]
        assert node.status.value == "completed", node.error
        assert node.output["invoked"] is True
        assert node.output["principal_id"] == 77
        assert node.output["result"] == {"ok": True}

        assert len(invoker.calls) == 1
        call = invoker.calls[0]
        assert call["principal_id"] == 77          # TenantUser 主键，非 legacy User.id
        assert call["tenant_id"] == 1
        assert call["task_id"] == "workflow:wf-agent"
        assert call["trace_id"] == "trace-1"
        assert call["agent_id"] == "bid-assistant"
        assert call["tool_name"] == "bid.project.lookup"
        assert call["arguments"] == {"keyword": "x"}

    def test_no_resolver_fails_closed_without_invoking(self):
        invoker = _Invoker()
        result = _run(VALID_CONFIG, None, invoker)
        assert result.nodes[0].output["invoked"] is False
        assert result.nodes[0].output["reason"] == "principal_resolver_not_configured"
        assert invoker.calls == []

    def test_unbound_principal_fails_closed_without_invoking(self):
        invoker = _Invoker()
        result = _run(VALID_CONFIG, _Resolver(None), invoker)
        assert result.nodes[0].output["invoked"] is False
        assert result.nodes[0].output["reason"] == "no_bound_tenant_user"
        assert invoker.calls == []

    def test_principal_without_id_fails_closed(self):
        invoker = _Invoker()
        result = _run(VALID_CONFIG, _Resolver({"id": None, "status": "active"}), invoker)
        assert result.nodes[0].output["reason"] == "no_bound_tenant_user"
        assert invoker.calls == []

    def test_no_invoker_fails_closed(self):
        result = _run(VALID_CONFIG, _Resolver({"id": 77, "status": "active"}), None)
        assert result.nodes[0].output["invoked"] is False
        assert result.nodes[0].output["reason"] == "agent_tool_invoker_not_configured"

    @pytest.mark.parametrize("config", [
        {},
        {"tool_name": "t", "arguments": {}},
        {"agent_id": "a", "arguments": {}},
        {"agent_id": "  ", "tool_name": "t"},
        {"agent_id": "a", "tool_name": "t", "arguments": "not-a-dict"},
    ])
    def test_invalid_config_fails_closed(self, config):
        invoker = _Invoker()
        result = _run(config, _Resolver({"id": 77, "status": "active"}), invoker)
        assert result.nodes[0].output["invoked"] is False
        assert result.nodes[0].output["reason"] == "invalid_tool_config"
        assert invoker.calls == []

    def test_tool_gate_failure_marks_node_failed_and_run_not_succeeded(self):
        """门禁拒绝必须让节点 FAILED，而不是"完成但未调用"的假成功。"""
        invoker = _Invoker(error=AgentToolAuthorizationError("无权限调用工具"))
        result = _run(VALID_CONFIG, _Resolver({"id": 77, "status": "active"}), invoker)
        assert result.nodes[0].status.value == "failed"
        assert result.succeeded is False

    def test_action_registered_in_specs(self):
        names = {spec["name"] for spec in ACTION_SPECS}
        assert "agent.invoke_tool" in names
        spec = next(s for s in ACTION_SPECS if s["name"] == "agent.invoke_tool")
        assert spec["label"] and spec["description"]


# --------------------------------------------------------------------------- #
# 装配层边界
# --------------------------------------------------------------------------- #

class TestAssemblyBoundary:

    def test_workflow_runtime_does_not_import_agent_or_data_layer(self):
        """按 AST 解析真实 import（不误判注释/文档串里的模块名）。"""
        import ast
        import pathlib

        source = (pathlib.Path(__file__).resolve().parents[1]
                  / "workflow_runtime.py").read_text(encoding="utf-8")
        imported: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)

        forbidden_roots = ("models", "database", "identity_bridge", "sqlalchemy",
                           "agent_tool_bridge", "ai", "ai.agent")
        for module in sorted(imported):
            assert not module.split(".")[0] in {"models", "database",
                                                "identity_bridge", "sqlalchemy",
                                                "agent_tool_bridge", "ai"}, \
                f"workflow_runtime 不应依赖 {module}"
        assert imported.isdisjoint(forbidden_roots)

    def test_invoker_protocol_is_runtime_checkable(self):
        assert isinstance(AgentToolBridge(_empty_runtime()), AgentToolInvoker)


def _empty_runtime() -> AgentRuntime:
    runtime = AgentRuntime(tool_registry=AgentToolRegistry())
    runtime.register(AgentDefinition(
        agent_id="demo-agent", name="demo", description="demo",
        tool_names=frozenset()))
    return runtime


# --------------------------------------------------------------------------- #
# AgentToolBridge（真实 AgentRuntime + 真实工具注册中心）
# --------------------------------------------------------------------------- #

def _build_runtime(tool_definition, handler, *, authorizer=None,
                   confirmation_verifier=None) -> AgentRuntime:
    registry = AgentToolRegistry()
    registry.register(tool_definition, handler)
    runtime = AgentRuntime(
        tool_registry=registry,
        tool_authorizer=authorizer or (lambda definition, ctx: True),
        tool_confirmation_verifier=confirmation_verifier,
    )
    runtime.register(AgentDefinition(
        agent_id="bid-assistant", name="助手", description="demo",
        tool_names=frozenset({tool_definition.name})))
    return runtime


class TestAgentToolBridge:

    def test_bridge_builds_context_with_principal_identity(self):
        seen = {}

        def handler(ctx):
            seen["user_id"] = ctx.user_id
            seen["tenant_id"] = ctx.tenant_id
            seen["task_id"] = ctx.task_id
            seen["trace_id"] = ctx.trace_id
            seen["arguments"] = ctx.arguments
            return {"project": "p1"}

        definition = AgentToolDefinition(
            name="demo.read",
            description="只读查询",
            input_schema={"type": "object",
                          "properties": {"q": {"type": "string"}},
                          "additionalProperties": False},
            permission="demo:read",
            risk=AgentToolRisk.READ,
        )
        runtime = _build_runtime(definition, handler)
        bridge = AgentToolBridge(runtime)

        out = bridge.invoke(
            agent_id="bid-assistant", tool_name="demo.read",
            arguments={"q": "abc"}, tenant_id=9,
            principal_id=4242, task_id="workflow:wf", trace_id="tr-1")

        assert out == {"project": "p1"}
        assert seen["user_id"] == 4242        # RBAC 主体 = TenantUser 主键
        assert seen["tenant_id"] == 9
        assert seen["task_id"] == "workflow:wf"
        assert seen["trace_id"] == "tr-1"
        assert seen["arguments"] == {"q": "abc"}

    def test_write_tool_without_confirmation_fails_closed(self):
        definition = AgentToolDefinition(
            name="demo.write",
            description="写操作",
            input_schema={"type": "object", "properties": {},
                          "additionalProperties": False},
            permission="demo:write",
            risk=AgentToolRisk.WRITE,
        )
        runtime = _build_runtime(definition, lambda ctx: {"done": True})
        bridge = AgentToolBridge(runtime)

        with pytest.raises(AgentToolConfirmationRequiredError):
            bridge.invoke(agent_id="bid-assistant", tool_name="demo.write",
                          arguments={}, tenant_id=9, principal_id=4242,
                          task_id="workflow:wf")

    def test_authorizer_denial_propagates(self):
        definition = AgentToolDefinition(
            name="demo.read",
            description="只读查询",
            input_schema={"type": "object", "properties": {},
                          "additionalProperties": False},
            permission="demo:read",
            risk=AgentToolRisk.READ,
        )
        runtime = _build_runtime(
            definition, lambda ctx: {"leaked": True},
            authorizer=lambda d, ctx: False)
        bridge = AgentToolBridge(runtime)

        with pytest.raises(AgentToolAuthorizationError):
            bridge.invoke(agent_id="bid-assistant", tool_name="demo.read",
                          arguments={}, tenant_id=9, principal_id=4242,
                          task_id="workflow:wf")

    @pytest.mark.parametrize("principal_id", [0, -1, "77", None])
    def test_invalid_principal_rejected(self, principal_id):
        runtime = _empty_runtime()
        bridge = AgentToolBridge(runtime)
        with pytest.raises(ValueError):
            bridge.invoke(agent_id="demo-agent", tool_name="t", arguments={},
                          tenant_id=1, principal_id=principal_id, task_id="task")

    def test_bridge_requires_agent_runtime(self):
        with pytest.raises(TypeError):
            AgentToolBridge(object())


# --------------------------------------------------------------------------- #
# HTTP 面：节点 config 校验（不信任前端输入）
# --------------------------------------------------------------------------- #

@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _auth(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _payload(node_overrides):
    return {
        "workflow_id": "wf-agent",
        "name": "agent 流程",
        "nodes": [dict({"node_id": "n1", "action": "agent.invoke_tool"},
                       **node_overrides)],
    }


class TestWorkflowAgentHttp:

    def test_non_dict_config_rejected_400(self, client):
        c, _db = client
        r = c.post("/api/workflow/validate",
                   json=_payload({"config": ["bad"]}), headers=_auth(c))
        assert r.status_code == 400, r.text
        assert "config" in r.json()["detail"]

    def test_oversized_config_rejected_400(self, client):
        c, _db = client
        r = c.post("/api/workflow/validate",
                   json=_payload({"config": {"blob": "x" * 3000}}),
                   headers=_auth(c))
        assert r.status_code == 400, r.text
        assert "config" in r.json()["detail"]

    def test_valid_config_accepted(self, client):
        c, _db = client
        r = c.post("/api/workflow/validate",
                   json=_payload({"config": VALID_CONFIG}), headers=_auth(c))
        assert r.status_code == 200, r.text
        assert r.json()["valid"] is True

    def test_run_without_binding_fails_closed(self, client):
        """真实链路：无身份绑定 → 工具绝不执行，节点如实返回未调用。"""
        c, _db = client
        r = c.post("/api/workflow/run",
                   json=_payload({"config": VALID_CONFIG}), headers=_auth(c))
        assert r.status_code == 200, r.text
        node = r.json()["nodes"][0]
        parsed = json.loads(node["output"]["json"])
        assert parsed["invoked"] is False
        assert parsed["reason"] == "no_bound_tenant_user"

    def test_agent_action_in_catalog(self, client):
        c, _db = client
        r = c.get("/api/workflow/catalog", headers=_auth(c))
        assert r.status_code == 200, r.text
        names = {a["name"] for a in r.json()["actions"]}
        assert "agent.invoke_tool" in names


# --------------------------------------------------------------------------- #
# Phase 10.4-G1 — 真实 AITaskPackage run scope（ADR 决策1）
# --------------------------------------------------------------------------- #

class TestRunScopeTaskPackage:

    def test_build_workflow_task_id_is_run_scoped(self):
        from workflow import build_workflow_task_id
        scope = build_workflow_task_id("wf-bid", "run-123")
        assert scope == "workflow:wf-bid:run-123"
        assert scope != "workflow:wf-bid"          # 不再是裸 workflow id
        # 不同 run → 不同 scope（不共用）
        assert build_workflow_task_id("wf-bid", "run-456") != scope

    def test_build_workflow_task_id_requires_non_empty(self):
        import pytest as _p
        from workflow import build_workflow_task_id, WorkflowError
        with _p.raises(WorkflowError):
            build_workflow_task_id("", "r1")
        with _p.raises(WorkflowError):
            build_workflow_task_id("wf", "")

    def test_run_creates_real_task_package_with_run_scope(self, client):
        """run 必须创建真实 AITaskPackage，scope=workflow:{wf}:{run}，且最小权限。"""
        c, db = client
        import task_package as tp
        payload = _payload({"config": VALID_CONFIG})
        r = c.post("/api/workflow/run", json=payload, headers=_auth(c))
        assert r.status_code == 200, r.text
        run_id = r.json()["run_id"]
        scope = f"workflow:wf-agent:{run_id}"
        # 真实 package 已入库，task_id == run scope
        pkg = tp.get_scoped_task_package(db, _tenant_of(db), scope)
        assert pkg.task_id == scope
        assert pkg.agent == ""                      # 最小权限：不绑定单一 Agent
        # allowed_context 无敏感字段且记 workflow 坐标
        ctx = json.loads(pkg.allowed_context)
        assert ctx.get("workflow_id") == "wf-agent"
        assert ctx.get("workflow_run_id") == run_id

    def test_two_runs_produce_distinct_scopes(self, client):
        """同一模板两次运行 → 两个不同 AITaskPackage（不共用 scope）。"""
        c, db = client
        payload = _payload({"config": VALID_CONFIG})
        h = _auth(c)
        r1 = c.post("/api/workflow/run", json=payload, headers=h)
        r2 = c.post("/api/workflow/run", json=payload, headers=h)
        assert r1.status_code == 200 and r2.status_code == 200
        assert r1.json()["run_id"] != r2.json()["run_id"]

    def test_context_info_reports_run_scoped_task_id(self, client):
        """context.info 节点应回显 run 级 scope（供链路核对真实 scope）。"""
        c, db = client
        payload = {
            "workflow_id": "wf-ctx", "name": "ctx",
            "nodes": [{"node_id": "n1", "action": "context.info"}],
        }
        r = c.post("/api/workflow/run", json=payload, headers=_auth(c))
        assert r.status_code == 200, r.text
        run_id = r.json()["run_id"]
        out = json.loads(r.json()["nodes"][0]["output"]["json"])
        assert out["task_id"] == f"workflow:wf-ctx:{run_id}"
        assert out["run_id"] == run_id


def _tenant_of(db):
    """返回首个租户 id（seed 默认用户 admin 归属租户 1）。"""
    from models import Tenant
    return db.query(Tenant).order_by(Tenant.id).first().id


# --------------------------------------------------------------------------- #
# Phase 10.4-G3 — server-owned 读工具参数绑定 DSL（ADR §5）
# --------------------------------------------------------------------------- #

class TestArgumentBinding:

    def test_bind_from_input_resolved(self):
        from workflow import WorkflowNode, WorkflowEngine
        resolver = _Resolver({"id": 9, "status": "active"})
        invoker = _Invoker()
        cfg = {"agent_id": "a", "tool_name": "t",
               "arguments": {"project_id": {"$bind": "input.project_id"}}}
        definition = WorkflowDefinition("wf-b", "wf-b",
                                        (WorkflowNode("n1", "agent.invoke_tool", config=cfg),))
        context = WorkflowExecutionContext(
            tenant_id=1, user_id=2, task_id="s", input={"project_id": 123})
        result = WorkflowEngine(build_registry(resolver, invoker)).execute(definition, context)
        assert result.nodes[0].status.value == "completed"
        assert invoker.calls[0]["arguments"] == {"project_id": 123}

    def test_bind_from_dependency_output_resolved(self):
        from workflow import WorkflowNode, WorkflowEngine
        resolver = _Resolver({"id": 9, "status": "active"})
        invoker = _Invoker()
        nodes = (
            WorkflowNode("src", "input.echo"),
            WorkflowNode("use", "agent.invoke_tool",
                         config={"agent_id": "a", "tool_name": "t",
                                 "arguments": {"q": {"$bind": "dependencies.src.output.input.keyword"}}},
                         depends_on=("src",)),
        )
        definition = WorkflowDefinition("wf-dep", "wf-dep", nodes)
        context = WorkflowExecutionContext(
            tenant_id=1, user_id=2, task_id="s", input={"keyword": "hello"})
        result = WorkflowEngine(build_registry(resolver, invoker)).execute(definition, context)
        use_node = result.get("use")
        assert use_node.status.value == "completed", use_node.error
        assert invoker.calls[0]["arguments"] == {"q": "hello"}

    def test_bind_rejects_unknown_root(self):
        from workflow import WorkflowNode, WorkflowEngine
        invoker = _Invoker()
        cfg = {"agent_id": "a", "tool_name": "t",
               "arguments": {"x": {"$bind": "system.secret"}}}
        definition = WorkflowDefinition("wf-x", "wf-x",
                                        (WorkflowNode("n1", "agent.invoke_tool", config=cfg),))
        context = WorkflowExecutionContext(tenant_id=1, user_id=2, task_id="s", input={})
        result = WorkflowEngine(build_registry(_Resolver({"id": 1, "status": "active"}), invoker)).execute(definition, context)
        assert result.nodes[0].status.value == "failed"      # fail closed
        assert result.succeeded is False
        assert invoker.calls == []

    def test_bind_missing_path_fails_closed(self):
        from workflow import WorkflowNode, WorkflowEngine
        invoker = _Invoker()
        cfg = {"agent_id": "a", "tool_name": "t",
               "arguments": {"x": {"$bind": "input.nonexistent.deep"}}}
        definition = WorkflowDefinition("wf-m", "wf-m",
                                        (WorkflowNode("n1", "agent.invoke_tool", config=cfg),))
        context = WorkflowExecutionContext(tenant_id=1, user_id=2, task_id="s", input={"a": 1})
        result = WorkflowEngine(build_registry(_Resolver({"id": 1, "status": "active"}), invoker)).execute(definition, context)
        assert result.nodes[0].status.value == "failed"
        assert invoker.calls == []

    def test_bind_missing_dependency_fails_closed(self):
        from workflow import WorkflowNode, WorkflowEngine
        invoker = _Invoker()
        cfg = {"agent_id": "a", "tool_name": "t",
               "arguments": {"x": {"$bind": "dependencies.ghost.output.y"}}}
        definition = WorkflowDefinition("wf-g", "wf-g",
                                        (WorkflowNode("n1", "agent.invoke_tool", config=cfg),))
        context = WorkflowExecutionContext(tenant_id=1, user_id=2, task_id="s", input={})
        result = WorkflowEngine(build_registry(_Resolver({"id": 1, "status": "active"}), invoker)).execute(definition, context)
        assert result.nodes[0].status.value == "failed"
        assert invoker.calls == []

    def test_literal_arguments_unchanged(self):
        """无占位符时字面量原样透传（既有行为零影响）。"""
        resolver = _Resolver({"id": 7, "status": "active"})
        invoker = _Invoker()
        result = _run(VALID_CONFIG, resolver, invoker)
        assert result.nodes[0].status.value == "completed"
        assert invoker.calls[0]["arguments"] == {"keyword": "x"}


# --------------------------------------------------------------------------- #
# Phase 10.4-G4 — write-tool 两步可信确认（ADR 决策2/3）
# --------------------------------------------------------------------------- #

WF_WRITE_TOOL = "bid.task.create"


def _wf_write_payload(run_id=None, node_overrides=None, node_id="w1"):
    config = {"agent_id": "bid-assistant", "tool_name": WF_WRITE_TOOL,
              "arguments": {"objective": "工作流两步确认创建任务"}}
    if node_overrides:
        config.update(node_overrides)
    payload = {
        "workflow_id": "wf-write", "name": "写确认流程",
        "nodes": [{"node_id": "w1", "action": "agent.invoke_tool",
                   "config": config}],
        "node_id": node_id,                      # 顶层：目标写节点（prepare/execute 读它）
    }
    if run_id is not None:
        payload["run_id"] = run_id
    return payload


def _prepare_workflow_write_principal(db):
    """给 seed admin 绑定 TenantUser + 授予 project.write（bid.task.create 权限）。

    注意：不预建 run scope —— prepare 端点应按最小权限服务端补建（决策1/G1）。
    """
    import rbac
    import tenant as tenant_mod
    from models import LegacyUserMembership, TenantUser, User
    admin = db.query(User).filter(User.username == "admin").first()
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id).one())
    tenant_user = db.query(TenantUser).filter(
        TenantUser.id == membership.tenant_user_id).first()
    if tenant_user is None:
        tenant_user = TenantUser(
            tenant_id=membership.tenant_id,
            username=f"tu-{admin.username}-{admin.id}",
            password_hash="x", status="active")
        db.add(tenant_user)
        db.flush()
        membership.tenant_user_id = tenant_user.id
        db.commit()
    rbac.ensure_system_rbac(db)
    org = tenant_mod.create_organization(db, membership.tenant_id, "wf-org", "部门")
    role = rbac.create_role(db, membership.tenant_id, "wf-writer", "WF Writer")
    rbac.assign_permission_to_role(db, role.id, "project.write")
    tenant_mod.add_membership(
        db, membership.tenant_id, org.id, tenant_user.id, role_code=role.code)
    return membership.tenant_id, tenant_user


class TestWorkflowConfirmation:

    def test_prepare_issues_bound_confirmation_and_builds_scope(self, client):
        """prepare：签发绑定 def_hash+run_id+node_id 的凭据，且服务端补建真实 run scope。"""
        import task_package as tp
        from models import AgentConfirmation
        c, db = client
        tenant_id, _tu = _prepare_workflow_write_principal(db)
        r = c.post("/api/workflow/confirmations/prepare",
                   json=_wf_write_payload(), headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "issued"
        assert body["tool_name"] == WF_WRITE_TOOL
        # 客户端只拿到不透明 confirmation_id，拿不到 workflow 坐标之外的写权限
        assert body["confirmation_id"]

        record = (db.query(AgentConfirmation)
                  .filter(AgentConfirmation.confirmation_id == body["confirmation_id"])
                  .one())
        run_id = record.workflow_run_id
        assert record.workflow_node_id == "w1"
        assert record.workflow_definition_hash            # 非空：绑定 DAG 哈希
        assert record.task_id == f"workflow:wf-write:{run_id}"
        # run scope 已被服务端补建（最小权限 agent=""）
        pkg = tp.get_scoped_task_package(db, tenant_id, record.task_id)
        assert pkg.agent == ""

    def test_prepare_rejects_non_tool_node(self, client):
        c, db = client
        _prepare_workflow_write_principal(db)
        payload = {"workflow_id": "wf-x", "name": "x",
                   "nodes": [{"node_id": "e1", "action": "input.echo"}]}
        r = c.post("/api/workflow/confirmations/prepare",
                   json=dict(payload, node_id="e1"), headers=_auth(c))
        assert r.status_code == 400, r.text

    def test_prepare_rejects_unknown_node_404(self, client):
        c, db = client
        _prepare_workflow_write_principal(db)
        r = c.post("/api/workflow/confirmations/prepare",
                   json=dict(_wf_write_payload(), node_id="ghost"),
                   headers=_auth(c))
        assert r.status_code == 404, r.text

    def test_prepare_requires_auth(self, client):
        c, _db = client
        r = c.post("/api/workflow/confirmations/prepare",
                   json=_wf_write_payload())
        assert r.status_code == 401

    def test_execute_happy_path_two_step(self, client):
        """两步：prepare 签发 → execute 只收 confirmation_id 重载快照执行写工具。"""
        import job
        from models import AgentConfirmation
        c, db = client
        _prepare_workflow_write_principal(db)
        headers = _auth(c)
        r1 = c.post("/api/workflow/confirmations/prepare",
                    json=_wf_write_payload(), headers=headers)
        assert r1.status_code == 200, r1.text
        body = r1.json()
        record = (db.query(AgentConfirmation)
                  .filter(AgentConfirmation.confirmation_id == body["confirmation_id"])
                  .one())
        run_id = record.workflow_run_id

        # execute：传完整 definition + node_id + run_id + confirmation_id
        r2 = c.post("/api/workflow/confirmations/execute",
                    json=dict(_wf_write_payload(run_id=run_id),
                              node_id="w1",
                              confirmation_id=body["confirmation_id"]),
                    headers=headers)
        assert r2.status_code == 200, r2.text
        out = r2.json()
        assert out["invoked"] is True
        assert out["final"] is False                  # 写工具只产 Recommendation
        assert out["node_id"] == "w1"
        assert out["run_id"] == run_id
        # 真实创建 pending Job（写工具的 Recommendation 载体）
        job_id = out["result"]["job_id"]
        assert db.query(job.AIJob).filter(job.AIJob.id == job_id).one().status == job.PENDING
        # 凭据已单次消费
        assert (db.query(AgentConfirmation)
                .filter(AgentConfirmation.confirmation_id == body["confirmation_id"])
                .one().status) == "consumed"

    def test_execute_missing_confirmation_fails_no_side_effect(self, client):
        """决策3：缺确认 → 拒绝且零写副作用（不创建 Job）。"""
        import job
        c, db = client
        _prepare_workflow_write_principal(db)
        headers = _auth(c)
        before = db.query(job.AIJob).count()
        r = c.post("/api/workflow/confirmations/execute",
                   json=dict(_wf_write_payload(run_id="run-ghost"),
                             node_id="w1", confirmation_id="deadbeef" * 4),
                   headers=headers)
        assert r.status_code in (400, 403), r.text
        assert db.query(job.AIJob).count() == before      # 零副作用

    def test_execute_rejects_run_id_tampering(self, client):
        """坐标篡改：把凭据挪到别的 run → 拒绝。"""
        import job
        from models import AgentConfirmation
        c, db = client
        _prepare_workflow_write_principal(db)
        headers = _auth(c)
        r1 = c.post("/api/workflow/confirmations/prepare",
                    json=_wf_write_payload(), headers=headers)
        body = r1.json()
        before = db.query(job.AIJob).count()
        # 用别的 run_id 执行同一凭据 → 坐标不一致拒绝
        r2 = c.post("/api/workflow/confirmations/execute",
                    json=dict(_wf_write_payload(run_id="run-TAMPERED"),
                              node_id="w1",
                              confirmation_id=body["confirmation_id"]),
                    headers=headers)
        assert r2.status_code == 403, r2.text
        assert db.query(job.AIJob).count() == before
        # 凭据仍是 issued（未被盗用消费）
        assert (db.query(AgentConfirmation)
                .filter(AgentConfirmation.confirmation_id == body["confirmation_id"])
                .one().status) == "issued"

    def test_execute_rejects_dag_tampering(self, client):
        """DAG 篡改：签发后改动节点 config → definition_hash 变化 → 拒绝。"""
        import job
        c, db = client
        _prepare_workflow_write_principal(db)
        headers = _auth(c)
        r1 = c.post("/api/workflow/confirmations/prepare",
                    json=_wf_write_payload(), headers=headers)
        body = r1.json()
        record_run = (db.query(__import__("models").AgentConfirmation)
                      .filter_by(confirmation_id=body["confirmation_id"]).one()
                      .workflow_run_id)
        before = db.query(job.AIJob).count()
        # 篡改 arguments（改动 DAG → def_hash 变化）
        tampered = _wf_write_payload(run_id=record_run,
                                     node_overrides={"arguments": {"objective": "被篡改的目标"}})
        r2 = c.post("/api/workflow/confirmations/execute",
                    json=dict(tampered, node_id="w1",
                              confirmation_id=body["confirmation_id"]),
                    headers=headers)
        assert r2.status_code == 403, r2.text
        assert db.query(job.AIJob).count() == before

    def test_execute_rejects_node_tampering(self, client):
        """坐标篡改：把凭据挪到同 DAG 的另一个写节点 → 拒绝。"""
        import job
        c, db = client
        _prepare_workflow_write_principal(db)
        headers = _auth(c)
        # 两个写节点的 DAG
        payload = _wf_write_payload()
        payload["nodes"].append({
            "node_id": "w2", "action": "agent.invoke_tool",
            "config": {"agent_id": "bid-assistant", "tool_name": WF_WRITE_TOOL,
                       "arguments": {"objective": "第二个写节点"}}})
        r1 = c.post("/api/workflow/confirmations/prepare",
                    json=dict(payload, node_id="w1"), headers=headers)
        assert r1.status_code == 200, r1.text
        body = r1.json()
        from models import AgentConfirmation
        run_id = (db.query(AgentConfirmation)
                  .filter_by(confirmation_id=body["confirmation_id"]).one()
                  .workflow_run_id)
        before = db.query(job.AIJob).count()
        # 用 w1 的凭据执行 w2 → 节点坐标不一致拒绝
        r2 = c.post("/api/workflow/confirmations/execute",
                    json=dict(payload, run_id=run_id, node_id="w2",
                              confirmation_id=body["confirmation_id"]),
                    headers=headers)
        assert r2.status_code == 403, r2.text
        assert db.query(job.AIJob).count() == before

    def test_execute_single_use(self, client):
        """凭据单次消费：第二次 execute 拒绝。"""
        from models import AgentConfirmation
        c, db = client
        _prepare_workflow_write_principal(db)
        headers = _auth(c)
        r1 = c.post("/api/workflow/confirmations/prepare",
                    json=_wf_write_payload(), headers=headers)
        body = r1.json()
        run_id = (db.query(AgentConfirmation)
                  .filter_by(confirmation_id=body["confirmation_id"]).one()
                  .workflow_run_id)
        exec_payload = dict(_wf_write_payload(run_id=run_id), node_id="w1",
                            confirmation_id=body["confirmation_id"])
        r2 = c.post("/api/workflow/confirmations/execute",
                    json=exec_payload, headers=headers)
        assert r2.status_code == 200, r2.text
        r3 = c.post("/api/workflow/confirmations/execute",
                    json=exec_payload, headers=headers)
        assert r3.status_code == 403, r3.text
