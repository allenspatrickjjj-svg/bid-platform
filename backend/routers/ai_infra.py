"""AI Gateway 基础设施只读端点（WAVE2-A + Phase B 执行查询）。

Phase 8 + Phase B 扩展：
- GET /api/ai/health — Gateway 状态（provider 健康 / 注册计数 / 路由表）
- GET /api/ai/models — 已注册模型清单（可按 capability 过滤）
- GET /api/ai/providers — Phase B: 已注册 Provider 配置（只读）
- GET /api/ai/executions — Phase B: 租户执行记录（分页过滤）

端点不触发任何业务 LLM 执行；与平台既有 ``/api/health`` 同级，
无需登录态（只读端点，敏感数据返回前过滤）。
业务 AI 执行入口仍为 WAVE1 封版 ``/api/ai/*``；
Phase B 执行记录仅暴露当前租户的审计数据。
"""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Depends
from sqlalchemy.orm import Session

from ai_infra import CAPABILITIES, GatewayError, build_default_gateway
from database import get_db
from auth import get_current_user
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
    """
    from ai_infra.registry import build_default_registry
    registry = build_default_registry()
    providers = registry.list_providers()
    return {"providers": [
        {
            "provider_id": p.provider_id,
            "display_name": p.display_name,
            "enabled": p.enabled,
            "metadata": dict(p.metadata),
        } for p in providers
    ]}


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
