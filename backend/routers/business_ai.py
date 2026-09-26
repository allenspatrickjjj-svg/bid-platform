"""Phase 37.1 — Business AI Execution UX（read-only projection + task registry query）。

边界（FROZEN SPEC）：
- 本路由只暴露 **只读** 能力：
  (a) Business AI Task Type Registry 查询（服务端受控注册表元数据）；
  (b) Business AI Execution Projection 查询（聚合并投影现有 execution authority）。
- **不**提供 AI 任务执行/写库端点；Execution Projection 非新 authority。
- **不**接受前端任意 system_prompt / tenant scope / SQL / MCP path / secret。
- 全部按 tenant 隔离（resolve_tenant_for_user + 身份桥 principal + RBAC），
  跨租户默认拒绝。
- 权限：读投影需 tender.read；查询某 Task Type 详情不放宽权限。
  复用现有 business-domain RBAC，不引入第二套 AI permission system。
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import ai_execution_view as view
import ai_task_registry as registry
import rbac as rbac_service
from auth import get_optional_current_user
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import resolve_tenant_for_user
from models import User

router = APIRouter(prefix="/api/business-ai", tags=["business-ai"])


def _principal(db, user, requested, permission):
    """解析 tenant + 身份桥 principal + RBAC（复用 business-domain 权限）。"""
    if not isinstance(user, User):
        raise HTTPException(401, "未认证")
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None or not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限或未绑定身份主体")
    return tenant_id, principal


# ----------------------------------------------------------------------
# Task Type Registry（只读）
# ----------------------------------------------------------------------

@router.get("/task-types")
def list_task_types(
    tenant_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_current_user),
):
    """列出全部受控 Business AI Task Type（Registry 元数据，只读）。"""
    _principal(db, user, tenant_id, "tender.read")
    out = []
    for tt in registry.list_task_types():
        out.append({
            "task_type": tt.task_type,
            "business_domain": tt.business_domain,
            "allowed_execution_modes": list(tt.allowed_execution_modes),
            "required_permissions": list(tt.required_permissions),
            "required_authoritative_inputs": list(tt.required_authoritative_inputs),
            "optional_inputs": list(tt.optional_inputs),
            "context_builder": tt.context_builder,
            "output_type": tt.output_type,
            "review_type": tt.review_type,
            "score_simulation_applicable": tt.score_simulation_applicable,
            "human_accept_applicable": tt.human_accept_applicable,
            "formal_target": tt.formal_target,
            "retry_semantics": tt.retry_semantics,
            "description": tt.description,
        })
    return {"task_types": out, "count": len(out)}


@router.get("/task-types/{task_type}")
def get_task_type(
    task_type: str,
    tenant_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_current_user),
):
    """查询单个 Task Type 详情。未登记 → 404。"""
    _principal(db, user, tenant_id, "tender.read")
    try:
        tt = registry.get_task_type(task_type)
    except registry.UnknownTaskTypeError:
        raise HTTPException(404, f"未登记的 task_type: {task_type}")
    return {
        "task_type": tt.task_type,
        "business_domain": tt.business_domain,
        "allowed_execution_modes": list(tt.allowed_execution_modes),
        "required_permissions": list(tt.required_permissions),
        "required_authoritative_inputs": list(tt.required_authoritative_inputs),
        "optional_inputs": list(tt.optional_inputs),
        "context_builder": tt.context_builder,
        "output_type": tt.output_type,
        "review_type": tt.review_type,
        "score_simulation_applicable": tt.score_simulation_applicable,
        "human_accept_applicable": tt.human_accept_applicable,
        "formal_target": tt.formal_target,
        "retry_semantics": tt.retry_semantics,
        "description": tt.description,
    }


# ----------------------------------------------------------------------
# Execution Projection（只读，非新 authority）
# ----------------------------------------------------------------------

@router.get("/executions")
def list_executions(
    tenant_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_current_user),
):
    """聚合投影本租户全部 Business AI Execution（internal + external）。

    只读；统一 UX state（projection），底层 execution authority 不变。
    """
    tid, _ = _principal(db, user, tenant_id, "tender.read")
    views = view.list_executions(db, tid)
    return {"executions": views, "count": len(views)}


@router.get("/executions/{execution_id}")
def get_execution(
    execution_id: str,
    tenant_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_current_user),
):
    """按 execution_id（internal:<id> / external:<id>）取单条投影。"""
    tid, _ = _principal(db, user, tenant_id, "tender.read")
    v = view.get_execution(db, tid, execution_id)
    if v is None:
        raise HTTPException(404, "execution 不存在或不属于当前租户")
    return v
