"""TASK-AI-BID-006 — Proposal Generation API（第四阶段）。

Exposes (10 类端点，权限全部委托服务层 Orchestrator/Assembler/QualityGate)：
- POST   /api/proposal-generation/plans                              创建计划（幂等）
- GET    /api/proposal-generation/plans                              列出计划
- GET    /api/proposal-generation/plans/{plan_id}                    计划详情（含章节）
- POST   /api/proposal-generation/plans/{plan_id}/generate-sections  展开章节任务
- GET    /api/proposal-generation/plans/{plan_id}/status             聚合状态
- POST   /api/proposal-generation/plans/{plan_id}/staleness          输入失效检测
- GET    /api/proposal-generation/plans/{plan_id}/context            招标要求与评分项（只读上下文）
- GET    /api/proposal-generation/plans/{plan_id}/quality            质量门禁
- POST   /api/proposal-generation/plans/{plan_id}/assemble           组装草稿
- GET    /api/proposal-generation/section-tasks/{id}                 章节任务详情
- POST   /api/proposal-generation/section-tasks/{id}/execute-internal 内部执行
- POST   /api/proposal-generation/section-tasks/{id}/execute-external 外部发起
- POST   /api/proposal-generation/section-tasks/{id}/advance-external 外部推进
- POST   /api/proposal-generation/section-tasks/{id}/review          章节人工审核
- POST   /api/proposal-generation/section-tasks/{id}/retry           重试
- POST   /api/proposal-generation/section-tasks/{id}/cancel          取消

安全红线（本路由层只编排，不裁决）：
- 租户：由 ``require_legacy_tenant`` 服务端会话推导（fail closed），
  绝不从请求体/查询参数取租户身份；
- 权限：一律委托服务层 ``_authorize``（bid.proposal_generation.*），
  本层不做权限放行；
- 状态：本层不直接设置任何状态机状态，全部经服务层 ``_transition``；
- 本层不写 SolutionContent.final、不自动审批、不绕过 TASK-005 Gateway。
"""
from __future__ import annotations
from time_utils import utcnow

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from legacy_tenant_http import require_legacy_tenant
from models import BizScoreItem, Requirement, ScoreCard, Solution, Tender, User
from models_proposal_generation import ProposalGenerationPlan
from proposal_assembler import ProposalAssembler
from proposal_generation_orchestrator import (
    ExternalPathError,
    InputChangedError,
    InvalidStateTransitionError,
    OrchestratorError,
    PermissionDeniedError,
    PlanNotFoundError,
    ProposalGenerationOrchestrator,
    SectionTaskNotFoundError,
    build_orchestrator_context,
)
from proposal_quality_gate import ProposalQualityGate
from safe_errors import internal_error
import business_ai_launcher as _launcher

logger = logging.getLogger("proposal-generation-router")

# 路由级租户守卫：依赖缓存按 callable 去重，端点内 Depends(require_legacy_tenant)
# 复用同一解析结果（单请求只解析/绑定一次）。
def _audit_route(db, tenant_id: int, user, *, action: str,
                 entity_id: int | None = None, detail: str = "",
                 commit: bool = True) -> None:
    """Phase 43：方案生成路由层审计（服务层已审计的动作不重复记录）。

    仅用于服务层未覆盖的路由（大纲生成 / 大纲保存与确认）。
    """
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type="proposal_outline", action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail, commit=commit)


router = APIRouter(
    prefix="/api/proposal-generation",
    tags=["proposal-generation"],
    dependencies=[Depends(require_legacy_tenant)],
)


# ----------------------------------------------------------------------
# 依赖：构造注入显式授权上下文的 Orchestrator（身份解析只在路由层）
# ----------------------------------------------------------------------

def _orchestrator(db: Session, tenant_id: int, user: User) -> ProposalGenerationOrchestrator:
    """构造服务层 Orchestrator；内部执行路径注入真实 business_ai_launcher。

    - ai_launcher：路由层注入 ``_launcher.launch_business_ai``（真实内部链），
      编排器本身不直接 import Provider，也不调 FastAPI 路由函数。
    - 外部路径：不注入 factory → 编排器默认构造 TASK-005 ExternalAgentGateway
      （绝不绕过 Gateway）。
    """
    ctx = build_orchestrator_context(db, user, tenant_id)
    return ProposalGenerationOrchestrator(db, ctx, ai_launcher=_launcher.launch_business_ai)


# ----------------------------------------------------------------------
# 错误映射（服务层异常 → HTTP）
# ----------------------------------------------------------------------

def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionDeniedError):
        return HTTPException(status_code=403, detail=str(exc))
    # REPAIR-47A-13：上面这行判的是**编排器自己的** PermissionDeniedError
    # （OrchestratorError 子类）。rbac 的 PermissionDeniedError 与它无继承关系，
    # 一旦端点 try 块内新增了 rbac 授权调用，异常会穿过全部分支落成 500，
    # 并被 api_errors 标 retryable:true（确定性授权失败被伪装成可重试故障）。
    # 这里补防御性映射，把两条链都收敛到 403。
    from rbac import PermissionDeniedError as _RbacPermissionDenied
    from identity_bridge import IdentityNotBoundError as _IdentityNotBound
    if isinstance(exc, (_RbacPermissionDenied, _IdentityNotBound)):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, (PlanNotFoundError, SectionTaskNotFoundError)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, InputChangedError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, InvalidStateTransitionError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ExternalPathError):
        return HTTPException(status_code=502, detail=str(exc))
    if isinstance(exc, OrchestratorError):
        return HTTPException(status_code=400, detail=str(exc))
    # REPAIR-47A-17：兜底 500 不得回显异常字符串（红线）。
    return internal_error(exc, event="proposal_generation.unmapped")


# ----------------------------------------------------------------------
# 请求模型（body-bound；绝不含 tenant_id / status 等权威键）
# ----------------------------------------------------------------------

class CreatePlanRequest(BaseModel):
    bid_id: int
    generation_strategy: str = "mixed"  # internal / external / mixed
    solution_id: Optional[int] = None
    context_package_id: Optional[int] = None
    section_plan: Optional[List[Dict[str, Any]]] = None
    knowledge_asset_refs: List[Dict[str, Any]] = Field(default_factory=list)
    source_document_refs: List[Dict[str, Any]] = Field(default_factory=list)


class ExecuteSectionRequest(BaseModel):
    instruction: str = ""


class ReviewSectionRequest(BaseModel):
    approved: bool
    notes: Optional[str] = None


class SubmitExternalResultRequest(BaseModel):
    """外部执行端回传的正文（人机关卡：回传后必须人工审核）。"""

    content: str = Field(..., description="外部执行端生成的正文")
    executor: str = Field("", description="执行端标识（如 WorkBuddy / 豆包 / 中转站），仅作溯源")
    note: str = Field("", description="备注（可选）")


class CancelSectionRequest(BaseModel):
    reason: str = ""


class StalenessRequest(BaseModel):
    knowledge_asset_refs: List[Dict[str, Any]] = Field(default_factory=list)
    source_document_refs: List[Dict[str, Any]] = Field(default_factory=list)


# ----------------------------------------------------------------------
# 一、计划（创建/列表/详情/聚合/失效/上下文）
# ----------------------------------------------------------------------

@router.post("/plans", response_model=Dict[str, Any])
def create_plan(
    payload: CreatePlanRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.create_plan(
            bid_id=payload.bid_id,
            generation_strategy=payload.generation_strategy,
            solution_id=payload.solution_id,
            context_package_id=payload.context_package_id,
            section_plan=payload.section_plan,
            knowledge_asset_refs=payload.knowledge_asset_refs,
            source_document_refs=payload.source_document_refs)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.get("/plans", response_model=List[Dict[str, Any]])
def list_plans(
    bid_id: Optional[int] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    # read 权限：经任一计划级操作触达服务层前先行鉴权（fail closed）。
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        orch._authorize("read")
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)
    q = db.query(ProposalGenerationPlan).filter(
        ProposalGenerationPlan.tenant_id == tenant_id)
    if bid_id is not None:
        q = q.filter(ProposalGenerationPlan.bid_id == bid_id)
    if status:
        q = q.filter(ProposalGenerationPlan.status == status)
    plans = q.order_by(ProposalGenerationPlan.plan_id.desc()).all()
    return [{
        "plan_id": p.plan_id, "bid_id": p.bid_id, "solution_id": p.solution_id,
        "status": p.status, "generation_strategy": p.generation_strategy,
        "content_hash": p.content_hash, "version": p.version,
        "created_by": p.created_by,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    } for p in plans]


@router.get("/plans/{plan_id}", response_model=Dict[str, Any])
def get_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.get_plan(plan_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/plans/{plan_id}/generate-sections", response_model=Dict[str, Any])
def generate_sections(
    plan_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.generate_section_tasks(plan_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.get("/plans/{plan_id}/status", response_model=Dict[str, Any])
def plan_status(
    plan_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.aggregate_plan_status(plan_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/plans/{plan_id}/staleness", response_model=Dict[str, Any])
def plan_staleness(
    plan_id: int,
    payload: StalenessRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.check_plan_staleness(
            plan_id,
            knowledge_asset_refs=payload.knowledge_asset_refs,
            source_document_refs=payload.source_document_refs)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.get("/plans/{plan_id}/context", response_model=Dict[str, Any])
def plan_context(
    plan_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """招标要求与评分项（只读上下文，供前端 Workbench 展示）。

    全部为只读投影：Requirement / ScoreCard / BizScoreItem 是既有权威，
    本端点只读，绝不写入。tenant 隔离由查询条件强制。
    """
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        plan = orch._get_plan(plan_id)  # 租户隔离 + NotFound（已含 read 链路外校验）
        orch._authorize("read")
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)

    tender = db.query(Tender).filter(
        Tender.id == plan.bid_id, Tender.tenant_id == tenant_id).first()
    requirements = db.query(Requirement).filter(
        Requirement.tender_id == plan.bid_id,
        Requirement.tenant_id == tenant_id).all()
    score_cards = db.query(ScoreCard).filter(
        ScoreCard.tender_id == plan.bid_id,
        ScoreCard.tenant_id == tenant_id).all()
    card_ids = [c.id for c in score_cards]
    score_items = db.query(BizScoreItem).filter(
        BizScoreItem.score_card_id.in_(card_ids),
        BizScoreItem.tenant_id == tenant_id).all() if card_ids else []

    return {
        "plan_id": plan.plan_id, "bid_id": plan.bid_id,
        "tender": ({
            "id": tender.id, "title": tender.title, "code": tender.code,
            "budget": tender.budget, "bid_deadline": tender.bid_deadline,
        } if tender else None),
        "requirements": [{
            "id": r.id, "name": r.name, "category": r.category,
            "requirement_type": r.requirement_type, "source_ref": r.source_ref,
        } for r in requirements],
        "score_cards": [{
            "id": c.id, "name": c.name, "total_score": c.total_score,
            "status": c.status,
        } for c in score_cards],
        "score_items": [{
            "id": s.id, "score_card_id": s.score_card_id, "name": s.name,
            "category": s.category, "weight": s.weight, "max_score": s.max_score,
        } for s in score_items],
    }


# ----------------------------------------------------------------------
# 二、质量门禁 + 组装
# ----------------------------------------------------------------------

@router.get("/plans/{plan_id}/quality", response_model=Dict[str, Any])
def plan_quality(
    plan_id: int,
    run_review: bool = True,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    ctx = build_orchestrator_context(db, current_user, tenant_id)
    qg = ProposalQualityGate(db, ctx)
    try:
        return qg.evaluate(plan_id, run_review=run_review)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/plans/{plan_id}/assemble", response_model=Dict[str, Any])
def assemble_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    ctx = build_orchestrator_context(db, current_user, tenant_id)
    asm = ProposalAssembler(db, ctx)
    try:
        return asm.assemble(plan_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.get("/plans/{plan_id}/draft-preview", response_model=Dict[str, Any])
def draft_preview(
    plan_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """组装草稿预览（只读；含 Version History）。

    只读 Solution 当前版本、章节/正文版本历史与组装落点。绝不写任何内容。
    """
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        plan = orch._get_plan(plan_id)
        orch._authorize("read")
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)
    if not plan.solution_id:
        raise HTTPException(status_code=404, detail="计划未绑定目标 Solution")
    sol = db.query(Solution).filter(
        Solution.id == plan.solution_id,
        Solution.tenant_id == tenant_id).first()
    if not sol:
        raise HTTPException(status_code=404, detail="目标 Solution 不存在")

    from models import SolutionChapter, SolutionSection, SolutionContent, SolutionVersion
    chapters = db.query(SolutionChapter).filter(
        SolutionChapter.solution_id == sol.id,
        SolutionChapter.tenant_id == tenant_id).order_by(SolutionChapter.order_index).all()
    chapter_ids = [c.id for c in chapters]
    sections = db.query(SolutionSection).filter(
        SolutionSection.chapter_id.in_(chapter_ids),
        SolutionSection.tenant_id == tenant_id).all() if chapter_ids else []
    section_ids = [s.id for s in sections]
    contents = db.query(SolutionContent).filter(
        SolutionContent.section_id.in_(section_ids),
        SolutionContent.tenant_id == tenant_id).all() if section_ids else []
    versions = db.query(SolutionVersion).filter(
        SolutionVersion.solution_id == sol.id,
        SolutionVersion.tenant_id == tenant_id).order_by(SolutionVersion.version_no).all()

    return {
        "plan_id": plan.plan_id, "solution_id": sol.id,
        "current_version": sol.current_version,
        "status": sol.status,
        "chapters": [{
            "id": c.id, "title": c.title, "order_index": c.order_index,
        } for c in chapters],
        "sections": [{
            "id": s.id, "chapter_id": s.chapter_id, "title": s.title,
        } for s in sections],
        "contents": [{
            "id": ct.id, "section_id": ct.section_id,
            "content_type": ct.content_type, "version_no": ct.version_no,
            "source": ct.source, "preview": (ct.content or "")[:160],
        } for ct in contents],
        "version_history": [{
            "version_no": v.version_no, "content_type": v.content_type,
            "note": v.note, "created_at": v.created_at,
        } for v in versions],
        "human_review_required": True,
    }


# ----------------------------------------------------------------------
# 三、章节任务（详情/内部/外部/推进/审核/重试/取消）
# ----------------------------------------------------------------------

@router.get("/section-tasks/{section_task_id}", response_model=Dict[str, Any])
def get_section_task(
    section_task_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.get_section_task(section_task_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/section-tasks/{section_task_id}/execute-internal", response_model=Dict[str, Any])
def execute_internal(
    section_task_id: int,
    payload: ExecuteSectionRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.execute_section_internal(
            section_task_id, instruction=payload.instruction)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/section-tasks/{section_task_id}/execute-external", response_model=Dict[str, Any])
def execute_external(
    section_task_id: int,
    payload: ExecuteSectionRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.execute_section_external(
            section_task_id, task_instruction=payload.instruction)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.get("/section-tasks/{section_task_id}/task-package", response_model=Dict[str, Any])
def section_task_package(
    section_task_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """章节写作任务包（只读投影）——多执行端共用的输入依据。

    返回结构化任务包 + 可直接复制的中文提示词（prompt 字段）。
    平台 AI / 火山豆包 / 中转站 / WorkBuddy / 本地模型拿到的都是这一份内容，
    用户无需手工整理 Prompt。缺失数据如实置空，绝不推测填充。
    """
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        orch._authorize("read")
        st = orch._get_section_task(section_task_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)
    from proposal_task_package import build_section_task_package
    try:
        return build_section_task_package(db, tenant_id, st)
    except Exception as exc:  # noqa: BLE001
        # REPAIR-47A-17：脱敏（原为 f"任务包装配失败: {exc}"，回显异常原文）
        raise internal_error(exc, event="proposal_generation.task_package")


@router.post("/section-tasks/{section_task_id}/advance-external", response_model=Dict[str, Any])
def advance_external(
    section_task_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.advance_section_external(section_task_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/section-tasks/{section_task_id}/submit-external-result", response_model=Dict[str, Any])
def submit_external_result(
    section_task_id: int,
    payload: SubmitExternalResultRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """外部执行端结果回传：正文落为 ai_draft，进入人工审核。

    对应「多执行端编写」的人机关卡：用户在 WorkBuddy / 豆包 / 其他外部 AI
    中按平台任务包成文后，把结果粘贴回平台。平台只做两件事：
      1) 把正文存为 **待审核草稿**（绝不直接成为正式版本）；
      2) 推进到 WAITING_HUMAN_REVIEW，由人工经 /review 裁决。
    人工接受后，正式方案版本由 Assembly 组装产生。
    """
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.submit_external_result(
            section_task_id, content=payload.content,
            executor=payload.executor, note=payload.note)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/section-tasks/{section_task_id}/review", response_model=Dict[str, Any])
def review_section(
    section_task_id: int,
    payload: ReviewSectionRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.review_section(
            section_task_id, approved=payload.approved, notes=payload.notes)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/section-tasks/{section_task_id}/retry", response_model=Dict[str, Any])
def retry_section(
    section_task_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.retry_section(section_task_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)


@router.post("/section-tasks/{section_task_id}/cancel", response_model=Dict[str, Any])
def cancel_section(
    section_task_id: int,
    payload: CancelSectionRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        return orch.cancel_section(section_task_id, reason=payload.reason)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)

# ---------------------------------------------------------------------------
# 章节编写思路与框架大纲
# ---------------------------------------------------------------------------


class OutlineGenerateRequest(BaseModel):
    """生成编写思路与大纲（可选由大模型起草初稿）。"""

    use_llm: bool = Field(False, description="是否由大模型起草初稿（失败自动回退规则生成）")
    context: str = Field("", description="项目概况等补充背景（供大模型起草时使用）")


class OutlineSaveRequest(BaseModel):
    """人工改写后的编写思路 / 框架大纲。"""

    thinking: str = Field("", description="针对评分点的编写思路")
    outline: str = Field("", description="框架大纲")
    confirm: bool = Field(False, description="是否同时确认为可执行依据")


@router.post("/plans/{plan_id}/outlines/generate", response_model=Dict[str, Any])
def generate_outlines(
    plan_id: int,
    payload: OutlineGenerateRequest = None,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """按真实评分项生成各章节的「编写思路 + 框架大纲」草稿。

    平台只做结构化组织：把评分点、得分条件、得分依据整理成可执行的写作思路
    与分层大纲，**不臆造任何得分点**。生成后一律为 DRAFT，
    须人工核对/改写并确认（confirm）后才作为执行端的编写依据。
    """
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        orch._authorize("execute")
        plan = orch._get_plan(plan_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)

    from models import BizScoreItem, ScoreCard
    from models_proposal_generation import (
        OUTLINE_DRAFT,
        ProposalOutline,
        ProposalSectionTask,
    )
    from proposal_assembler import SECTION_TITLES
    from proposal_outline_builder import (
        _items_for_section,
        build_section_outline,
        build_section_outline_llm,
    )

    cards = db.query(ScoreCard).filter(
        ScoreCard.tender_id == plan.bid_id,
        ScoreCard.tenant_id == tenant_id).all()
    card_ids = [c.id for c in cards]
    raw_items = (db.query(BizScoreItem)
                 .filter(BizScoreItem.score_card_id.in_(card_ids),
                         BizScoreItem.tenant_id == tenant_id).all()
                 if card_ids else [])
    # 同一招标可能挂多张评分表（含历史版本），会导致同名评分点重复出现。
    # 按 (名称, 类别, 满分) 去重，保证大纲里每条评分点只出现一次。
    items: List[Any] = []
    seen = set()
    for it in raw_items:
        key = (getattr(it, "name", None), getattr(it, "category", None),
               getattr(it, "max_score", None))
        if key in seen:
            continue
        seen.add(key)
        items.append(it)

    sections = (db.query(ProposalSectionTask)
                .filter(ProposalSectionTask.plan_id == plan.plan_id,
                        ProposalSectionTask.tenant_id == tenant_id)
                .all())
    section_types = [st.section_type for st in sections] or list(SECTION_TITLES)

    use_llm = bool(payload and payload.use_llm)
    context = (payload.context if payload else "") or ""

    generated = []
    for stype in section_types:
        title = SECTION_TITLES.get(stype, stype)
        built = None
        source = "deterministic"
        fallback_reason = ""
        picked_items = _items_for_section(items, stype) if use_llm else None
        if use_llm:
            llm_built = build_section_outline_llm(
                db, tenant_id, stype, items, section_title=title,
                context=context)
            if llm_built is None:
                fallback_reason = "大模型不可用或返回非法，已回退规则生成"
            else:
                built = llm_built
                source = "llm"
        if built is None:
            built = build_section_outline(db, tenant_id, stype, items, title)
        row = (db.query(ProposalOutline)
               .filter(ProposalOutline.tenant_id == tenant_id,
                       ProposalOutline.plan_id == plan.plan_id,
                       ProposalOutline.section_type == stype).first())
        if row is None:
            row = ProposalOutline(tenant_id=tenant_id, plan_id=plan.plan_id,
                                  section_type=stype, status=OUTLINE_DRAFT)
            db.add(row)
        row.score_item_ids = built["score_item_ids"]
        row.thinking = built["thinking"]
        row.outline = built["outline"]
        # 重新生成一律回到未确认态：人工必须重新核对（AI 草稿 ≠ 已批准）
        row.status = OUTLINE_DRAFT
        row.confirmed_by = None
        row.confirmed_at = None
        generated.append({"section_type": stype, "section_title": title,
                          "score_item_count": len(built["score_item_ids"]),
                          "missing_conditions": built["missing_conditions"],
                          "source": source,
                          "fallback_reason": fallback_reason})
    _audit_route(db, tenant_id, current_user, action="generate_outlines",
                 entity_id=plan.plan_id,
                 detail=f"generated={len(generated)} use_llm={use_llm}",
                 commit=False)
    db.commit()
    return {"success": True, "plan_id": plan.plan_id,
            "score_item_total": len(items), "use_llm": use_llm,
            "generated": generated,
            "requires_human_confirm": True}


@router.get("/plans/{plan_id}/outlines", response_model=Dict[str, Any])
def list_outlines(
    plan_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """读取各章节编写思路与大纲（含确认状态）。"""
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        orch._authorize("read")
        plan = orch._get_plan(plan_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)

    from models_proposal_generation import ProposalOutline
    from proposal_assembler import SECTION_TITLES

    rows = (db.query(ProposalOutline)
            .filter(ProposalOutline.tenant_id == tenant_id,
                    ProposalOutline.plan_id == plan.plan_id)
            .order_by(ProposalOutline.id).all())
    return {"plan_id": plan.plan_id, "outlines": [{
        "id": r.id, "section_type": r.section_type,
        "section_title": SECTION_TITLES.get(r.section_type, r.section_type),
        "score_item_ids": r.score_item_ids or [],
        "thinking": r.thinking or "", "outline": r.outline or "",
        "status": r.status,
    } for r in rows]}


@router.put("/plans/{plan_id}/outlines/{section_type}", response_model=Dict[str, Any])
def save_outline(
    plan_id: int,
    section_type: str,
    payload: OutlineSaveRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """人工改写并（可选）确认某章节的编写思路与大纲。

    确认后该大纲才会进入章节任务包，供平台 AI / MCP 豆包 / WorkBuddy / 灵犀
    等执行端按此思路编写。AI 生成 ≠ 已批准：未确认的大纲不参与任务包。
    """
    orch = _orchestrator(db, tenant_id, current_user)
    try:
        orch._authorize("execute")
        plan = orch._get_plan(plan_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc)

    from datetime import datetime

    from models_proposal_generation import (
        OUTLINE_CONFIRMED,
        OUTLINE_DRAFT,
        ProposalOutline,
    )

    row = (db.query(ProposalOutline)
           .filter(ProposalOutline.tenant_id == tenant_id,
                   ProposalOutline.plan_id == plan.plan_id,
                   ProposalOutline.section_type == section_type).first())
    if row is None:
        raise HTTPException(status_code=404, detail="该章节尚无大纲，请先生成")

    if payload.thinking.strip():
        row.thinking = payload.thinking
    if payload.outline.strip():
        row.outline = payload.outline
    if payload.confirm:
        row.status = OUTLINE_CONFIRMED
        row.confirmed_by = current_user.id
        row.confirmed_at = utcnow()
    else:
        row.status = row.status or OUTLINE_DRAFT
    # 确认（confirm=true）属人工批准动作，与普通改写区分记录
    _audit_route(db, tenant_id, current_user,
                 action="outline_confirm" if payload.confirm else "outline_update",
                 entity_id=plan.plan_id,
                 detail=f"section={section_type} status={row.status}",
                 commit=False)
    db.commit()
    return {"success": True, "section_type": section_type, "status": row.status}
