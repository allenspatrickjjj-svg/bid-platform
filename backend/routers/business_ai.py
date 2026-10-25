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

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import ai_execution_view as view
import ai_task_registry as registry
import business_ai_context as ctx
import business_ai_launcher as launcher
import rbac as rbac_service
from auth import get_optional_current_user
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import resolve_tenant_for_user
from models import User

def _audit(db: Session, tenant_id: int, user=None, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 47：业务写审计（detail 只记坐标/统计，不记正文与评语）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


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


# ----------------------------------------------------------------------
# Context Preview（Phase 37.2 — read-only，非 execution）
# ----------------------------------------------------------------------

@router.post("/context-preview")
def context_preview(
    payload: dict = Body(...),
    tenant_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_current_user),
):
    """Business Context Preview（只读）。

    指令十九/二十：authenticated + tenant scoped + Identity Bridge + RBAC +
    business target authorized。RBAC 复用 business-domain 权限 + 该 Task Type
    的 required_permissions（不建第二套 AI permission system，无 ai.superuser/ai.all）。
    指令十七：不产生 AIJob / AITaskPackage / ExternalDispatch（Preview ≠ Execution）。
    指令十六：不回传 raw system prompt / secret / SQL / MCP path。
    """
    task_type = payload.get("task_type")
    execution_mode = payload.get("execution_mode")
    if not task_type or not execution_mode:
        raise HTTPException(422, "task_type 与 execution_mode 必填")
    # 先取 Task Type 以确定 required_permissions（未登记 → 404）。
    try:
        tt = registry.get_task_type(task_type)
    except registry.UnknownTaskTypeError:
        raise HTTPException(404, f"未登记的 task_type: {task_type}")
    # 逐权限校验：target read + task 所需权限（复用 business-domain RBAC）。
    tid, principal = _principal(db, user, tenant_id, "tender.read")
    for perm in tt.required_permissions:
        if not rbac_service.has_permission(db, tid, principal.id, perm):
            raise HTTPException(403, f"缺少 {perm} 权限（task {task_type} 需要）")
    try:
        return ctx.build_context_preview(
            db, tid, task_type, execution_mode,
            business_refs=payload.get("business_refs"),
            instruction=payload.get("instruction", "") or "",
            allowed_document_ids=payload.get("allowed_document_ids"),
        )
    except registry.ExecutionModeNotAllowedError as e:
        raise HTTPException(422, str(e))
    except registry.ForbiddenClientFieldError as e:
        raise HTTPException(422, str(e))
    except registry.MissingAuthoritativeInputError as e:
        raise HTTPException(422, str(e))
    except ctx.ForbiddenInstructionError as e:
        raise HTTPException(422, str(e))
    except ctx.LegacyMappingUnresolvedError as e:
        raise HTTPException(422, str(e))
    except ctx.TargetNotFoundError:
        # cross-tenant / 不存在 → 404，不泄露存在性（指令十九）。
        raise HTTPException(404, "业务目标不存在或不属于当前租户")


# ----------------------------------------------------------------------
# Launch（Phase 37.3 — 复用既有 execution authority，不建第二套）
# ----------------------------------------------------------------------

@router.post("/execute")
def execute(
    payload: dict = Body(...),
    tenant_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_current_user),
):
    """Business AI Launch（确认并执行）。

    指令二十三/二十四：沿用 /api/business-ai namespace，不建 /api/ai-v2；
    复用既有 execution authority（AIJob / AITaskPackage / ExternalDispatch）。
    指令六/七/十五：Server 重算 Context（TOCTOU 防护）；digest 比对；
    idempotency；跨租户 fail closed；注入拒绝；正式 authority 不自动写。
    """
    task_type = payload.get("task_type")
    execution_mode = payload.get("execution_mode")
    if not task_type or not execution_mode:
        raise HTTPException(422, "task_type 与 execution_mode 必填")
    # 先取 Task Type 以确定 required_permissions（未登记 → 404）。
    try:
        tt = registry.get_task_type(task_type)
    except registry.UnknownTaskTypeError:
        raise HTTPException(404, f"未登记的 task_type: {task_type}")
    # 逐权限校验：target read + task 所需权限（复用 business-domain RBAC）。
    tid, principal = _principal(db, user, tenant_id, "tender.read")
    for perm in tt.required_permissions:
        if not rbac_service.has_permission(db, tid, principal.id, perm):
            raise HTTPException(403, f"缺少 {perm} 权限（task {task_type} 需要）")
    requested_by = payload.get("requested_by") or (principal.username if principal else "")
    try:
        launch = launcher.launch_business_ai(
            db, tid, principal.id,
            task_type=task_type,
            execution_mode=execution_mode,
            business_refs=payload.get("business_refs"),
            instruction=payload.get("instruction", "") or "",
            allowed_document_ids=payload.get("allowed_document_ids"),
            preview_manifest_digest=payload.get("preview_manifest_digest"),
            idempotency_key=payload.get("idempotency_key"),
            requested_by=requested_by,
        )
    except registry.ExecutionModeNotAllowedError as e:
        raise HTTPException(422, str(e))
    except registry.ForbiddenClientFieldError as e:
        raise HTTPException(422, str(e))
    except registry.MissingAuthoritativeInputError as e:
        raise HTTPException(422, str(e))
    except ctx.ForbiddenInstructionError as e:
        raise HTTPException(422, str(e))
    except ctx.TargetNotFoundError:
        raise HTTPException(404, "业务目标不存在或不属于当前租户")
    except launcher.ContextBlockedError as e:
        raise HTTPException(422, str(e))
    except launcher.AIUnavailableError as e:
        raise HTTPException(422, str(e))
    except launcher.ContextChangedError as e:
        raise HTTPException(409, str(e))
    except launcher.ExecutionError as e:
        raise HTTPException(502, str(e))
    # 投影：复用 Phase37.1 read-only projection（单一真相源），合并 launcher 元数据。
    projection = view.get_execution(db, tid, launch["execution_id"])
    if projection is None:
        raise HTTPException(502, "执行已创建但投影失败")
    projection["manifest_digest"] = launch["manifest_digest"]
    projection["idempotency_key"] = launch["idempotency_key"]
    projection["idempotent"] = launch["idempotent"]
    # Phase 47：业务 AI 执行创建 → 审计（detail 只记 execution 坐标）
    _audit(db, tid, user, entity_type="business_ai_execution", action="execute",
           detail=f"execution={projection.get('execution_id')}")
    return projection
