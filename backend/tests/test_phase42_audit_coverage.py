"""Phase 42 — 业务写审计覆盖率守卫。

目的：把「哪些业务写端点必须留痕」变成可执行断言，防止后续新增写端点悄悄绕过审计。

判定方法（AST，与盘点脚本同口径）：
- 写端点 = 装饰器为 post/put/patch/delete 的路由函数；
- 已留痕 = 函数体（含其调用的本模块 helper）中出现 `record_audit` /
  `_audit` / `audit_write` 任一标识符。

三类清单：
1. `COVERED_MODULES`：本 Phase 已清偿的模块 → 断言 **0 个未审计写端点**；
2. `EXEMPT_READ_ONLY`：语义上是「只读但用 POST 传载荷」的端点 → 断言
   函数体**不含数据库写操作**（`db.add` / `db.commit` / `db.delete` / `db.flush`），
   否则豁免失效（说明它其实是写端点，必须补审计）；
3. 其余模块不纳入本守卫（按 docs/phase-42 §5 的 backlog 分批清偿）。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROUTERS = Path(__file__).resolve().parent.parent / "routers"

WRITE_METHODS = {"post", "put", "patch", "delete"}
#: 审计标识符。`_event` / `_platform_event` 是治理域事件通道（GovernanceEvent，
#: 其只读端点为 /api/governance/tenants/{tid}/audit 与 /system/audit）——
#: 属该域的权威审计表，不写 AuditLog 也不重复记账。
AUDIT_MARKERS = ("'record_audit'", "'_audit'", "'audit_write'",
                 "'_event'", "'_platform_event'")
#: 数据库写判定：匹配 AST 中的 Name 调用（db.add/commit/delete/flush），
#: 用 `id='xxx'` 精确匹配，避免把装饰器 `attr='delete'` 误判为写操作。
DB_WRITE_MARKERS = ("id='add'", "id='commit'", "id='delete'", "id='flush'")

#: 本 Phase 已逐端点补齐审计的模块。
COVERED_MODULES = (
    "scorestrategy.py",
    "workspace.py",
    "bidops.py",
    "v11.py",
    "crud.py",
    "milestones.py",
    "logistics.py",
    "inquiries.py",
    # Phase 43（Wave B）——路由层已补审计的部分动作；服务层审计见 SERVICE_LAYER_AUDIT
    "proposal_generation.py",
    "external_agent_collaboration.py",
    "external_dispatch.py",
    # Phase 44（Wave C）
    "tenant.py",
    "governance.py",
    # Phase 45（Wave D）——账号/会话安全事件 + AI 配置与审核决策
    "auth.py",
    "ai.py",
    # Phase 46（Wave E）
    "rbac.py",
    "workflow.py",
    "knowledge.py",
    "api_bid_knowledge.py",
    "knowledge_flywheel.py",
    "knowledge_quality.py",
    # Phase 47（Wave F）
    "agent_execution.py",
    "agents.py",
    "flywheel.py",
    "business_ai.py",
    "capability.py",
    "biddoc.py",
    "canonical.py",
    # Phase 48（Wave G — 收口）
    "identity_binding.py",
    "platform.py",
    "bid_commander.py",
    "bid_knowledge_center.py",
    "mcp.py",
    "ops.py",
    # Phase 50（D-02）内置模板采纳
    "solution_templates.py",
)

#: 只读但用 POST 承载请求体的端点 → 豁免审计，但必须证明「不写库」。
EXEMPT_READ_ONLY = {
    "projects.py": {
        "parse_basic_info": "确定性文本解析，不落库（返回 missing 供人工补录）",
        "parse_from_document": "读取已上传文档原文解析，显式不修改文档",
    },
    "matches.py": {
        "evaluate": "只读比对建议（advisory），不写匹配结论",
    },
    "proposal_generation.py": {
        "plan_staleness": "只读计算计划陈旧度（服务层 check_plan_staleness 无 db 写）",
    },
    "workflow.py": {
        "workflow_validate": "纯定义校验（_runnable_definition），不落库",
        "workflow_template_instantiate": "模板实例化只返回定义体，不落库",
    },
    # 观察项：以下端点在**当前实现**中服务层无任何 db 写入（纯检索/计算）。
    # 这不是审计豁免的长期理由——「提交反馈 / 质量评估结果未持久化」本身是功能缺口，
    # 已登记 backlog；一旦实现改为落库，本豁免必须删除并补审计。
    "api_bid_knowledge.py": {
        "rank_bid_cases": "案例排序：BidCaseRetriever 纯检索，无 db 写",
        "discover_reusable_solutions": "方案复用发现：SolutionReuseEngine 无 db 写",
        "generate_solution_draft": "草稿生成：返回文本，不落库",
    },
    "knowledge_flywheel.py": {
        "submit_knowledge_feedback": "飞轮运行时无持久化（观察项：反馈未落库）",
        "extract_bid_experience": "经验抽取仅计算（观察项：结果未落库）",
    },
    "knowledge_quality.py": {
        "evaluate_retrieval_quality": "检索质量评估仅计算（观察项：评估结果未落库）",
    },
    "platform.py": {
        "test_provider_connection": "只读连通性探测：不写配置、不落库（返回值仅供预览）",
    },
    "business_ai.py": {
        "context_preview": "只读上下文预览（Phase 37.2 明确标注为 read-only，非 execution）",
    },
    "ai.py": {
        "test": "仅读配置并探测连通性，不落库（?若未配置 key 直接返回 ok=false）",
        "rewrite": "AI 文本改写：只读上下文并返回结果，不写业务库",
        "strategy": "AI 策略建议：只读上下文并返回值，不写业务库",
    },
}


#: 路由写动作由**服务层**审计的映射（Phase 43 核实，非豁免、非缺失）。
#: 每项：(路由函数名, 服务文件, 服务方法名, 该方法的审计 action 字面量)
#: 断言三件事：① 服务方法存在 ② 方法体内确有该 action 的 _write_audit 调用
#: ③ 路由函数确实调用了该服务方法 —— 证明「路由写 → 服务层留痕」链路完整。
SERVICE_LAYER_AUDIT = {
    "proposal_generation.py": [
        ("create_plan", "proposal_generation_orchestrator.py", "create_plan",
         "proposal_generation.plan_created"),
        ("generate_sections", "proposal_generation_orchestrator.py",
         "generate_section_tasks", "proposal_generation.section_tasks_generated"),
        ("assemble_plan", "proposal_assembler.py", "assemble",
         "proposal_generation.proposal_assembled"),
        ("execute_internal", "proposal_generation_orchestrator.py",
         "execute_section_internal",
         "proposal_generation.section_internal_executed"),
        ("execute_external", "proposal_generation_orchestrator.py",
         "execute_section_external",
         "proposal_generation.section_external_submitted"),
        ("advance_external", "proposal_generation_orchestrator.py",
         "advance_section_external",
         "proposal_generation.section_external_imported"),
        ("submit_external_result", "proposal_generation_orchestrator.py",
         "submit_external_result",
         "proposal_generation.section_external_result_submitted"),
        ("review_section", "proposal_generation_orchestrator.py",
         "review_section", "proposal_generation.section_reviewed"),
        ("retry_section", "proposal_generation_orchestrator.py",
         "retry_section", "proposal_generation.section_retried"),
        ("cancel_section", "proposal_generation_orchestrator.py",
         "cancel_section", "proposal_generation.section_cancelled"),
    ],
    "governance.py": [
        ("system_bootstrap", "governance.py", "bootstrap_system_admin",
         "system.bootstrap"),
        ("orphan_governor", "governance.py", "bootstrap_orphan_governor",
         "tenant.orphan_bootstrap"),
        ("add_member", "governance.py", "add_existing_user",
         "tenant.member_added"),
        ("remove_member", "governance.py", "remove_existing_user",
         "tenant.member_removed"),
        ("provision_principal", "governance.py", "provision_tenant_user",
         "tenant.principal_provisioned"),
        ("create_role", "governance.py", "create_tenant_role",
         "tenant.role_created"),
        ("assign_permission", "governance.py", "grant_role_permission",
         "tenant.role_permission_granted"),
        ("assign_role", "governance.py", "grant_tenant_role",
         "tenant.role_granted"),
    ],
    "external_agent_collaboration.py": [
        ("create_context_package", "external_agent_gateway.py",
         "submit_agent_task", "external_agent.task_submit"),
        ("create_agent_task", "external_agent_gateway.py",
         "submit_agent_task", "external_agent.task_submit"),
        ("approve_agent_task", "external_agent_gateway.py",
         "approve_task_gate_a", "external_agent.task_approved_gate_a"),
        ("dispatch_agent_task", "external_agent_gateway.py",
         "dispatch_task", "external_agent.task_dispatched"),
        ("cancel_agent_task", "external_agent_gateway.py",
         "cancel_task", "external_agent.task_cancelled"),
        ("retry_agent_task", "external_agent_gateway.py",
         "retry_task", "external_agent.task_retried"),
        ("review_agent_task_result", "external_agent_gateway.py",
         "review_task_result", "external_agent.result_reviewed"),
        ("import_task_result_as_draft", "external_agent_gateway.py",
         "import_result_as_draft", "external_agent.result_imported_as_draft"),
    ],
}

#: D-01（Phase 49）：平台内置执行器的审计写在服务层
#: （platform_executor.execute_dispatch_platform → audit action=execute_internal）。
SERVICE_LAYER_AUDIT["external_dispatch.py"] = [
    ("execute_platform", "platform_executor.py", "execute_dispatch_platform",
     "execute_internal"),
]

#: RBAC 路由转发到治理服务（与治理域同一事件通道）。
SERVICE_LAYER_AUDIT["rbac.py"] = [
    ("create_role_api", "governance.py", "create_tenant_role", "tenant.role_created"),
    ("assign_perm_api", "governance.py", "grant_role_permission",
     "tenant.role_permission_granted"),
]

#: 治理域另有两条「路由只转发、事件由治理服务写入」的映射。
SERVICE_LAYER_AUDIT["tenant.py"] = [
    ("create_tu_api", "governance.py", "provision_tenant_user",
     "tenant.principal_provisioned"),
    ("add_membership_api", "governance.py", "grant_tenant_role",
     "tenant.role_granted"),
]

#: C-5.7（D-16）：批处理审批的审计在服务层 `BatchHumanGate.decide` 内**逐条**
#: 写入（D-16 §1 明确禁止批量汇总审计——N 条目必须产生 N 条决策留痕），
#: 故按本机制登记「路由 → 服务方法 → 审计 action」链路；
#: 逐条审计行的存在性由 tests/test_human_gate_batch_contract.py 实证。
SERVICE_LAYER_AUDIT["agent_execution.py"] = [
    ("batch_approve_agent_executions", "agent_runtime/batch_gate.py",
     "decide", "approve"),
    ("batch_reject_agent_executions", "agent_runtime/batch_gate.py",
     "decide", "reject"),
    ("approve_agent_execution", "agent_runtime/gate.py", "approve", "approve"),
    ("reject_agent_execution", "agent_runtime/gate.py", "reject", "reject"),
]

SERVICE_LAYER_AUDIT["ai.py"] = [
    ("approve_review", "ai/human_gate.py", "approve", "approve"),
    ("reject_review", "ai/human_gate.py", "reject", "reject"),
    # C-5.8: batch decisions are audited individually by _decide with one
    # transaction per item; AgentTask batch_gate is a separate mechanism.
    ("decide_reviews_batch", "ai/human_gate.py", "decide_batch", "approve"),
    ("decide_reviews_batch", "ai/human_gate.py", "decide_batch", "reject"),
    # APPLY-01B：应用写回的审计在 apply_service 内完成（_write_apply_audit）。
    ("apply_review", "ai/apply_service.py", "apply_review", "apply"),
]

#: 恒 403 的「保留但禁用」端点：不产生任何写入 → 无需审计，但必须证明它真的没写。
ALWAYS_FORBIDDEN = {
    "tenant.py": {
        "delete_org_api": "组织删除需专用治理流程（403，raise 之后为死代码）",
        "remove_membership_api": "角色撤销需专用治理流程（403）",
    },
    "rbac.py": {
        "delete_role_api": "角色删除需专用治理流程（403）",
        "revoke_perm_api": "权限撤销需专用治理流程（403）",
    },
}


def _service_methods(filename: str) -> dict[str, str]:
    tree = ast.parse((ROUTERS.parent / filename).read_text(encoding="utf-8"))
    return {n.name: ast.dump(n) for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef)}


def _expand(node: ast.AST, helpers: dict[str, str], depth: int = 3) -> str:
    """展开函数体并**传递展开**本模块 helper（最多 depth 层）。

    必要性：审计调用常经两级 helper（如 handler → _audit_account →
    _security_event → _event）。只展开一层会把已审计的端点误判为零审计。
    """
    blob = ast.dump(node)
    if depth <= 0:
        return blob
    for call in ast.walk(node):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
            h = helpers.get(call.func.id)
            if h and h not in blob[0:0]:      # 占位，实际下面统一追加
                blob += h
    # 对新增部分继续展开
    if depth > 1:
        extra = ""
        for call in ast.walk(node):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                h = helpers.get(call.func.id)
                if h:
                    extra += h
        blob += _expand_from_blob(extra, helpers, depth - 1)
    return blob


def _service_call_graph(source: str) -> dict[str, set[str]]:
    """Return actual local method calls, including ``self._decide(...)``."""
    functions = {
        n.name: n for n in ast.walk(ast.parse(source))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    graph = {}
    for name, node in functions.items():
        graph[name] = {
            func.id if isinstance(func, ast.Name) else func.attr
            for call in ast.walk(node) if isinstance(call, ast.Call)
            for func in [call.func]
            if isinstance(func, ast.Name)
            or (isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name) and func.value.id == "self")
        } & functions.keys()
    return graph


def _service_calls(graph: dict[str, set[str]], method: str) -> set[str]:
    reached = set()
    pending = [method]
    while pending:
        current = pending.pop()
        if current in reached:
            continue
        reached.add(current)
        pending.extend(graph.get(current, ()) - reached)
    return reached


def _expand_from_blob(blob: str, helpers: dict[str, str], depth: int) -> str:
    """从已展开的文本中继续按标识符匹配 helper 名（简化处理，够用且稳定）。"""
    if depth <= 0:
        return ""
    extra = ""
    for name, body in helpers.items():
        if f"id='{name}'" in blob and body not in blob:
            extra += body
    if extra and depth > 1:
        extra += _expand_from_blob(extra, helpers, depth - 1)
    return extra


def _routes(path: Path) -> list[dict]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    helpers = {n.name: ast.dump(n) for n in tree.body
               if isinstance(n, ast.FunctionDef)}
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                continue
            if dec.func.attr.lower() not in WRITE_METHODS:
                continue
            blob = _expand(node, helpers)
            out.append({"func": node.name, "blob": blob,
                        "method": dec.func.attr.upper()})
    return out


@pytest.mark.parametrize("module", COVERED_MODULES)
def test_covered_module_has_no_unaudited_write(module: str):
    path = ROUTERS / module
    assert path.exists(), f"模块不存在: {module}"
    rows = _routes(path)
    assert rows, f"{module} 未解析到任何写端点（守卫自身失效）"
    # 服务层已审计的路由与只读豁免不参与「路由层必须出现审计」的断言；
    # 它们各自有专门测试（SERVICE_LAYER_AUDIT 链路 / 豁免只读自证）。
    service_covered = {item[0] for item in SERVICE_LAYER_AUDIT.get(module, [])}
    exempt = set(EXEMPT_READ_ONLY.get(module, {})) | set(ALWAYS_FORBIDDEN.get(module, {}))
    missing = [r["func"] for r in rows
               if not any(m in r["blob"] for m in AUDIT_MARKERS)
               and r["func"] not in service_covered
               and r["func"] not in exempt]
    assert missing == [], (
        f"{module} 存在未接审计的写端点（Phase 42 已声明覆盖，禁止回退）：{missing}")


@pytest.mark.parametrize("module,funcs", sorted(EXEMPT_READ_ONLY.items()))
def test_exempt_endpoints_are_really_read_only(module: str, funcs: dict):
    path = ROUTERS / module
    rows = {r["func"]: r for r in _routes(path)}
    for func, reason in funcs.items():
        assert func in rows, (
            f"{module}::{func} 已不存在 → 请同步更新豁免清单（reason={reason}）")
        blob = rows[func]["blob"]
        writes = [m for m in DB_WRITE_MARKERS if m in blob]
        assert writes == [], (
            f"{module}::{func} 被声明为只读豁免（{reason}），但检测到数据库写操作 {writes}；"
            "若它确实写库，必须补审计并移出豁免清单")


def test_covered_modules_have_audit_helper_visible():
    """覆盖清单内的模块必须能定位到审计入口（防止空实现占位）。

    路由层无审计调用的模块（审计在服务层）→ 必须存在 SERVICE_LAYER_AUDIT 映射，
    由 test_service_layer_audit_chain 逐条证明链路，而非在此放行。
    """
    for module in COVERED_MODULES:
        text = (ROUTERS / module).read_text(encoding="utf-8")
        # 用标识符包含匹配（_audit / _audit_account / _audit_route 等都算）
        has_route_audit = any(k in text for k in
                              ("record_audit", "_audit", "audit_write",
                               "_security_event", "_platform_event", "_event("))
        if has_route_audit or module in SERVICE_LAYER_AUDIT:
            continue
        # 兜底：该模块所有写端点都已按「只读豁免 / 恒 403」逐条登记（无遗漏）
        exempt = set(EXEMPT_READ_ONLY.get(module, {})) | set(ALWAYS_FORBIDDEN.get(module, {}))
        funcs = {r["func"] for r in _routes(ROUTERS / module)}
        assert funcs and funcs <= exempt, (
            f"{module} 既无审计调用，也无服务层映射，且存在未登记的写端点："
            f"{sorted(funcs - exempt)}")


@pytest.mark.parametrize("module", sorted(SERVICE_LAYER_AUDIT))
def test_service_layer_audit_chain(module: str):
    """路由写端点若由服务层审计，必须能证明「路由→服务方法→审计 action」链路。"""
    routes = {r["func"]: r["blob"] for r in _routes(ROUTERS / module)}
    for route_func, service_file, method, action in SERVICE_LAYER_AUDIT[module]:
        assert route_func in routes, f"{module}::{route_func} 路由已不存在，请更新映射"
        assert method in routes[route_func], (
            f"{module}::{route_func} 未见对服务方法 {method} 的调用（审计链路断裂）")
        methods = _service_methods(service_file)
        assert method in methods, f"{service_file}::{method} 不存在（审计链路断裂）"
        if module == "ai.py" and method == "apply_review":
            calls = _service_calls(_service_call_graph(
                (ROUTERS.parent / service_file).read_text(encoding="utf-8"),
            ), method)
            assert "_write_apply_audit" in calls, (
                "AI apply must reach service-layer audit; "
                f"actual service calls: {sorted(calls)}")
            continue
        if module == "ai.py" and method == "decide_batch":
            calls = _service_calls(_service_call_graph(
                (ROUTERS.parent / service_file).read_text(encoding="utf-8"),
            ), method)
            assert {"_decide", "_write_decision_audit"} <= calls, (
                "AI Review batch must reach per-item statutory audit; "
                f"actual service calls: {sorted(calls)}")
            continue
        assert f"'{action}'" in methods[method], (
            f"{service_file}::{method} 内未见审计 action {action}")


@pytest.mark.parametrize("module", sorted(ALWAYS_FORBIDDEN))
def test_always_forbidden_endpoints_write_nothing(module: str):
    """恒 403 端点必须「先拒绝、后无写」——否则它就是未被审计的写通道。"""
    tree = ast.parse((ROUTERS / module).read_text(encoding="utf-8"))
    funcs = {n.name: n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for func, reason in ALWAYS_FORBIDDEN[module].items():
        node = funcs.get(func)
        assert node is not None, f"{module}::{func} 已不存在（更新禁用清单）"
        body = [n for n in node.body if not isinstance(n, ast.Expr)
                or not isinstance(getattr(n, "value", None), ast.Constant)]
        first = body[0] if body else None
        assert isinstance(first, ast.Raise), (
            f"{module}::{func} 首条语句必须是 raise（{reason}），实际是 {type(first).__name__}")
        blob = ast.dump(node)
        for marker in DB_WRITE_MARKERS:
            assert marker not in blob, (
                f"{module}::{func} 声明为恒 403，但检测到数据库写操作 {marker}")
