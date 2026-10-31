"""AI Gateway 基础设施只读端点（WAVE2-A + Phase B 执行查询 + C-5.4 预算治理面）。

Phase 8 + Phase B 扩展：
- GET /api/ai/health — Gateway 状态（provider 健康 / 注册计数 / 路由表）
- GET /api/ai/models — 已注册模型清单（可按 capability 过滤）
- GET /api/ai/providers — Phase B: 已注册 Provider 配置（只读）
- GET /api/ai/executions — Phase B: 租户执行记录（分页过滤）

Wave2 C-5.4（D-12）— Tenant Token Budget 治理面（canonical 契约）：
- GET  /api/ai/budget — 租户月度 Token 预算状态（配置 + 当前日历月窗口用量）
- PUT  /api/ai/budget — 创建/更新预算配置（幂等 create-or-update）

Wave2 C-5.5（D-13 scope ⑤）— Multi-Provider Routing 只读面：
- GET  /api/ai/routing — 路由拓扑（task_type → 有效候选序列 + 策略
  + 静态表原样；无鉴权，与 /health /models /providers 同级）
- GET  /api/ai/providers — 修正为返 ``_GATEWAY`` 单例真实注册表
  （消除「每次新建 build_default_registry」与单例的 diverged）

端点不触发任何业务 LLM 执行；与平台既有 ``/api/health`` 同级，
无需登录态（只读端点，敏感数据返回前过滤）。
业务 AI 执行入口仍为 WAVE1 封版 ``/api/ai/*``；
Phase B 执行记录仅暴露当前租户的审计数据。

C-5.4 预算端点契约（D-12 ⑤）：租户经 canonical ``require_legacy_tenant``
（显式 X-Tenant-ID + 活跃成员校验，禁客户端声明租户——CTL-2）；身份经
身份桥解析 TenantUser principal（未绑定 403 fail closed）；两点均需
``ai.budget.manage``（治理面最小暴露，GET/PUT 同权）；写操作经 Phase 48
audit_ops 留痕（detail 只记坐标/统计）。用量由 ``ai_executions`` 按
日历月聚合派生，无 reset 端点（reset = 删执行历史 = 毁审计 + 第二权威）。
"""
from dataclasses import dataclass
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ai_infra import (
    BudgetInputError,
    CAPABILITIES,
    GatewayError,
    RoutingError,
    TenantBudgetService,
    build_default_gateway,
)
from database import get_db
from auth import get_current_user, require_password_current
# W2-B03 P0 修复模式：require_legacy_tenant 定义在 legacy_tenant_http
# （auth 无此符号），原 `from auth import ..., require_legacy_tenant`
# 会导致本路由模块 ImportError → main.py 全应用崩溃。
from legacy_tenant_http import require_legacy_tenant
from identity_bridge import resolve_principal
from rbac import has_permission
from models import User, TenantUser

router = APIRouter(prefix="/api/ai", tags=["ai-infra"])

# 进程级单例：纯内存（mock provider + 静态路由 + 内存记账），
# import 时无副作用（不连 DB、不读密钥、不建网络）。
_GATEWAY = build_default_gateway()


@router.get("/health")
def ai_infra_health():
    """AI Gateway 基础设施健康状态。"""
    return _GATEWAY.health()


@router.get("/models")
def ai_infra_models(capability: Optional[str] = None):
    """已注册模型清单；capability 可选过滤（analysis/generation/embedding）。"""
    if capability is not None and capability not in CAPABILITIES:
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "invalid_capability",
                "detail": f"unknown capability {capability!r}",
                "supported": list(CAPABILITIES),
            },
        )
    try:
        models = _GATEWAY.describe_models(capability=capability)
    except GatewayError as exc:  # 防御性：describe_models 与上面校验同源
        raise HTTPException(status_code=400, detail={
            "error_code": exc.error_code, "detail": str(exc)}) from exc
    return {"models": models}


# =====================================================================
# Phase B: Execution Persistence API（租户执行审计）
# =====================================================================

async def get_tenant_id(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> int:
    """获取当前用户的租户 ID（从身份桥解析）。
    
    Phase B 安全约束：强制 tenant_id 必须有效，无法绕过；
    业务端点（含只读查询）必须调用此依赖。
    """
    # 从 legacy membership 解析 tenant_id（身份桥）
    from models import LegacyUserMembership
    membership = db.query(LegacyUserMembership).filter(
        LegacyUserMembership.user_id == current_user.id
    ).first()
    if membership is None or membership.tenant_id is None:
        raise HTTPException(
            status_code=403,
            detail={
                "error_code": "tenant_required",
                "detail": "User is not associated with any tenant",
            },
        )
    return membership.tenant_id


@router.get("/providers")
def ai_infra_providers():
    """已注册 AI Provider 配置（只读）—— Phase B 端点。

    返回已注册的 Provider 描述符，不含任何凭证（api_key_ref 仅示引用）；
    可用于前端 Provider 选择与状态展示。

    C-5.5（D-13 scope ⑤）修正：改返 ``_GATEWAY`` 进程级单例的**真实
    注册表**（端点所见即网关所用）——原实现每次新建
    ``build_default_registry()``，与单例 diverged。
    """
    providers = _GATEWAY.registry.list_providers()
    return {"providers": [
        {
            "provider_id": p.provider_id,
            "display_name": p.display_name,
            "enabled": p.enabled,
            "metadata": dict(p.metadata),
        } for p in providers
    ]}


@router.get("/routing")
def ai_infra_routing():
    """AI Gateway 路由拓扑（只读）—— C-5.5（D-13 scope ⑤）。

    返回每个可路由 task_type 的**有效候选序列**（链模式含 fallback
    顺序；静态模式单目标）、策略标识与静态路由表原样；无鉴权
    （与 /health /models /providers 一致的只读可观测面，不引入新
    权限点）。候选已经注册表验证（无效候选已在链内剔除）；某
    task_type 全候选无效时以 ``strategy="unavailable"`` + error
    如实呈现（fail-closed 可观测，禁静默省略）。
    """
    model_router = _GATEWAY.router
    registry = _GATEWAY.registry
    routes = {}
    for task_type in model_router.supported_task_types():
        try:
            decisions = model_router.candidates(task_type, registry)
        except RoutingError as exc:
            routes[task_type] = {
                "strategy": "unavailable",
                "candidates": [],
                "error": str(exc),
            }
            continue
        routes[task_type] = {
            "strategy": decisions[0].strategy,
            "candidates": [
                {
                    "provider_id": d.provider_id,
                    "model_id": d.model_id,
                    "capability": d.capability,
                }
                for d in decisions
            ],
        }
    return {
        "supported_task_types": list(model_router.supported_task_types()),
        "static_routes": {
            task_type: {"provider_id": provider_id, "model_id": model_id}
            for task_type, (provider_id, model_id)
            in model_router.static_routes.items()
        },
        "routes": routes,
    }


@router.get("/executions")
def ai_infra_executions(
    tenant_id: int = Depends(get_tenant_id),
    limit: int = Query(default=50, ge=1, le=200, description="返回记录数上限"),
    offset: int = Query(default=0, ge=0, description="分页偏移"),
    status: Optional[str] = Query(default=None, description="按状态过滤：success/error/pending"),
    db: Session = Depends(get_db),
):
    """当前租户的 AI 执行记录（分页）—— Phase B 端点。
    
    安全约束：
    - 仅返回当前认证用户所属租户的执行记录；
    - 只返回执行摘要（无完整 prompt/response）；
    - 失败记录含错误信息（安全截断，不泄露敏感内容）；
    - 幂等 request_id 可用于追溯具体请求。
    """
    from ai_infra.services import AIExecutionService
    service = AIExecutionService(db)
    # 查询执行记录列表（基础过滤）
    executions = service.get_executions_by_tenant(tenant_id, limit=limit, offset=offset)
    # 转换为前端可用格式（安全摘要）
    result = []
    for exec in executions:
        # 基础字段
        item = {
            "execution_id": exec.id,
            "request_id": exec.request_id,
            "trace_id": exec.trace_id,
            "model_id": exec.model_id,
            "provider_id": exec.provider_id,
            "task_type": exec.task_type,
            "status": exec.status,
            "created_at": exec.created_at,
            "started_at": exec.started_at,
            "completed_at": exec.completed_at,
            "duration_ms": exec.duration_ms,
            "total_tokens": exec.total_tokens,
            "total_cost": round(exec.estimated_cost, 6) if exec.estimated_cost else 0.0,
            "finish_reason": exec.finish_reason,
        }
        # 仅在失败时返回错误信息（截断安全）
        if exec.status == "error" and exec.error_message:
            item["error_code"] = exec.error_code
            item["error_message"] = exec.error_message[:100]  # 限制长度，安全
        result.append(item)
    # 返回分页 + 统计
    stats = service.get_execution_stats_by_tenant(tenant_id)
    return {
        "executions": result,
        "pagination": {
            "limit": limit,
            "offset": offset,
            "total": stats["total_executions"],
        },
        "stats": stats,
    }


# =====================================================================
# Wave2 C-5.4（D-12）— Tenant Token Budget（租户月度 Token 预算治理面）
# =====================================================================

def _audit(db: Session, tenant_id: int, user=None, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 48：写操作审计（detail 只记坐标/统计，镜像 mcp.py 范式）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


@dataclass
class _BudgetAuth:
    """预算端点 canonical 上下文：租户 + TenantUser principal 主键。"""

    tenant_id: int
    user_id: int  # TenantUser 主键（RBAC 主体；禁传 legacy User.id——数字碰撞越权）


def _resolve_budget_auth(
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
    tenant_id: int = Depends(require_legacy_tenant),
) -> _BudgetAuth:
    """服务端解析预算端点上下文（CTL-2 / D-06 / D-12 ⑤）。

    - 租户来自 canonical ``require_legacy_tenant``（显式 X-Tenant-ID +
      活跃成员校验，fail closed），绝不取客户端声明；
    - 主体经身份桥 ``resolve_principal`` 解析 TenantUser principal；
      未绑定 → 403（fail closed）。
    """
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体（fail closed）")
    return _BudgetAuth(tenant_id=tenant_id, user_id=principal.id)


def _require_budget_permission(db: Session, auth: _BudgetAuth) -> None:
    """D-12 ⑥ RBAC 门禁（治理面最小暴露；与 mcp 域同款 fail-closed 判定）。"""
    if not has_permission(db, auth.tenant_id, auth.user_id, "ai.budget.manage"):
        raise HTTPException(status_code=403, detail="权限不足: 需要 ai.budget.manage")


class _BudgetUpdate(BaseModel):
    """预算配置请求体（PUT 全量显式契约：两键均必填，禁半条状态）。

    - ``monthly_token_limit``：正整数月度限额；``null`` = 无限制
      （显式不限流，与 enabled=True 组合即「开启但不限量」）；
    - ``enabled``：停用开关（暂停强制而不丢失限额配置）。
    """

    monthly_token_limit: Optional[int]
    enabled: bool


@router.get("/budget")
def ai_budget_status(
    auth: _BudgetAuth = Depends(_resolve_budget_auth),
    db: Session = Depends(get_db),
):
    """租户月度 Token 预算状态（配置 + 当前日历月窗口用量）。

    D-12 ⑤：GET 与 PUT 同权（``ai.budget.manage``——预算面为治理面，
    最小暴露；GET 同时暴露配置与用量）。用量由 ``ai_executions``
    全状态 sum(total_tokens) 按日历月聚合派生（不落第二权威）。
    """
    _require_budget_permission(db, auth)
    return TenantBudgetService(db).status(auth.tenant_id)


@router.put("/budget")
def ai_budget_upsert(
    body: _BudgetUpdate,
    auth: _BudgetAuth = Depends(_resolve_budget_auth),
    db: Session = Depends(get_db),
    user: User = Depends(require_password_current),
):
    """创建/更新租户月度 Token 预算（幂等 create-or-update，一租户一行）。

    限额非法（非正整数/零/负）→ 400（``budget_invalid_input``）；
    写操作经 Phase 48 audit_ops 留痕（detail 只记坐标/统计）。
    返回写入后的完整状态（含当前窗口用量）——PUT→GET roundtrip 契约。
    """
    _require_budget_permission(db, auth)
    service = TenantBudgetService(db)
    try:
        row = service.upsert_budget(
            auth.tenant_id, body.monthly_token_limit, body.enabled)
    except BudgetInputError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error_code": exc.error_code, "detail": str(exc)},
        ) from exc
    _audit(db, auth.tenant_id, user,
           entity_type="ai_tenant_budget", action="upsert",
           entity_id=row.id,
           detail=f"limit={row.monthly_token_limit} enabled={row.enabled}")
    return service.status(auth.tenant_id)
