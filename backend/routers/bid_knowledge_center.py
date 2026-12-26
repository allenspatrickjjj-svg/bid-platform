"""
Bid Knowledge Center API（TASK-AI-BID-003 Phase5.2）
知识资产中心 API 层，严格遵循：
- authentication：JWT token 验证
- RBAC：权限控制（knowledge.read / knowledge.write / knowledge.approve）
- tenant isolation：租户隔离 fail-closed
- audit：审计日志记录
- 不修改 Phase4 Workflow Contract
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status as http_status
from sqlalchemy.orm import Session
from typing import Optional, List, Dict, Any
from time_utils import utcnow

from database import get_db
from auth import get_current_user
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant
from models import User
from rbac import has_permission, assert_permission, permissions_of_user
from bid_knowledge_service import BidKnowledgeService
from knowledge_traceability import KnowledgeTraceReferenceError
# REPAIR-47A-17：兜底 500 必须脱敏。此前 7 处 ``except Exception`` 都写
# ``detail=str(e)`` / ``f"...{str(e)}"``，把服务层异常原文（可能含 SQL/DSN/路径）
# 回显给客户端，违反 api_errors 的 500 红线。
from safe_errors import internal_error
# 移除不存在的 ExecutionAuditEvent，改用 structured_logging 或 AuditEvent 模型（新增后补）

def _audit(db: Session, tenant_id: int, user=None, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 48：写操作审计（detail 只记坐标/统计）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


router = APIRouter(
    prefix="/api/bid-knowledge",
    tags=["bid-knowledge-center"],
    responses={401: {"description": "未授权"}, 403: {"description": "权限不足"}, 404: {"description": "资源未找到"}}
)


# ---------------------------------------------------------------------------
# 身份 / 租户解析（安全范式对齐：服务端解析租户 + 身份桥主体，fail closed）
# ---------------------------------------------------------------------------
class _Actor:
    """服务端解析出的操作上下文：租户 + canonical 主体（TenantUser）。"""

    def __init__(self, tenant_id: int, principal, user: User):
        self.tenant_id = tenant_id
        self.principal = principal
        self.user = user


def _resolve_actor(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    session_tenant: int = Depends(require_legacy_tenant),
) -> _Actor:
    """解析租户与身份主体。

    - 租户由服务端解析（``require_legacy_tenant``），绝不取客户端声明；
    - 主体经身份桥解析（``resolve_principal``），未绑定 → 403；
    - **绝不**把 legacy ``User.id`` 当作 TenantUser 主键使用（防数值 ID 巧合越权）。
    """
    principal = resolve_principal(db, user.id, session_tenant)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体（fail closed）")
    return _Actor(session_tenant, principal, user)


# =============================================
# 资产查询接口 - Phase5 GET /api/bid-knowledge/assets
# =============================================
@router.get("/assets", response_model=List[Dict[str, Any]])
async def get_all_assets(
    asset_types: Optional[List[str]] = Query(None, description="资产类型过滤: BidCase, FailureCase, SolutionTemplate, ProductKnowledge"),
    status: Optional[str] = Query(None, description="状态过滤: DRAFT, WAITING_HUMAN, APPROVED, ACTIVE"),
    keyword: Optional[str] = Query(None, description="关键词搜索"),
    sort_by: str = Query("quality", description="排序方式: quality, reuse, citation, recent"),
    limit: int = Query(50, description="返回条数限制"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user), actor: _Actor = Depends(_resolve_actor)
):
    """
    获取知识资产列表，支持类型过滤、状态过滤、关键词搜索、多维度排序
    - 需要权限: knowledge.read 或 bid.workflow
    - 租户自动隔离
    """
    try:
        # 权限检查：使用 RBAC 服务权限判定
        if not (has_permission(db, actor.tenant_id, actor.principal.id, "knowledge.read") or
                has_permission(db, actor.tenant_id, actor.principal.id, "bid.workflow")):
            raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="无权限访问知识资产")
        
        # 创建知识服务实例
        knowledge_service = BidKnowledgeService(db, actor.tenant_id, actor.principal)
        
        # 搜索资产
        results = knowledge_service.search_assets(
            keyword=keyword,
            asset_types=asset_types,
            status=status,
            sort_by=sort_by,
            limit=limit
        )
        
        # 审计日志：资产查询（使用 structured_logging，不再尝试不存在的 ExecutionAuditEvent）
        import logging
        logger = logging.getLogger("bid-knowledge-center")
        logger.info("KNOWLEDGE_ASSET_QUERY", extra={
            "event_id": f"audit-asset-query-{utcnow().isoformat()[:10]}",
            "tenant_id": actor.tenant_id,
            "asset_types": asset_types,
            "status": status,
            "keyword": keyword,
            "result_count": len(results),
                "user_id": actor.principal.id
        })
        
        return results
    except PermissionError as e:
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail=str(e))
    except HTTPException:
        # 权限/参数类 HTTP 异常必须原样透出，不得被吞成 500
        raise
    except Exception as e:
        raise internal_error(e, event="bid_knowledge.search")


# =============================================
# 特定资产类型接口 - Phase5 GET /api/bid-knowledge/cases / templates / failures / products
# =============================================
@router.get("/cases", response_model=List[Dict[str, Any]])
async def get_bid_cases(
    status: Optional[str] = Query(None, description="状态过滤"),
    keyword: Optional[str] = Query(None, description="关键词搜索"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user), actor: _Actor = Depends(_resolve_actor)
):
    """获取投标案例资产列表"""
    try:
        if not (has_permission(db, actor.tenant_id, actor.principal.id, "knowledge.read") or
                has_permission(db, actor.tenant_id, actor.principal.id, "bid.workflow")):
            raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="无权限访问")
        
        knowledge_service = BidKnowledgeService(db, actor.tenant_id, actor.principal)
        results = knowledge_service.search_assets(
            keyword=keyword,
            asset_types=["BidCase"],
            status=status,
            sort_by="quality",
            limit=50
        )
        return results
    except HTTPException:
        # 权限/参数类 HTTP 异常必须原样透出，不得被吞成 500
        raise
    except Exception as e:
        raise internal_error(e, event="bid_knowledge.query")


@router.get("/templates", response_model=List[Dict[str, Any]])
async def get_solution_templates(
    status: Optional[str] = Query(None, description="状态过滤"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user), actor: _Actor = Depends(_resolve_actor)
):
    """获取方案模板资产列表"""
    try:
        if not (has_permission(db, actor.tenant_id, actor.principal.id, "knowledge.read") or
                has_permission(db, actor.tenant_id, actor.principal.id, "bid.workflow")):
            raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="无权限访问")
        
        knowledge_service = BidKnowledgeService(db, actor.tenant_id, actor.principal)
        results = knowledge_service.search_assets(
            asset_types=["SolutionTemplate"],
            status=status,
            sort_by="reuse",
            limit=50
        )
        return results
    except HTTPException:
        # 权限/参数类 HTTP 异常必须原样透出，不得被吞成 500
        raise
    except Exception as e:
        raise internal_error(e, event="bid_knowledge.query")


@router.get("/failures", response_model=List[Dict[str, Any]])
async def get_failure_cases(
    status: Optional[str] = Query(None, description="状态过滤"),
    confidence_min: Optional[float] = Query(None, description="最低置信度过滤"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user), actor: _Actor = Depends(_resolve_actor)
):
    """获取失败案例资产列表，按置信度过滤"""
    try:
        if not (has_permission(db, actor.tenant_id, actor.principal.id, "knowledge.read") or
                has_permission(db, actor.tenant_id, actor.principal.id, "bid.workflow")):
            raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="无权限访问")
        
        knowledge_service = BidKnowledgeService(db, actor.tenant_id, actor.principal)
        results = knowledge_service.search_assets(
            asset_types=["FailureCase"],
            status=status,
            sort_by="citation",
            limit=50
        )
        
        # 额外按置信度过滤（Phase5 高级过滤）
        if confidence_min is not None:
            results = [r for r in results if r.get("confidence_score", 0) >= confidence_min]
        
        return results
    except HTTPException:
        # 权限/参数类 HTTP 异常必须原样透出，不得被吞成 500
        raise
    except Exception as e:
        raise internal_error(e, event="bid_knowledge.query")


@router.get("/products", response_model=List[Dict[str, Any]])
async def get_product_knowledge(
    status: Optional[str] = Query(None, description="状态过滤"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user), actor: _Actor = Depends(_resolve_actor)
):
    """获取产品知识资产列表"""
    try:
        if not (has_permission(db, actor.tenant_id, actor.principal.id, "knowledge.read") or
                has_permission(db, actor.tenant_id, actor.principal.id, "bid.workflow")):
            raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="无权限访问")
        
        knowledge_service = BidKnowledgeService(db, actor.tenant_id, actor.principal)
        results = knowledge_service.search_assets(
            asset_types=["ProductKnowledge"],
            status=status,
            sort_by="quality",
            limit=50
        )
        return results
    except HTTPException:
        # 权限/参数类 HTTP 异常必须原样透出，不得被吞成 500
        raise
    except Exception as e:
        raise internal_error(e, event="bid_knowledge.query")


# =============================================
# 质量仪表板接口 - Phase5 GET /api/bid-knowledge/quality
# =============================================
@router.get("/quality", response_model=Dict[str, Any])
async def get_knowledge_quality_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user), actor: _Actor = Depends(_resolve_actor)
):
    """
    获取知识资产中心质量仪表板数据
    - 统计指标：总资产量、平均质量分、复用率、审批率
    - 需要权限: knowledge.read
    """
    try:
        if not has_permission(db, actor.tenant_id, actor.principal.id, "knowledge.read"):
            raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="无权限访问仪表板")
        
        knowledge_service = BidKnowledgeService(db, actor.tenant_id, actor.principal)
        
        # 获取所有资产统计
        all_assets = knowledge_service.search_assets(limit=1000)
        
        # 计算仪表板指标
        total_count = len(all_assets)
        quality_scores = [a.get("quality_score", 0) for a in all_assets]
        avg_quality = sum(quality_scores) / len(quality_scores) if quality_scores else 0
        
        reuse_counts = [a.get("reuse_count", 0) for a in all_assets]
        total_reuse = sum(reuse_counts)
        avg_reuse_rate = total_reuse / total_count if total_count else 0
        
        approval_statuses = [a.get("approval_status", "DRAFT") for a in all_assets]
        approved_count = len([s for s in approval_statuses if s == "APPROVED" or s == "ACTIVE"])
        approval_rate = approved_count / total_count if total_count else 0
        
        pending_count = len([s for s in approval_statuses if s == "WAITING_HUMAN"])
        
        dashboard_data = {
            "total_assets": total_count,
            "avg_quality_score": round(avg_quality, 4),
            "avg_reuse_rate": round(avg_reuse_rate, 4),
            "approval_rate": round(approval_rate, 4),
            "pending_review_count": pending_count,
            "timestamp": utcnow().isoformat(),
            "tenant_id": actor.tenant_id
        }
        
        return dashboard_data
    except HTTPException:
        # 权限/参数类 HTTP 异常必须原样透出，不得被吞成 500
        raise
    except Exception as e:
        raise internal_error(e, event="bid_knowledge.dashboard")


# =============================================
# 审批接口 - Phase5 POST /api/bid-knowledge/review
# =============================================
@router.post("/review", response_model=Dict[str, Any])
async def review_knowledge_asset(
    asset_id: int,
    asset_type: str,
    status: str = Query(..., description="新状态: WAITING_HUMAN / APPROVED / REJECTED"),
    notes: Optional[str] = Query(None, description="审批意见"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user), actor: _Actor = Depends(_resolve_actor)
):
    """
    知识资产人工审批接口，完整 Human Gate 状态机
    - 需要权限: knowledge.approve
    - 严格遵循状态流转：DRAFT → WAITING_HUMAN → APPROVED/REJECTED → ACTIVE
    """
    try:
        # 权限检查：需 knowledge.approve
        if not has_permission(db, actor.tenant_id, actor.principal.id, "knowledge.approve"):
            raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="无权限审批知识资产")
        
        # 创建知识服务
        knowledge_service = BidKnowledgeService(db, actor.tenant_id, actor.principal)
        
        # 更新资产状态
        result = knowledge_service.update_asset_status(asset_id, asset_type, status)
        
        # 记录审批审计日志（使用 structured_logging 而非不存在的模型）
        import logging
        logger = logging.getLogger("bid-knowledge-center")
        logger.info("KNOWLEDGE_ASSET_REVIEW", extra={
            "event_id": f"audit-knowledge-review-{utcnow().isoformat()[:10]}",
            "asset_id": asset_id,
            "asset_type": asset_type,
            "new_status": status,
            "reviewer_id": actor.principal.id,
            "reviewer_name": current_user.username,
            "tenant_id": actor.tenant_id,
            "notes": notes
        })
        # 暂时跳过 AuditEvent 创建（模型不存在，后续新增），只写日志
        
        # Phase 48：知识资产审核（人工决策）→ 落 AuditLog；notes 属评语不入审计
        _audit(db, actor.tenant_id, current_user,
               entity_type="knowledge_asset", action=f"review:{status}",
               entity_id=asset_id, detail=f"type={asset_type} by={current_user.username}")
        return {
            "success": True,
            "asset_id": asset_id,
            "asset_type": asset_type,
            "new_status": status,
            "reviewer": current_user.username,
            "message": f"资产审批状态更新为 {status}"
        }
    except KnowledgeTraceReferenceError as e:
        # REPAIR-47A-12：``_get_owned_asset`` 对「资产不存在 / 不属于本租户」
        # 抛 KnowledgeTraceReferenceError（基类是 Exception，既非 ValueError
        # 也非 PermissionError），此前落到末尾 ``except Exception`` 变成
        # **500 INTERNAL_ERROR retryable:true**。语义上是"资源定位失败"，
        # 且 500+retryable 会让调用方误判为瞬时故障而反复重试。必须 404。
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND,
                            detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail=str(e))
    except HTTPException:
        # 权限/参数类 HTTP 异常必须原样透出，不得被吞成 500
        raise
    except Exception as e:
        raise internal_error(e, event="bid_knowledge.review")
