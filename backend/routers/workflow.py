"""Phase 10.2 / 10.3 / 10.4-G — 可视化流程编排 HTTP 面。

10.1 引擎是纯编排内核、没有 HTTP 面；10.2 为「可视化编排」补上动作目录、
服务端 DAG 校验与确定性试运行；10.3 在此基础上补上**投标流程模板**：

- GET  /api/workflow/catalog                        —— 可用动作 / 条件目录
- POST /api/workflow/validate                       —— 服务端 DAG 校验
- POST /api/workflow/run                            —— 确定性试运行
- GET  /api/workflow/templates                      —— 投标流程模板目录（10.3）
- POST /api/workflow/templates/{id}/instantiate     —— 服务端实例化模板（10.3）

【红线】
- 定义体**不落库**（不改任何 schema）；请求体中的定义**不被信任**，
  一律经 10.1 引擎重新构造 `WorkflowDefinition` 校验通过后才运行——
  前端无法绕过服务端校验。
- 模板实例化同样**服务端权威**：调用方只能指定 workflow_id 与 name，
  节点结构由服务端蓝图决定，不能借模板注入自定义 DAG。
- 执行上下文的 tenant / user 身份取自**服务端会话与租户成员关系**，
  请求体里的任何身份字段一律忽略，杜绝跨租户伪造。
- 节点动作 / 条件只能来自 `workflow_runtime` 的可信注册表；未注册动作直接 400。
- 试运行是纯内存、无副作用：不写数据库、不调外部 HTTP / Provider / MCP。
- 模板的 `tool_binding` 只是**声明**；执行 Agent 工具需要可信的 legacy User ↔
  TenantUser 身份桥（Phase 9.3 BLOCKER），属 Phase 10.4，本阶段不执行。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_tool_bridge import build_workflow_agent_bridge
from ai.agent import AgentToolError
from auth import require_password_current
from database import get_db
from identity_bridge import DbPrincipalResolver
import bid_workflow
from legacy_tenant_http import require_legacy_tenant
from agent_confirmation import (
    AgentConfirmationInputError,
    AgentConfirmationRejectedError,
    consume_workflow_confirmation,
    issue_confirmation,
    load_workflow_confirmation,
)
from agent_console import (
    AgentCatalogNotFoundError,
    PrincipalNotBoundError,
)
from workflow import (
    WorkflowDefinition,
    WorkflowDefinitionError,
    WorkflowEngine,
    WorkflowExecutionContext,
    WorkflowNode,
    WorkflowNodeContext,
    WorkflowRegistrationError,
    build_workflow_task_id,
)
import task_package as task_package_service
from workflow_runtime import (
    ACTION_SPECS,
    CONDITION_SPECS,
    MAX_INPUT_CHARS,
    build_registry,
)

def _audit(db: Session, tenant_id: int, user, *, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 46：工作流运行/确认写副作用审计。

    只记录「谁在哪个租户跑了哪个工作流/节点」，不记录 input 内容与工具参数
    （参数可能含业务敏感数据；快照与哈希已在确认凭据中，按需关联）。
    """
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type="workflow_run", action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


router = APIRouter(prefix="/api/workflow", tags=["workflow"])

MAX_NODES = 50
OUTPUT_PREVIEW_CHARS = 2000
# 节点级参数上限（与 MAX_INPUT_CHARS 同语义：防超大负载进引擎）
MAX_NODE_CONFIG_CHARS = 2000


# --------------------------------------------------------------------------- #
# 请求体解析与校验（不信任前端输入）
# --------------------------------------------------------------------------- #

def _parse_definition(payload: Any) -> WorkflowDefinition:
    """把不可信请求体解析为引擎定义；任何非法输入一律 400，绝不 500。"""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")

    raw_nodes = payload.get("nodes")
    if not isinstance(raw_nodes, list):
        raise HTTPException(status_code=400, detail="nodes 必须是数组")
    if not raw_nodes:
        raise HTTPException(status_code=400, detail="workflow 至少需要一个节点")
    if len(raw_nodes) > MAX_NODES:
        raise HTTPException(status_code=400, detail=f"节点数超过上限 {MAX_NODES}")

    nodes: list[WorkflowNode] = []
    try:
        for index, item in enumerate(raw_nodes, start=1):
            if not isinstance(item, dict):
                raise HTTPException(status_code=400, detail=f"第 {index} 个节点必须是对象")
            node_id = item.get("node_id")
            action = item.get("action")
            if not isinstance(node_id, str) or not node_id.strip():
                raise HTTPException(status_code=400, detail=f"第 {index} 个节点缺少合法 node_id")
            if not isinstance(action, str) or not action.strip():
                raise HTTPException(status_code=400, detail=f"节点 {node_id} 缺少合法 action")

            raw_deps = item.get("depends_on")
            if raw_deps is None:
                raw_deps = []
            if not isinstance(raw_deps, list) or any(
                not isinstance(dep, str) or not dep.strip() for dep in raw_deps
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"节点 {node_id} 的 depends_on 必须是字符串数组")

            condition = item.get("condition")
            if condition is None or (isinstance(condition, str) and not condition.strip()):
                condition = None
            elif not isinstance(condition, str):
                raise HTTPException(
                    status_code=400, detail=f"节点 {node_id} 的 condition 必须是字符串")

            raw_config = item.get("config")
            if raw_config is None:
                raw_config = {}
            if not isinstance(raw_config, dict) or any(
                not isinstance(key, str) for key in raw_config
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"节点 {node_id} 的 config 必须是字符串键对象")
            try:
                config_size = len(json.dumps(raw_config, ensure_ascii=False, default=str))
            except (TypeError, ValueError):
                raise HTTPException(
                    status_code=400,
                    detail=f"节点 {node_id} 的 config 必须是可序列化对象")
            if config_size > MAX_NODE_CONFIG_CHARS:
                raise HTTPException(
                    status_code=400,
                    detail=f"节点 {node_id} 的 config 超过上限 {MAX_NODE_CONFIG_CHARS} 字符")

            nodes.append(WorkflowNode(
                node_id.strip(),
                action.strip(),
                tuple(dep.strip() for dep in raw_deps),
                condition,
                raw_config,
            ))
        return WorkflowDefinition(
            str(payload.get("workflow_id") or "").strip(),
            str(payload.get("name") or "").strip(),
            tuple(nodes),
        )
    except WorkflowDefinitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _ensure_registered(definition: WorkflowDefinition) -> None:
    """节点动作 / 条件必须来自可信注册表；未注册一律 400。"""
    registry = build_registry()
    try:
        for node in definition.nodes:
            registry.action(node.action)
            if node.condition:
                registry.condition(node.condition)
    except WorkflowRegistrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _preview(output: Any) -> dict:
    """输出可能来自任意动作；统一转文本并截断，避免超大响应体。"""
    if output is None:
        return {"json": "null", "truncated": False}
    text = json.dumps(output, ensure_ascii=False, default=str)
    return {"json": text[:OUTPUT_PREVIEW_CHARS], "truncated": len(text) > OUTPUT_PREVIEW_CHARS}


def _runnable_definition(payload: Any) -> WorkflowDefinition:
    definition = _parse_definition(payload)
    _ensure_registered(definition)
    return definition


# --------------------------------------------------------------------------- #
# 端点
# --------------------------------------------------------------------------- #

@router.get("/catalog")
def workflow_catalog(
    _tenant_id: int = Depends(require_legacy_tenant),
    _user=Depends(require_password_current),
):
    """可用动作 / 条件目录（前端调色板的数据来源，服务端权威）。"""
    return {
        "actions": [dict(spec) for spec in ACTION_SPECS],
        "conditions": [dict(spec) for spec in CONDITION_SPECS],
        "limits": {"max_nodes": MAX_NODES, "max_input_chars": MAX_INPUT_CHARS},
    }


@router.post("/validate")
def workflow_validate(
    payload: Any = Body(default=None),
    _tenant_id: int = Depends(require_legacy_tenant),
    _user=Depends(require_password_current),
):
    """服务端权威 DAG 校验：返回拓扑分层与执行顺序，或 400 + 原因。"""
    definition = _runnable_definition(payload)
    layers = definition.topological_layers()
    return {
        "valid": True,
        "workflow_id": definition.workflow_id,
        "name": definition.name,
        "node_count": len(definition.nodes),
        "layers": [[node.node_id for node in layer] for layer in layers],
        "order": [node.node_id for layer in layers for node in layer],
    }


@router.post("/run")
def workflow_run(
    payload: Any = Body(default=None),
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """确定性试运行：条件跳过、依赖结果传递、失败 fail closed。

    执行身份取自服务端（会话用户 + 已校验租户），忽略请求体中的身份字段。
    """
    definition = _runnable_definition(payload)

    raw_input = payload.get("input") if isinstance(payload, dict) else None
    if raw_input is None:
        raw_input = {}
    if not isinstance(raw_input, dict):
        raise HTTPException(status_code=400, detail="input 必须是 JSON 对象")
    encoded = json.dumps(raw_input, ensure_ascii=False, default=str)
    if len(encoded) > MAX_INPUT_CHARS:
        raise HTTPException(
            status_code=400, detail=f"input 超过 {MAX_INPUT_CHARS} 字符上限")

    # Phase 10.4-G1 — 真实 Task Scope：为本次运行创建 run 级 AITaskPackage，
    # scope id = workflow:{workflow_id}:{run_id}（服务端生成，run 间不共用）。
    # 依据 ADR docs/adr-phase-10.4-workflow-confirmation.md §2：废弃裸
    # workflow:{workflow_id}（无对应 AITaskPackage 行 → 确认门 100% 拒绝写工具）。
    # allowed_context 记 workflow 坐标（最小权限、无敏感字段）；agent 留空表示
    # 「该 run 允许任意已注册工具节点调用」，真正的 allowlist/RBAC/确认门禁在工具层。
    import uuid as _uuid
    run_id = _uuid.uuid4().hex
    run_scope = build_workflow_task_id(definition.workflow_id, run_id)
    package = task_package_service.create_task_package(
        db,
        tenant_id,
        agent="",
        objective=f"workflow:{definition.workflow_id}",
        input_data=raw_input,
        allowed_context={
            "workflow_id": definition.workflow_id,
            "workflow_run_id": run_id,
            "source": "workflow_run",
        },
        task_id=run_scope,
    )
    context = WorkflowExecutionContext(
        tenant_id=tenant_id,
        user_id=user.id,
        task_id=run_scope,
        input=raw_input,
        run_id=run_id,
        metadata={"workflow_id": definition.workflow_id,
                  "package_task_id": package.task_id},
    )
    result = WorkflowEngine(
        build_registry(DbPrincipalResolver(db), build_workflow_agent_bridge(db))
    ).execute(definition, context)
    # 试运行会创建 run 级 AITaskPackage（真实落库）→ 必须留痕
    _audit(db, tenant_id, user, action="run",
           detail=f"workflow={result.workflow_id} run={result.run_id} "
                  f"succeeded={result.succeeded}")
    return {
        "workflow_id": result.workflow_id,
        "run_id": result.run_id,
        "succeeded": result.succeeded,
        "nodes": [
            {
                "node_id": node.node_id,
                "status": node.status.value,
                "error": node.error,
                "output": _preview(node.output),
            }
            for node in result.nodes
        ],
    }


# --------------------------------------------------------------------------- #
# Phase 10.3 — 投标流程模板
# --------------------------------------------------------------------------- #

@router.get("/templates")
def workflow_templates(
    _tenant_id: int = Depends(require_legacy_tenant),
    _user=Depends(require_password_current),
):
    """投标流程模板目录（服务端权威的声明式定义）。"""
    return {"templates": [dict(item) for item in bid_workflow.list_templates()]}


@router.post("/templates/{template_id}/instantiate")
def workflow_template_instantiate(
    template_id: str,
    payload: Any = Body(default=None),
    _tenant_id: int = Depends(require_legacy_tenant),
    _user=Depends(require_password_current),
):
    """把模板实例化为可校验 / 可运行的定义体。

    只接受 `workflow_id` 与 `name` 两个覆盖字段；节点结构由服务端蓝图决定。
    返回的定义已通过 10.1 的 `WorkflowDefinition` 构造校验，可直接送入
    `/api/workflow/validate` 或 `/api/workflow/run`。
    """
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")

    try:
        definition = bid_workflow.instantiate(
            template_id,
            workflow_id=payload.get("workflow_id"),
            name=payload.get("name"),
        )
    except bid_workflow.BidWorkflowTemplateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except bid_workflow.BidWorkflowTemplateError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        parsed = _parse_definition(definition)
    except HTTPException:
        # 服务端蓝图自身不可校验属于装配缺陷，不能用 400 掩盖。
        raise HTTPException(status_code=500, detail="模板定义未通过服务端 DAG 校验")
    layers = parsed.topological_layers()
    return {
        "template_id": template_id,
        "workflow_id": parsed.workflow_id,
        "name": parsed.name,
        "definition": definition,
        "node_count": len(parsed.nodes),
        "layers": [[node.node_id for node in layer] for layer in layers],
        "order": [node.node_id for layer in layers for node in layer],
    }


# --------------------------------------------------------------------------- #
# Phase 10.4-G4 — 工作流写工具两步可信确认（ADR 决策2/3）
# --------------------------------------------------------------------------- #

def _definition_hash(definition: WorkflowDefinition) -> str:
    """服务端权威的 workflow 定义哈希（规范化序列化后 sha256，前 16 hex）。

    凭据绑定该哈希：DAG / 节点 / 节点 config 任何改动都会改变哈希，使旧凭据
    在 execute 校验时「DAG 已被改动」而 fail closed（ADR 决策2）。
    """
    canonical = json.dumps(
        {
            "workflow_id": definition.workflow_id,
            "nodes": [
                {
                    "node_id": n.node_id,
                    "action": n.action,
                    "depends_on": list(n.depends_on),
                    "condition": n.condition,
                    "config": n.config,
                }
                for n in definition.nodes
            ],
        },
        ensure_ascii=False, sort_keys=True, default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _target_write_node(definition: WorkflowDefinition, node_id: Any) -> WorkflowNode:
    if not isinstance(node_id, str) or not node_id.strip():
        raise HTTPException(status_code=400, detail="node_id 必须是非空字符串")
    node_id = node_id.strip()
    for node in definition.nodes:
        if node.node_id == node_id:
            if node.action != "agent.invoke_tool":
                raise HTTPException(
                    status_code=400,
                    detail=f"节点 {node_id} 不是 agent.invoke_tool 工具节点")
            return node
    raise HTTPException(status_code=404, detail=f"目标节点不存在: {node_id}")


@router.post("/confirmations/prepare")
def workflow_confirmation_prepare(
    payload: Any = Body(default=None),
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """【第一步】为工作流写工具节点签发绑定 workflow 坐标的确认凭据。

    服务端权威：解析目标节点、解析/校验参数（含 G3 绑定）、确认真实 Task Scope，
    再按 ``definition_hash + run_id + node_id`` 绑定签发。客户端拿不到参数与
    workflow 坐标，只得到不透明 ``confirmation_id``（ADR 决策2）。
    """
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    definition = _runnable_definition(payload)
    node = _target_write_node(definition, payload.get("node_id"))

    raw_input = payload.get("input") if isinstance(payload.get("input"), dict) else {}
    config = node.config or {}
    arguments = config.get("arguments", {})
    if not isinstance(arguments, dict):
        raise HTTPException(status_code=400, detail="目标节点 arguments 必须是对象")

    # run scope：与 /run 同构（本次 prepare 即该写节点的运行 scope；客户端不提供
    # 现成 run 时服务端生成一个 run_id，凭据绑定它，execute 必须复用同一 run）。
    import uuid as _uuid
    run_id = str(payload.get("run_id") or _uuid.uuid4().hex)
    task_id = build_workflow_task_id(definition.workflow_id, run_id)
    # 真实 Task Scope 必须存在（G1 已建）；不存在则服务端按最小权限补建。
    try:
        task_package_service.get_scoped_task_package(db, tenant_id, task_id)
    except task_package_service.TaskPackageError:
        task_package_service.create_task_package(
            db, tenant_id, agent="",
            objective=f"workflow:{definition.workflow_id}",
            input_data=raw_input,
            allowed_context={"workflow_id": definition.workflow_id,
                             "workflow_run_id": run_id, "source": "workflow_run"},
            task_id=task_id,
        )

    # 解析 G3 绑定（在工作流上下文：input 已知，依赖输出在 prepare 阶段尚不可得，
    # 故此处仅解析 input 根的绑定；依赖输出绑定在 execute 的真实 run 内解析）。
    bind_context = WorkflowExecutionContext(
        tenant_id=tenant_id, user_id=user.id, task_id=task_id, input=raw_input)
    from workflow_runtime import resolve_arguments, BindResolutionError
    try:
        resolved = resolve_arguments(arguments, WorkflowNodeContext(
            workflow=bind_context, node=node, dependency_results={}))
    except BindResolutionError as exc:
        raise HTTPException(status_code=400, detail=f"参数绑定解析失败: {exc}") from exc

    def_hash = _definition_hash(definition)
    try:
        conf = issue_confirmation(
            db,
            agent_id=str(config.get("agent_id") or "").strip(),
            tenant_id=tenant_id,
            user_id=user.id,
            tool_name=config.get("tool_name"),
            task_id=task_id,
            arguments=resolved,
            workflow_definition_hash=def_hash,
            workflow_run_id=run_id,
            workflow_node_id=node.node_id,
        )
        # 凭据签发 = 授权执行某写节点（安全相关）→ 留痕；只记坐标，不记参数
        _audit(db, tenant_id, user, action="confirmation_prepare",
               detail=f"workflow={definition.workflow_id} run={run_id} "
                      f"node={node.node_id}")
        return conf
    except (PrincipalNotBoundError, AgentCatalogNotFoundError,
            AgentConfirmationInputError, AgentConfirmationRejectedError) as exc:
        raise _map_wf_confirmation_errors(exc) from exc


@router.post("/confirmations/execute")
def workflow_confirmation_execute(
    payload: Any = Body(default=None),
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """【第二步】只收不透明 confirmation_id，服务端重载快照并在工作流上下文执行写节点。

    决策3：凭据缺 / 失效 / 坐标不一致 → 拒绝（在工作流内即节点 FAILED、整跑失败），
    且不产生任何写副作用。客户端不能改写参数 / 身份 / 租户 / scope / 节点 / 定义。
    """
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    definition = _runnable_definition(payload)
    node = _target_write_node(definition, payload.get("node_id"))
    confirmation_id = payload.get("confirmation_id")
    run_id = payload.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise HTTPException(status_code=400, detail="run_id 必须是非空字符串")
    run_id = run_id.strip()
    task_id = build_workflow_task_id(definition.workflow_id, run_id)
    config = node.config or {}
    agent_id = str(config.get("agent_id") or "").strip()
    def_hash = _definition_hash(definition)

    try:
        record, principal = load_workflow_confirmation(
            db,
            tenant_id=tenant_id,
            user_id=user.id,
            confirmation_id=confirmation_id,
            agent_id=agent_id,
            task_id=task_id,
            workflow_definition_hash=def_hash,
            workflow_run_id=run_id,
            workflow_node_id=node.node_id,
        )
        result = consume_workflow_confirmation(
            db, record, tenant_id=tenant_id, agent_id=agent_id,
        )
    except (PrincipalNotBoundError, AgentCatalogNotFoundError,
            AgentConfirmationInputError, AgentConfirmationRejectedError) as exc:
        raise _map_wf_confirmation_errors(exc) from exc
    except AgentToolError as exc:
        raise HTTPException(status_code=403, detail="工具执行被安全策略拒绝") from exc

    # 写节点已实际执行（真实副作用）→ 必须留痕；结果仍为 Recommendation
    _audit(db, tenant_id, user, action="confirmation_execute",
           detail=f"workflow={definition.workflow_id} run={run_id} "
                  f"node={node.node_id} confirmation={record.confirmation_id}")
    return {
        "confirmation_id": record.confirmation_id,
        "workflow_id": definition.workflow_id,
        "run_id": run_id,
        "node_id": node.node_id,
        "invoked": True,
        "result": result,
        "final": False,      # 写工具只产 Recommendation，绝不产 Final
    }


def _map_wf_confirmation_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, PrincipalNotBoundError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, AgentCatalogNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, AgentConfirmationInputError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=403, detail=str(exc))
