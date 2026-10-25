"""006C-R — Bid Commander dedicated project-scoped API（恰好 3 个端点）。

边界（冻结红线）：
- 服务端认证（Fail Closed 401/403）+ Identity Bridge + 独立强制 RBAC/租户/项目作用域。
- 不接弱路由 projects.py / scorestrategy.py 的授权；本路由自带独立强制鉴权链。
- 不暴露前端、不建新表/迁移、不设第二 AI 权威、无 ``/commands/{id}/execute``
  通用命令执行端点、无第四端点。
- 仅 3 个端点：
    GET  /api/projects/{project_id}/bid-commander/situation      (CMD-01)
    GET  /api/projects/{project_id}/bid-commander/actions        (CMD-02 + CMD-03)
    POST /api/projects/{project_id}/bid-commander/advisory-runs  (advisory.reanalyze.v1 = CMD-04)

设计：
- 服务端构造 006B ``AccessContext``（tenant_id / project_tenant_id / project_id /
  user_id / tenant_user_id / permissions），**绝不**信任客户端上送的 tenant/role/actor。
- Situation / Actions 暴露冻结的 006B 应用基础；当前未接线任何 source provider，
  所有 12 个 SITUATION_DIMENSIONS 一律 DEGRADED(source-not-wired)（不伪造 ready）。
- Advisory 仅路由到既有 Business AI / ExternalDispatch 权威（reuse
  business_ai_launcher），不建第二 AIJob authority、不直接调 Provider/WorkBuddy。
- **抽象层分离**：Commander 命令 ID（advisory.reanalyze.v1 = CMD-04）与 Business AI
  任务类型（analysis.suggest = 既有 8 个内置之一）是两个不同层；映射只发生在服务端，
  Commander 绝不新建第 9 个 Business AI 任务类型。
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

import ai_task_registry as registry
import business_ai_context as ctx_builder
import business_ai_launcher as launcher
import rbac as rbac_service
from auth import get_current_user
from commander.contracts import (
    AccessContext,
    AttentionItem,
    AuthorizationError,
    CommandAvailability,
    NextAction,
    SourceAvailability,
    SourceSnapshot,
    Situation,
)
from commander.orchestrator import CommanderOrchestrator
# 具体实现位于 commander 包之外：commander/ 为纯应用层（禁止持久化依赖，
# 由 test_AJ_no_database_persistence 静态守卫），故 canonical 数据源适配器
# 置于服务端 commander_sources.py。
from commander_sources import build_source_providers
from database import get_db
from canonical_project import resolve_biz_project_for_user
from identity_bridge import resolve_principal
from models import Tender, User

# 恰好 3 个 project-scoped 端点。前缀中的 {project_id} 由 FastAPI 路由解析。
def _audit(db: Session, tenant_id: int, user=None, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 48：写操作审计（detail 只记坐标/统计）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


router = APIRouter(prefix="/api/projects/{project_id}/bid-commander", tags=["bid-commander"])

# ----------------------------------------------------------------------
# Commander 命令 ID ↔ Business AI 任务类型（两个不同抽象层，服务端受控映射）
# ----------------------------------------------------------------------
# 命令层：Commander 命令 ID = advisory.reanalyze.v1（006B 冻结 13 命令之一，CMD-04）。
_COMMANDER_ADVISORY_COMMAND = "advisory.reanalyze.v1"
# 能力层：既有 Business AI 任务类型 = analysis.suggest（既有 8 个内置任务类型之一）。
# Commander 绝不新建第 9 个 Business AI 任务类型，只允许服务端映射到既有受治理能力。
_ADVISORY_BUSINESS_TASK = "analysis.suggest"

_COMMANDER_TO_BUSINESS_TASK = {
    _COMMANDER_ADVISORY_COMMAND: _ADVISORY_BUSINESS_TASK,
}

# 客户端不得提供的服务端权威键：出现即 422 fail closed，绝不静默忽略或采信。
_CLIENT_FORBIDDEN_KEYS = (
    "task_type",         # 业务任务类型由服务端映射决定
    "business_refs",     # 权威输入由服务端从项目状态推导
    "requested_by",      # actor 由服务端身份决定
    "tenant_id",         # 租户由项目作用域决定
    "actor",             # actor 由服务端身份决定
    "formal_target",     # 正式落库目标不由客户端决定
    "provider",          # 不得指定 provider
    "model",             # 不得指定 model
    "context_builder",   # context 由既有 builder 决定
)


# ----------------------------------------------------------------------
# 服务端 AccessContext 构造（项目优先租户解析 + Identity Bridge + RBAC）
# ----------------------------------------------------------------------

def _resolve_access(db: Session, user: User, project_id: int):
    """构造服务端 AccessContext，并完成项目优先租户解析与跨租户拒绝。

    - 用服务端可信租户集合过滤项目，避免跨租户泄露项目存在性（404 不泄露）。
    - Identity Bridge 解析 TenantUser（未绑定 → 403）。
    - RBAC 权限为服务端聚合的 frozen 集合（跨租户返回空集）。
    """
    # canonical 权威收敛（§6）：以 BizProject / biz_projects 为唯一项目权威，
    # 不再查询 legacy Project；跨租户/不存在统一 404（fail-closed）。
    project = resolve_biz_project_for_user(db, user, project_id)
    tenant_id = project.tenant_id

    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(403, "身份未绑定或不可用（fail closed）")

    permissions = frozenset(rbac_service.permissions_of_user(db, tenant_id, principal.id))
    ctx = AccessContext(
        tenant_id=str(tenant_id),
        project_tenant_id=str(project.tenant_id),
        project_id=str(project_id),
        user_id=str(user.id),
        tenant_user_id=str(principal.id),
        permissions=permissions,
    )
    return ctx, tenant_id, project


# ----------------------------------------------------------------------
# 序列化（冻结结构透传，不增不减）
# ----------------------------------------------------------------------

def _serialize_snapshot(snap: SourceSnapshot) -> dict:
    return {
        "source": snap.source,
        "availability": snap.availability.value,
        "reason": snap.reason,
        "payload": snap.payload,
    }


def _serialize_situation(situation: Situation) -> dict:
    return {
        "project_scope": situation.project_scope,
        "dimensions": {
            dim: _serialize_snapshot(snap)
            for dim, snap in situation.dimensions.items()
        },
    }


def _serialize_attention(item: AttentionItem) -> dict:
    return {
        "source": item.source,
        "reason": item.reason,
        "evidence": item.evidence,
        "related_object": item.related_object,
        "related_command_id": item.related_command_id,
        "related_next_action": item.related_next_action,
        "source_availability": (
            item.source_availability.value if item.source_availability else None
        ),
        "severity": item.severity,
    }


def _serialize_next_action(action: NextAction) -> dict:
    return {
        "command_id": action.command_id,
        "reason": action.reason,
        "affected_reference": action.affected_reference,
        "evidence": action.evidence,
        "execution_owner": action.execution_owner,
        "availability": action.availability.value,
        "human_gate": action.human_gate,
        "result_authority": action.result_authority,
        "fail_closed_reason": action.fail_closed_reason,
    }


# ----------------------------------------------------------------------
# 端点
# ----------------------------------------------------------------------

@router.get("/situation")
def get_situation(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """CMD-01 — 项目级 Situation 投影（只读、非权威、derived）。

    006C-R：source provider 已接线到 canonical 权威（BizProject → Tender →
    评分/策略/选型/报价/组装），故多数维度为 AVAILABLE；canonical 尚无持久化
    的维度（workflow / milestones / results_readiness）仍诚实 DEGRADED，
    绝不伪造 ready/complete。
    """
    ctx, tenant_id, project = _resolve_access(db, user, project_id)
    orch = CommanderOrchestrator(providers=build_source_providers(db, tenant_id, project_id))
    try:
        situation = orch.build_situation(ctx, str(project_id))
    except AuthorizationError as e:
        raise HTTPException(403, f"缺少 project.read 权限: {e}")
    return _serialize_situation(situation)


@router.get("/actions")
def get_actions(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """CMD-02 + CMD-03 — Attention 列表 + Next-Action 计划（只读、非权威）。

    Attention 由 Situation 派生（每个非 AVAILABLE 维度一条，保留来源证据）；
    Next-Action 由注册表 + 权限/可用性门控推导；不可执行项透明暴露，绝不静默可执行。
    """
    ctx, tenant_id, project = _resolve_access(db, user, project_id)
    orch = CommanderOrchestrator(providers=build_source_providers(db, tenant_id, project_id))
    try:
        situation = orch.build_situation(ctx, str(project_id))
        attention = orch.derive_attention(situation)
        actions = orch.plan_next_actions(ctx, str(project_id), situation, attention)
    except AuthorizationError as e:
        raise HTTPException(403, f"缺少 project.read 权限: {e}")
    return {
        "situation": _serialize_situation(situation),
        "attention": [_serialize_attention(a) for a in attention],
        "next_actions": [_serialize_next_action(a) for a in actions],
    }


@router.post("/advisory-runs")
def create_advisory_run(
    project_id: int,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """CMD-04 — Commander advisory（request-only, human-gated），服务端映射既有能力。

    抽象层分离（关键红线）：
    - 命令层：Commander 命令 ID = advisory.reanalyze.v1（006B 冻结 13 命令之一，CMD-04）。
    - 能力层：既有 Business AI 任务类型 = analysis.suggest（既有 8 个内置任务类型之一）。
    Commander 绝不新建第 9 个 Business AI 任务类型，只做服务端受控映射。

    客户端不得指定 task_type / business_refs / requested_by / tenant / actor /
    formal_target / provider / model / context_builder（出现即 422 fail closed）。
    权威 tender 由服务端从项目状态推导，不信任客户端 tender 归属。
    委托既有 business_ai_launcher：WORKBUDDY → AITaskPackage + ExternalDispatch +
    Attempt；PLATFORM_AI → AIJob（capability 未配置则诚实拒绝，不伪造）。
    绝不创建第二套 AIJob authority、绝不直接调 Provider/WorkBuddy。
    """
    ctx, tenant_id, project = _resolve_access(db, user, project_id)

    # 强制 RBAC：项目作用域要求 project.read，advisory 命令声明 analysis.read。
    try:
        ctx.require_permission("project.read")
        ctx.require_permission("analysis.read")
    except AuthorizationError as e:
        raise HTTPException(403, f"权限不足: {e}")

    # 1) 客户端权威字段一律 fail closed（不静默忽略、不采信）。
    forbidden = [k for k in _CLIENT_FORBIDDEN_KEYS if k in payload]
    if forbidden:
        raise HTTPException(
            422, f"客户端不得指定服务端权威字段 {sorted(forbidden)}（fail closed）"
        )

    # 2) Commander 命令意图（本端点专属 CMD-04；不匹配则 fail closed）。
    command_id = payload.get("command_id") or _COMMANDER_ADVISORY_COMMAND
    if command_id != _COMMANDER_ADVISORY_COMMAND:
        raise HTTPException(
            422,
            f"本端点仅支持 Commander 命令 {_COMMANDER_ADVISORY_COMMAND}；"
            f"收到 {command_id!r}（不支持的命令 fail closed）",
        )

    # 3) 服务端受控映射：命令 ID → 既有 Business AI 任务类型。
    business_task_type = _COMMANDER_TO_BUSINESS_TASK[command_id]

    # Commander 不得成为绕过既有能力权限的后门：映射后任务自身所需权限一并强制。
    # （launcher 不校验任务权限，故此处必须显式补齐，避免经 Commander 提权。）
    mapped_task = registry.get_task_type(business_task_type)
    try:
        for perm in mapped_task.required_permissions:
            ctx.require_permission(perm)
    except AuthorizationError as e:
        raise HTTPException(
            403, f"权限不足（映射任务 {business_task_type} 要求权限）: {e}"
        )

    execution_mode = payload.get("execution_mode")
    if execution_mode not in ("PLATFORM_AI", "WORKBUDDY"):
        raise HTTPException(422, "execution_mode 必须为 PLATFORM_AI 或 WORKBUDDY")

    # 4) 权威 tender 由服务端从项目状态推导（租户 + 项目双作用域），不信任客户端。
    tender = (
        db.query(Tender)
        .filter(Tender.biz_project_id == project_id, Tender.tenant_id == tenant_id)
        .order_by(Tender.id)
        .first()
    )
    if tender is None:
        raise HTTPException(404, "项目下无可用招标，权威输入缺失（fail closed）")

    try:
        launch = launcher.launch_business_ai(
            db,
            tenant_id,
            int(ctx.tenant_user_id),
            task_type=business_task_type,                 # 服务端映射，非客户端输入
            execution_mode=execution_mode,
            business_refs={"tender_id": tender.id},       # 服务端推导的权威输入
            instruction=(payload.get("instruction") or "") or "",
            allowed_document_ids=None,
            preview_manifest_digest=None,
            idempotency_key=payload.get("idempotency_key"),
            requested_by=str(ctx.tenant_user_id),         # 服务端 actor，非客户端输入
        )
    except registry.ExecutionModeNotAllowedError as e:
        raise HTTPException(422, str(e))
    except registry.ForbiddenClientFieldError as e:
        raise HTTPException(422, str(e))
    except registry.MissingAuthoritativeInputError as e:
        raise HTTPException(422, str(e))
    except ctx_builder.ForbiddenInstructionError as e:
        raise HTTPException(422, str(e))
    except ctx_builder.TargetNotFoundError:
        raise HTTPException(404, "业务目标不存在或不属于当前租户")
    except launcher.ContextBlockedError as e:
        raise HTTPException(422, str(e))
    except launcher.AIUnavailableError as e:
        raise HTTPException(422, str(e))
    except launcher.ContextChangedError as e:
        raise HTTPException(409, str(e))
    except launcher.ExecutionError as e:
        raise HTTPException(502, str(e))

    # Phase 48：Commander 咨询运行（服务端映射既有能力，真实创建 AITaskPackage/AIJob）→ 审计
    _audit(db, tenant_id, user, entity_type="commander_advisory", action="run",
           detail=f"project={project_id} command={_COMMANDER_ADVISORY_COMMAND}")
    return {
        "command_id": _COMMANDER_ADVISORY_COMMAND,
        "business_task_type": business_task_type,   # 服务端映射结果（只读证据）
        "tender_id": tender.id,                     # 服务端推导的权威输入（只读证据）
        "executable": True,
        "side_effect": "request-only",
        "human_gate": "ai_advisory",
        "result_authority": "business_ai (advisory)",
        "execution_owner": "business_ai / ExternalDispatch",
        "execution_id": launch["execution_id"],
        "mode": launch["mode"],
        "manifest_digest": launch["manifest_digest"],
        "idempotency_key": launch["idempotency_key"],
        "idempotent": launch["idempotent"],
        "created_job_id": launch.get("created_job_id"),
        "created_attempt_id": launch.get("created_attempt_id"),
        "note": (
            "request-only；Commander 命令 advisory.reanalyze.v1 经服务端映射为既有 "
            "Business AI 任务 analysis.suggest，实际受治理执行由既有 business_ai / "
            "ExternalDispatch 权威完成，Commander 不在此执行、不建第二 AI 权威"
        ),
    }
