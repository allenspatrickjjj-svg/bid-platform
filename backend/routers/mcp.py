"""MCP Runtime API endpoints (Phase C-1 / Wave2 C-5.1).

D-09 repair-and-mount：本 router 原为孤儿模块（从未挂载），且租户推导存在
歧义（get_auth_context：无排序取首个 LegacyUserMembership + 独立
`next(get_db())` 会话；MCPAuthContext.user_id 直传 legacy User.id）。现按
平台 canonical 契约修复后挂载：

- 租户上下文：``require_legacy_tenant``（CTL-2 / D-06）——显式 X-Tenant-ID
  请求头 + 活跃租户成员校验（fail closed：未指定且成员关系不唯一 → 403；
  指定但不属于该用户 → 404）；
- 身份主体：身份桥 ``resolve_principal`` 解析 TenantUser principal，
  MCPAuthContext.user_id 恒为 TenantUser 主键（mcp_tools.py 契约）——绝不再
  把 legacy User.id 传入 permissions_of_user 的 TenantUser 主键查询（身份
  体系最高风险：数字碰撞越权/误拒）；
- RBAC（C-5.1）：发现/审计/调用类端点 ``mcp.read``，版本定义写操作
  ``mcp.manage``（最小授权、职责分离）；工具执行另由 executor 按工具自身
  ``permission_required`` 复核；
- 审计（Phase 48）：写操作经 audit_ops 留痕，detail 只记坐标/统计；
- 无直接 DB 访问：全部经 ToolRegistry / ToolExecutor 服务层（租户隔离）。

Endpoints:

- GET  /api/mcp/tools: List available MCP tools for current tenant
- POST /api/mcp/execute: Execute an MCP tool
- GET  /api/mcp/marketplace: Marketplace discovery view（C-5.1）
- GET  /api/mcp/tools/{tool_name}/versions: 版本历史 + 最新版（C-5.1）
- POST /api/mcp/tools/{tool_name}/versions: 登记不可变新版本（C-5.1）
- POST /api/mcp/tools/{tool_name}/versions/{version}/deprecate（C-5.1）
- GET  /api/mcp/tools/{tool_name}/audit: 执行审计轨迹（C-5.1）
- GET  /api/mcp/tools/{tool_name}/dependencies: 直接依赖列表（C-5.2）
- GET  /api/mcp/tools/{tool_name}/dependencies/closure: 传递闭包可用性（C-5.2）
- POST /api/mcp/tools/{tool_name}/dependencies: 声明依赖（C-5.2，禁环/自依赖/重复）
- DELETE /api/mcp/tools/{tool_name}/dependencies/{depends_on}: 移除依赖（C-5.2）
- GET  /api/mcp/graph/topological: 租户依赖图拓扑序（C-5.2，计划视图）
- POST /api/mcp/compositions/execute: 多工具编排执行（C-5.3，D-11）
- GET  /api/mcp/compositions/{execution_id}: 编排步骤坐标回放（C-5.3，D-11）
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from auth import require_password_current
# W2-B03 P0 修复模式：require_legacy_tenant 定义在 legacy_tenant_http
# （auth 无此符号），原 `from auth import ..., require_legacy_tenant`
# 会导致本路由模块 ImportError → main.py 全应用崩溃。
from legacy_tenant_http import require_legacy_tenant
from identity_bridge import resolve_principal

from models import User

from mcp_runtime import (
    ToolRegistry,
    ToolExecutor,
    CompositionExecutor,
    CompositionError,
)

from mcp_tools import MCPAuthContext, MCPAuthError, MCPError, MCPScopeError
from safe_errors import internal_error

# C-5.8 (D-17)：版本级权限码校验失败必须映射 400（非 409 重复版本）
from mcp_runtime.tools import UnknownPermissionError

from rbac import has_permission


def _audit(db: Session, tenant_id: int, user=None, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 48：写操作审计（detail 只记坐标/统计）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


router = APIRouter(prefix="/api/mcp", tags=["mcp"])


def _resolve_context(
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
    tenant_id: int = Depends(require_legacy_tenant),
) -> MCPAuthContext:
    """服务端解析 MCP 调用上下文（CTL-2 / D-06 / C-5.1）。

    - 租户来自 canonical ``require_legacy_tenant``（显式 X-Tenant-ID + 活跃
      成员校验，fail closed），绝不取客户端声明；
    - 主体经身份桥解析为 TenantUser principal；未绑定 → 403（fail closed）；
    - MCPAuthContext.user_id 语义恒为 TenantUser 主键（mcp_tools.py 契约）。
    """
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体（fail closed）")
    return MCPAuthContext(tenant_id=tenant_id, user_id=principal.id)


def _require_mcp_permission(db: Session, auth: MCPAuthContext, code: str) -> None:
    """C-5.1 RBAC 门禁（与 knowledge 域同款 fail-closed 判定）。"""
    if not has_permission(db, auth.tenant_id, auth.user_id, code):
        raise HTTPException(status_code=403, detail=f"权限不足: 需要 {code}")


class _VersionRegistration(BaseModel):
    """登记新工具版本的请求体（版本语义不可变：重复版本 → 409）。"""
    version: str
    changelog: str = ""
    # C-5.8 (D-17): 版本级权限码；None = 继承工具级权限（显式继承）
    permission_required: Optional[str] = None


class _ExecuteRequest(BaseModel):
    """执行 MCP 工具的请求体（C-5.1 repair-and-mount：显式契约）。

    原孤儿 router 的 ``params: dict`` 裸注解依赖 FastAPI 隐式绑定（dict → body），
    契约模糊且无法自文档化；本端点无任何既有调用方，统一修为显式请求体。
    """
    tool_name: str
    params: dict = {}
    execution_id: Optional[str] = None


class _DependencyDeclaration(BaseModel):
    """声明工具依赖的请求体（C-5.2：tool_name 来自路径）。"""
    depends_on: str


class _CompositionStep(BaseModel):
    """composition 步骤（C-5.3，D-11）。

    ``params`` 的值可为 ``{"$ref": "<tool>.<点分路径>"}`` 引用先前步骤
    结果（dict 键 / 列表下标段）；静态值在任何执行前预校验。
    """
    tool: str
    params: Dict[str, Any] = {}


class _CompositionExecuteRequest(BaseModel):
    """执行多工具编排的请求体（C-5.3，D-11）。

    ``execution_id`` 为可选幂等键：per-step execution_id 由其确定性派生，
    重放返回缓存结果（失败编排终态，不复活）。
    """
    steps: List[_CompositionStep]
    execution_id: Optional[str] = None


@router.get("/tools")
def list_mcp_tools(
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
):
    """List available MCP tools for current tenant.

    Returns:
        List of tool definitions with names, descriptions, and permissions
    """
    _require_mcp_permission(db, auth, "mcp.read")
    registry = ToolRegistry(db, auth.tenant_id)
    tools = registry.list_tools()

    return {
        "tools": [
            {
                "tool_name": t.tool_name,
                "display_name": t.display_name,
                "description": t.description,
                "permission_required": t.permission_required,
                "enabled": t.enabled,
            } for t in tools
        ],
        "total": len(tools),
    }


@router.post("/execute")
def execute_mcp_tool(
    body: _ExecuteRequest,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
):
    """Execute an MCP tool.

    Args:
        body: tool_name / params（须匹配工具 JSON schema）/ execution_id（可选幂等键）

    Returns:
        Execution result with status and data

    Raises:
        400: Invalid parameters or tool not found
        403: Permission denied
        404: Tool not found
    """
    _require_mcp_permission(db, auth, "mcp.read")
    tool_name = body.tool_name

    # Check if tool exists and is enabled
    registry = ToolRegistry(db, auth.tenant_id)
    tool = registry.get_tool(tool_name)

    if not tool:
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{tool_name}' not found or disabled for this tenant",
        )

    # Create executor and run
    executor = ToolExecutor(db, auth)
    try:
        result = executor.execute_tool(
            tool_name=tool_name,
            params=body.params,
            execution_id=body.execution_id,
        )
        # Phase 48：MCP 工具执行（可能有真实副作用）→ 审计；不记 params 内容
        _audit(db, auth.tenant_id, user,
               entity_type="mcp_tool", action="execute",
               detail=f"tool={tool_name} execution={result.get('execution_id')}")
        return result

    except MCPAuthError as e:
        raise HTTPException(status_code=403, detail=str(e))

    except MCPScopeError as e:
        # REPAIR-47A-18：作用域不足同样是授权拒绝，不得降级为 400。
        raise HTTPException(status_code=403, detail=str(e))

    except MCPError as e:
        # 工具层已声明的业务错误：保留 400 语义与原文（调用方可据此修正入参）。
        raise HTTPException(status_code=400, detail=str(e))

    except Exception as e:
        # REPAIR-47A-18：原为 ``400 + str(e)``——未预期缺陷被降级成客户端错误
        # 并回显内部原文。改为脱敏 500，并写白名单日志（只记类名）。
        raise internal_error(e, event="mcp.execute_tool") from e


# ----------------------------------------------------------------------
# C-5.1 — Tool versioning / marketplace / audit surface（D-09）
# ----------------------------------------------------------------------

@router.get("/marketplace")
def list_marketplace(
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
):
    """Marketplace discovery view for current tenant.

    每个已登记工具一条（含 disabled，打标），附最新可解析版本与版本总数；
    严格租户隔离，绝不返回其他租户的工具。
    """
    _require_mcp_permission(db, auth, "mcp.read")
    registry = ToolRegistry(db, auth.tenant_id)
    tools = registry.list_marketplace()
    return {"tools": tools, "total": len(tools)}


@router.get("/tools/{tool_name}/versions")
def list_tool_versions(
    tool_name: str,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
):
    """版本历史（新→旧）+ 最新非弃用版本（C-5.1）。"""
    _require_mcp_permission(db, auth, "mcp.read")
    registry = ToolRegistry(db, auth.tenant_id)
    if not registry.tool_exists(tool_name):
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{tool_name}' not registered for this tenant",
        )
    latest = registry.get_latest_version(tool_name)
    versions = registry.list_versions(tool_name)
    tool = registry.get_tool(tool_name)
    return {
        "tool_name": tool_name,
        "latest_version": latest.version if latest else None,
        # C-5.8 (D-17)：执行期实际生效的权限码（版本级优先，NULL 继承工具级）
        "effective_permission": (
            registry.effective_permission(tool, latest) if tool else None),
        "versions": [
            {
                "version": v.version,
                "changelog": v.changelog,
                "deprecated": v.deprecated,
                "permission_required": v.permission_required,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            } for v in versions
        ],
        "total": len(versions),
    }


@router.post("/tools/{tool_name}/versions")
def register_tool_version(
    tool_name: str,
    body: _VersionRegistration,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
):
    """登记新的不可变工具版本（mcp.manage；重复版本 → 409）。"""
    _require_mcp_permission(db, auth, "mcp.manage")
    registry = ToolRegistry(db, auth.tenant_id)
    if not registry.tool_exists(tool_name):
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{tool_name}' not registered for this tenant",
        )
    try:
        row = registry.register_version(tool_name, body.version, body.changelog,
                                        permission_required=body.permission_required)
    except UnknownPermissionError as e:
        # C-5.8 (D-17 scope ③)：未知/空白权限码 → 400 fail closed。
        # 必须先于 ValueError 分支（子类关系），否则会被误映射为 409 重复版本。
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))

    _audit(db, auth.tenant_id, user,
           entity_type="mcp_tool_version", action="register",
           entity_id=row.id,
           detail=(f"tool={tool_name} version={body.version} "
                   f"permission={row.permission_required or 'inherit'}"))
    return {
        "id": row.id,
        "tool_name": tool_name,
        "version": row.version,
        "changelog": row.changelog,
        "deprecated": row.deprecated,
        "permission_required": row.permission_required,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.post("/tools/{tool_name}/versions/{version}/deprecate")
def deprecate_tool_version(
    tool_name: str,
    version: str,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
):
    """弃用某工具版本（mcp.manage；仅从 latest 解析排除 + marketplace 标记，
    不硬阻断执行——C-5.1 语义）。"""
    _require_mcp_permission(db, auth, "mcp.manage")
    registry = ToolRegistry(db, auth.tenant_id)
    row = registry.deprecate_version(tool_name, version)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=f"Version '{version}' of tool '{tool_name}' not found",
        )

    _audit(db, auth.tenant_id, user,
           entity_type="mcp_tool_version", action="deprecate",
           entity_id=row.id, detail=f"tool={tool_name} version={version}")
    return {"tool_name": tool_name, "version": row.version, "deprecated": row.deprecated}


@router.get("/tools/{tool_name}/audit")
def list_tool_audit(
    tool_name: str,
    limit: int = 50,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
):
    """执行审计轨迹（C-5.1）：新→旧，仅坐标/统计，不含结果/错误正文。"""
    _require_mcp_permission(db, auth, "mcp.read")
    registry = ToolRegistry(db, auth.tenant_id)
    if not registry.tool_exists(tool_name):
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{tool_name}' not registered for this tenant",
        )
    bounded_limit = min(max(limit, 1), 200)
    executor = ToolExecutor(db, auth)
    rows = executor.list_executions(tool_name, limit=bounded_limit)
    return {
        "tool_name": tool_name,
        "total": len(rows),
        "executions": [
            {
                "execution_id": r.execution_id,
                "status": r.status,
                "success": r.success,
                "tool_version": r.tool_version,
                "token_count": r.token_count,
                "duration_ms": r.duration_ms,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
                "error_code": r.error_code,
            } for r in rows
        ],
    }


# ----------------------------------------------------------------------
# C-5.2 — Tool dependency graph surface（D-10）
#
# 声明（mcp.manage）/ 查询（mcp.read）分离，复用 C-5.1 权限点；
# 环/自依赖/重复声明 fail closed（409），未登记工具 404；
# executor 侧对传递闭包做可用性门禁（见 mcp_runtime/executor.py）。
# ----------------------------------------------------------------------

@router.get("/tools/{tool_name}/dependencies")
def list_tool_dependencies(
    tool_name: str,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
):
    """直接依赖边列表（C-5.2，mcp.read）。"""
    _require_mcp_permission(db, auth, "mcp.read")
    registry = ToolRegistry(db, auth.tenant_id)
    if not registry.tool_exists(tool_name):
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{tool_name}' not registered for this tenant",
        )
    edges = registry.list_dependencies(tool_name)
    return {
        "tool_name": tool_name,
        "dependencies": [
            {
                "depends_on": e.depends_on_tool.tool_name,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            } for e in edges
        ],
        "total": len(edges),
    }


@router.get("/tools/{tool_name}/dependencies/closure")
def get_tool_dependency_closure(
    tool_name: str,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
):
    """传递闭包 + 可用性视图（C-5.2，mcp.read）。

    ``unavailable`` 即 executor 可用性门禁的判定输入：任一传递依赖
    未登记/已禁用 → 该工具当前不可执行（fail closed）。
    """
    _require_mcp_permission(db, auth, "mcp.read")
    registry = ToolRegistry(db, auth.tenant_id)
    if not registry.tool_exists(tool_name):
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{tool_name}' not registered for this tenant",
        )
    closure = registry.get_dependency_closure(tool_name)
    unavailable = registry.check_dependencies_available(tool_name)
    return {
        "tool_name": tool_name,
        "closure": closure,
        "unavailable": unavailable,
        "available": not unavailable,
    }


@router.post("/tools/{tool_name}/dependencies")
def declare_tool_dependency(
    tool_name: str,
    body: _DependencyDeclaration,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
):
    """声明工具依赖（C-5.2，mcp.manage）。

    404：工具或依赖目标未在本租户登记；
    409：自依赖 / 重复声明 / 会形成环（服务层全图环检测，fail closed）。
    """
    _require_mcp_permission(db, auth, "mcp.manage")
    registry = ToolRegistry(db, auth.tenant_id)
    if not registry.tool_exists(tool_name):
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{tool_name}' not registered for this tenant",
        )
    if not registry.tool_exists(body.depends_on):
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{body.depends_on}' not registered for this tenant",
        )
    try:
        edge = registry.add_dependency(tool_name, body.depends_on)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))

    _audit(db, auth.tenant_id, user,
           entity_type="mcp_tool_dependency", action="declare",
           entity_id=edge.id,
           detail=f"tool={tool_name} depends_on={body.depends_on}")
    return {
        "id": edge.id,
        "tool_name": tool_name,
        "depends_on": body.depends_on,
        "created_at": edge.created_at.isoformat() if edge.created_at else None,
    }


@router.delete("/tools/{tool_name}/dependencies/{depends_on}")
def remove_tool_dependency(
    tool_name: str,
    depends_on: str,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
):
    """移除工具依赖边（C-5.2，mcp.manage；边不存在 → 404）。"""
    _require_mcp_permission(db, auth, "mcp.manage")
    registry = ToolRegistry(db, auth.tenant_id)
    removed = registry.remove_dependency(tool_name, depends_on)
    if not removed:
        raise HTTPException(
            status_code=404,
            detail=f"Dependency '{tool_name}' -> '{depends_on}' not found",
        )

    _audit(db, auth.tenant_id, user,
           entity_type="mcp_tool_dependency", action="remove",
           detail=f"tool={tool_name} depends_on={depends_on}")
    return {"tool_name": tool_name, "depends_on": depends_on, "removed": True}


@router.get("/graph/topological")
def get_tool_graph_topological(
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
):
    """租户工具依赖图拓扑序（C-5.2，mcp.read；纯计划视图，不触发执行）。

    依赖在前、tool_name 字典序保确定性；409 = 图中存在环（声明时已预防，
    此处为纵深防御）。
    """
    _require_mcp_permission(db, auth, "mcp.read")
    registry = ToolRegistry(db, auth.tenant_id)
    try:
        order = registry.topological_order()
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"order": order, "total": len(order)}


# ----------------------------------------------------------------------
# C-5.3 — Tool composition execution（D-11）
# ----------------------------------------------------------------------

@router.post("/compositions/execute")
def execute_mcp_composition(
    body: _CompositionExecuteRequest,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
):
    """执行多工具编排（C-5.3，mcp.read；per-tool 权限在 executor 内强制执行）。

    契约（D-11）：步骤顺序须满足已声明依赖图的线性扩展（违则 409 零执行）；
    参数 ``$ref`` 引用先前步骤结果（不可解析 → 该步失败并中止）；首败中止；
    per-step execution_id 确定性派生 → 幂等重放（失败编排终态不复活）；
    每步经 ``ToolExecutor.execute_tool`` 全门禁链（权限/幂等/依赖可用性/
    参数校验/版本/审计），不新建执行路径、不引入写能力。

    错误映射：404 步骤工具未登记/禁用；409 顺序违例或 execution_id 复用
    形态冲突；400 结构/静态参数校验失败。运行时步骤失败不进 HTTP 错误，
    而在响应体内以 ``success=False`` + ``aborted_at`` 报告。
    """
    _require_mcp_permission(db, auth, "mcp.read")
    executor = CompositionExecutor(db, auth)
    try:
        result = executor.execute_composition(
            steps=[{"tool": s.tool, "params": s.params} for s in body.steps],
            execution_id=body.execution_id,
        )
    except CompositionError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

    # Phase 48：编排调用（逐步可能有真实副作用）→ 审计；只记坐标/统计。
    _audit(db, auth.tenant_id, user,
           entity_type="mcp_composition", action="execute",
           detail=(f"steps={result['total']} execution={result['execution_id']} "
                   f"success={result['success']}"))
    return result


@router.get("/compositions/{execution_id}")
def get_mcp_composition(
    execution_id: str,
    auth: MCPAuthContext = Depends(_resolve_context),
    db: Session = Depends(get_db),
):
    """composition 只读回放视图（C-5.3，mcp.read）。

    按 execution_id 前缀从 ``mcp_executions`` 重构步骤坐标（不返回 result
    body，与 audit 端点同款纪律）；本租户无此 composition → 404（不泄露
    跨租户存在性）。
    """
    _require_mcp_permission(db, auth, "mcp.read")
    executor = CompositionExecutor(db, auth)
    summary = executor.load_composition(execution_id)
    if summary is None:
        raise HTTPException(
            status_code=404,
            detail=f"Composition '{execution_id}' not found for this tenant",
        )
    return summary
