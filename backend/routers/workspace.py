"""V1.0-10 — 方案工作台 + AI Review + Score Simulation + Result Pipeline REST。

补齐 TASK-017/019/020/024 的 HTTP 访问面，打通前端「方案编制 → AI 评审 →
评分模拟 → 人工确认 → 最终版」闭环。

红线（严格保持）：
- AI Recommendation ≠ Final：内容写入端点只允许 ai_draft / human_edit；
  final 仅能经 `human_review(accept)` 由人工确认产生（服务层 write_content
  已强制 source=human，本层进一步禁止直接写 final）。
- 幂等：human_review 仅 awaiting_review 可确认；重复 accept/reject 拒绝。
- 租户隔离沿用服务层 CrossTenantError，跨租户 → 404 不暴露存在性。

端点：
  Solution Workspace
    GET    /api/tenants/{tid}/solutions                     列出租户方案
    POST   /api/tenants/{tid}/solutions                     创建方案
    GET    /api/solutions/{sid}                             方案详情（?tenant_id=）
    GET    /api/solutions/{sid}/chapters                    章节+小节树（?tenant_id=）
    POST   /api/solutions/{sid}/chapters                    新增章节
    POST   /api/chapters/{cid}/sections                     新增小节
    GET    /api/solutions/{sid}/mappings                    要求映射（?tenant_id=）
    POST   /api/solutions/{sid}/mappings                    建立要求映射
    POST   /api/solutions/{sid}/sections/{sec}/content      写入版本化内容（ai_draft/human_edit）
    GET    /api/solutions/{sid}/versions                    方案版本（?tenant_id=）
    GET    /api/solutions/{sid}/sections/{sec}/versions     小节版本（?tenant_id=）
  AI Review
    POST   /api/solutions/{sid}/review                      发起 AI 评审
    GET    /api/solutions/{sid}/reviews                     评审列表（?tenant_id=）
    GET    /api/reviews/{rid}                               评审详情（?tenant_id=）
  Score Simulation
    POST   /api/solutions/{sid}/simulate                    评分模拟
    POST   /api/solutions/{sid}/rescore                     重新模拟
    GET    /api/solutions/{sid}/simulations                 模拟列表（?tenant_id=）
    GET    /api/simulations/{sim_id}                        模拟详情（?tenant_id=）
  Result Pipeline（人工确认）
    POST   /api/jobs/{job_id}/process                       处理外部结果（Review+Simulation）
    POST   /api/jobs/{job_id}/review                        人工确认（accept/reject/revise）
    GET    /api/jobs/{job_id}/reviews                       确认记录（?tenant_id=）
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db, serialize
from enterprise import CrossTenantError
from tender import TenderNotFoundError
from models import SolutionChapter, SolutionSection
from solution import (
    SolutionError,
    SolutionNotFoundError,
    RequirementMappingError,
    VersionError,
    add_chapter,
    add_section,
    create_solution,
    get_solution,
    list_mappings,
    list_section_versions,
    list_solutions,
    list_solution_versions,
    map_requirement,
    write_content,
)
from review import (
    ReviewError,
    ReviewNotFoundError,
    ai_review,
    analyze_solution,
    get_review_result,
    list_reviews,
    review_detail,
)
from simulation import (
    SimulationError,
    SimulationNotFoundError,
    get_simulation,
    list_simulations,
    re_score,
    simulate_scores,
    simulation_detail,
)
from result_pipeline import (
    ResultPipelineError,
    ResultNotReadyError,
    DecisionError,
    HumanPrincipalRequiredError,
    human_review,
    list_result_reviews,
    process_result,
    _submitted_external_attempt,
)
from identity_bridge import IdentityNotBoundError
from rbac import PermissionDeniedError
from auth import require_password_current
from legacy_tenant_http import resolve_tenant_for_user
from identity_bridge import resolve_principal

router = APIRouter(prefix="/api", tags=["bidops-workspace"])

# 内容写入只允许草稿与人工编辑；final 只能走 human_review(accept)，AI 不得直接产 final
WRITABLE_CONTENT_TYPES = ("ai_draft", "human_edit")

_NOT_FOUND = (SolutionNotFoundError, ReviewNotFoundError,
              SimulationNotFoundError, TenderNotFoundError)


def _audit(db: Session, tenant_id: int, user, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 42：方案/评审/模拟/结果管线写审计（主体取身份桥）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


def _err(e: Exception) -> HTTPException:
    from safe_errors import internal_error
    if isinstance(e, CrossTenantError):
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    if isinstance(e, _NOT_FOUND):
        return HTTPException(status_code=404, detail=str(e))
    # 【Human Gate】未认证 / 身份桥未绑定 / 权限不足 —— fail closed
    if isinstance(e, HumanPrincipalRequiredError):
        return HTTPException(status_code=401, detail="需要已认证用户才能执行人工确认")
    if isinstance(e, IdentityNotBoundError):
        return HTTPException(status_code=403, detail="身份未绑定，无法执行人工确认")
    if isinstance(e, PermissionDeniedError):
        return HTTPException(status_code=403, detail="权限不足，无法执行人工确认")
    if isinstance(e, (SolutionError, ReviewError, SimulationError,
                      ResultPipelineError, RequirementMappingError,
                      VersionError, DecisionError, ResultNotReadyError)):
        return HTTPException(status_code=400, detail=str(e))
    return internal_error(e)


# ---------------------------------------------------------------- Solution

@router.get("/tenants/{tenant_id}/solutions")
def list_solution_api(tenant_id: int, db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    # BP-SEC-FIX-09：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(s) for s in list_solutions(db, tenant_id)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/solutions")
def create_solution_api(tenant_id: int, payload: dict = Body(...),
                        user=Depends(require_password_current),
                        db: Session = Depends(get_db)):
    # BP-SEC-F2-09：方案创建属业务写操作，必须先证明成员身份 + solution.write。
    from legacy_tenant_http import resolve_tenant_for_user
    from routers.bidops import _require_project_permission

    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        s = create_solution(
            db, tenant_id,
            tender_id=payload.get("tender_id"),
            name=payload.get("name", ""),
            description=payload.get("description", ""),
            strategy_id=payload.get("strategy_id"),
        )
        _audit(db, tenant_id, user, entity_type="solution", action="create",
               entity_id=s.id, detail=f"tender={payload.get('tender_id')}")
        return serialize(s)
    except Exception as e:
        raise _err(e)


@router.get("/solutions/{solution_id}")
def get_solution_api(solution_id: int, tenant_id: int = Query(...),
                         user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        s = get_solution(db, solution_id)
        if s.tenant_id != tenant_id:
            raise CrossTenantError("方案不属于该租户")
        return serialize(s)
    except Exception as e:
        raise _err(e)


@router.get("/solutions/{solution_id}/chapters")
def list_chapters_api(solution_id: int, tenant_id: int = Query(...),
                          user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        s = get_solution(db, solution_id)
        if s.tenant_id != tenant_id:
            raise CrossTenantError("方案不属于该租户")
        chapters = (db.query(SolutionChapter)
                    .filter(SolutionChapter.solution_id == solution_id,
                            SolutionChapter.tenant_id == tenant_id)
                    .order_by(SolutionChapter.order_index).all())
        sections = (db.query(SolutionSection)
                    .filter(SolutionSection.tenant_id == tenant_id,
                            SolutionSection.chapter_id.in_([ch.id for ch in chapters]))
                    .order_by(SolutionSection.order_index).all())
        by_chapter = {}
        for sec in sections:
            by_chapter.setdefault(sec.chapter_id, []).append(serialize(sec))
        return [dict(serialize(ch), sections=by_chapter.get(ch.id, []))
                for ch in chapters]
    except Exception as e:
        raise _err(e)


@router.post("/solutions/{solution_id}/chapters")
def add_chapter_api(solution_id: int, payload: dict = Body(...),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    # BP-SEC-F2-11：租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；
    # 写前必须持有 solution.write；后续服务调用与审计统一使用解析后的 tenant_id。
    from routers.bidops import _require_project_permission
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        ch = add_chapter(
            db, tenant_id, solution_id,
            title=payload.get("title", ""),
            order_index=payload.get("order_index", 0),
        )
        _audit(db, ch.tenant_id, user, entity_type="solution_chapter",
               action="create", entity_id=ch.id, detail=f"solution={solution_id}")
        return serialize(ch)
    except Exception as e:
        raise _err(e)


@router.post("/chapters/{chapter_id}/sections")
def add_section_api(chapter_id: int, payload: dict = Body(...),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    # BP-SEC-F2-11：租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；
    # 写前必须持有 solution.write；后续服务调用与审计统一使用解析后的 tenant_id。
    from routers.bidops import _require_project_permission
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        sec = add_section(
            db, tenant_id, chapter_id,
            title=payload.get("title", ""),
            order_index=payload.get("order_index", 0),
        )
        _audit(db, sec.tenant_id, user, entity_type="solution_section",
               action="create", entity_id=sec.id, detail=f"chapter={chapter_id}")
        return serialize(sec)
    except Exception as e:
        raise _err(e)


@router.get("/solutions/{solution_id}/mappings")
def list_mappings_api(solution_id: int, tenant_id: int = Query(...),
                          user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(m) for m in list_mappings(db, tenant_id, solution_id)]
    except Exception as e:
        raise _err(e)


@router.post("/solutions/{solution_id}/mappings")
def map_requirement_api(solution_id: int, payload: dict = Body(...),
                        user=Depends(require_password_current),
                        db: Session = Depends(get_db)):
    # BP-SEC-F2-11：租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；
    # 写前必须持有 solution.write；后续服务调用与审计统一使用解析后的 tenant_id。
    from routers.bidops import _require_project_permission
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        m = map_requirement(
            db, tenant_id, solution_id,
            section_id=payload.get("section_id"),
            requirement_id=payload.get("requirement_id"),
            score_item_id=payload.get("score_item_id"),
        )
        # RequirementMapping 无 tenant_id 列：租户取请求上下文（已由服务层校验）
        _audit(db, tenant_id, user, entity_type="requirement_mapping",
               action="create", entity_id=m.id, detail=f"solution={solution_id}")
        return serialize(m)
    except Exception as e:
        raise _err(e)


@router.post("/solutions/{solution_id}/sections/{section_id}/content")
def write_content_api(solution_id: int, section_id: int,
                      payload: dict = Body(...),
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    # BP-SEC-F2-11：租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；
    # 写前必须持有 solution.write；后续服务调用与审计统一使用解析后的 tenant_id。
    from routers.bidops import _require_project_permission
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        content_type = payload.get("content_type", "ai_draft")
        if content_type not in WRITABLE_CONTENT_TYPES:
            raise VersionError(
                "content_type 仅支持 ai_draft / human_edit；final 只能由人工确认产生")
        out = write_content(
            db, tenant_id, solution_id, section_id,
            content=payload.get("content", ""),
            content_type=content_type,
            source=payload.get("source", "human" if content_type == "human_edit" else "ai"),
            note=payload.get("note", ""),
        )
        _audit(db, tenant_id, user,
               entity_type="solution_section_content", action="write",
               detail=f"solution={solution_id} section={section_id} type={content_type}")
        return out
    except Exception as e:
        raise _err(e)


@router.get("/solutions/{solution_id}/versions")
def list_solution_versions_api(solution_id: int, tenant_id: int = Query(...),
                                   user=Depends(require_password_current),
                               db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(v) for v in list_solution_versions(db, tenant_id, solution_id)]
    except Exception as e:
        raise _err(e)


@router.get("/solutions/{solution_id}/sections/{section_id}/versions")
def list_section_versions_api(solution_id: int, section_id: int,
                              tenant_id: int = Query(...),
                                  user=Depends(require_password_current),
                              db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(v) for v in list_section_versions(db, tenant_id, solution_id, section_id)]
    except Exception as e:
        raise _err(e)


# ---------------------------------------------------------------- AI Review

@router.post("/solutions/{solution_id}/review")
def review_api(solution_id: int, payload: dict = Body(...),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    # BP-SEC-F2-11：租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；
    # 写前必须持有 solution.write；后续服务调用与审计统一使用解析后的 tenant_id。
    from routers.bidops import _require_project_permission
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        if payload.get("ai", False):
            rv = ai_review(db, tenant_id, solution_id,
                           user_prompt=payload.get("user_prompt", ""))
        else:
            rv = analyze_solution(db, tenant_id, solution_id,
                                  execution_mode=payload.get("execution_mode", "simulated"),
                                  summary=payload.get("summary", ""))
        _audit(db, tenant_id, user, entity_type="solution_review", action="create",
               entity_id=rv.id,
               detail=f"solution={solution_id} mode={payload.get('execution_mode', 'simulated')}")
        return serialize(rv)
    except Exception as e:
        raise _err(e)


@router.get("/solutions/{solution_id}/reviews")
def list_reviews_api(solution_id: int, tenant_id: int = Query(...),
                         user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(r) for r in list_reviews(db, tenant_id, solution_id)]
    except Exception as e:
        raise _err(e)


@router.get("/reviews/{review_id}")
def review_detail_api(review_id: int, tenant_id: int = Query(...),
                          user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        r = get_review_result(db, review_id)
        if r.tenant_id != tenant_id:
            raise CrossTenantError("评审不属于该租户")
        return review_detail(db, review_id)
    except Exception as e:
        raise _err(e)


# ---------------------------------------------------------------- Simulation

@router.post("/solutions/{solution_id}/simulate")
def simulate_api(solution_id: int, payload: dict = Body(...),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    # BP-SEC-F2-11：租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；
    # 写前必须持有 solution.write；后续服务调用与审计统一使用解析后的 tenant_id。
    from routers.bidops import _require_project_permission
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        sim = simulate_scores(
            db, tenant_id, solution_id,
            review_id=payload.get("review_id"),
            execution_mode=payload.get("execution_mode", "simulated"),
        )
        _audit(db, sim.tenant_id, user, entity_type="score_simulation",
               action="create", entity_id=sim.id,
               detail=f"solution={solution_id} review={payload.get('review_id')}")
        return serialize(sim)
    except Exception as e:
        raise _err(e)


@router.post("/solutions/{solution_id}/rescore")
def rescore_api(solution_id: int, payload: dict = Body(...),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    # BP-SEC-F2-12：租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；
    # 写前必须持有 solution.write；服务调用与审计统一使用解析后的 tenant_id。
    from routers.bidops import _require_project_permission
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        sim = re_score(db, tenant_id, solution_id,
                       review_id=payload.get("review_id"))
        _audit(db, sim.tenant_id, user, entity_type="score_simulation",
               action="rescore", entity_id=sim.id,
               detail=f"solution={solution_id} review={payload.get('review_id')}")
        return serialize(sim)
    except Exception as e:
        raise _err(e)


@router.get("/solutions/{solution_id}/simulations")
def list_simulations_api(solution_id: int, tenant_id: int = Query(...),
                             user=Depends(require_password_current),
                         db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(s) for s in list_simulations(db, tenant_id, solution_id)]
    except Exception as e:
        raise _err(e)


@router.get("/simulations/{sim_id}")
def simulation_detail_api(sim_id: int, tenant_id: int = Query(...),
                              user=Depends(require_password_current),
                          db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        s = get_simulation(db, sim_id)
        if s.tenant_id != tenant_id:
            raise CrossTenantError("模拟结果不属于该租户")
        return simulation_detail(db, sim_id)
    except Exception as e:
        raise _err(e)


# ---------------------------------------------------------------- Result Pipeline

@router.post("/jobs/{job_id}/process")
def process_result_api(job_id: int, payload: dict = Body(...),
                       user=Depends(require_password_current),
                       db: Session = Depends(get_db)):
    # BP-SEC-F2-12：租户由会话推导（客户端 tenant_id 仅作选择项，非成员 404）；
    # 写前必须持有 solution.write；服务调用与审计统一使用解析后的 tenant_id。
    from routers.bidops import _require_project_permission
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        out = process_result(db, tenant_id, job_id)
        _audit(db, tenant_id, user, entity_type="ai_job",
               action="process_result", entity_id=job_id)
        return out
    except Exception as e:
        raise _err(e)


@router.post("/jobs/{job_id}/review")
def human_review_api(job_id: int, payload: dict = Body(...),
                     user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    """人工确认（Accept → Final / Reject / Revise）。幂等，仅 awaiting_review 可执行。

    【Human Gate】身份与租户一律来自服务端会话，绝不取自请求体：
    - ``user`` 来自已认证会话（``require_password_current``）；
    - 租户由 ``resolve_tenant_for_user`` 按成员关系校验，请求体 tenant_id 只是「选择项」；
    - 请求体 ``reviewed_by`` 被忽略，评审人身份由服务端从 TenantUser 推导。
    """
    try:
        tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
        rr = human_review(
            db, tenant_id, job_id,
            decision=payload.get("decision", ""),
            note=payload.get("note", ""),
            reviewed_by=payload.get("reviewed_by", ""),   # 仅兼容保留，服务端覆盖
            principal_user_id=user.id,
        )
        _audit(db, tenant_id, user, entity_type="ai_job", action="human_review",
               entity_id=job_id, detail=f"decision={payload.get('decision', '')}")
        return serialize(rr)
    except HTTPException:
        # resolve_tenant_for_user 已抛出语义正确的 401/403/404（跨租户/无权），
        # 直接透传，不得被 _err 兜底成 500。
        raise
    except Exception as e:
        raise _err(e)


@router.get("/jobs/{job_id}/assessment")
def job_assessment_api(job_id: int, tenant_id: int = Query(...),
                       user=Depends(require_password_current),
                       db: Session = Depends(get_db)):
    """Human reviewer material with authoritative external-result provenance."""
    from identity_bridge import require_principal
    from rbac import assert_permission
    from job import get_job, get_job_result
    from models import ReviewResult, ScoreSimulation
    import hashlib
    import json
    try:
        resolved_tenant = resolve_tenant_for_user(db, user.id, tenant_id)
        principal = require_principal(db, user.id, resolved_tenant)
        assert_permission(db, resolved_tenant, principal.id, "review.accept")
        job = get_job(db, job_id)
        if job.tenant_id != resolved_tenant:
            raise CrossTenantError("Job 不属于该租户")
        result = get_job_result(db, job_id)
        attempt = _submitted_external_attempt(db, resolved_tenant, job_id)
        digest = (hashlib.sha256(json.dumps(result, ensure_ascii=False,
                 sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
                  if isinstance(result, dict) else None)
        review = db.query(ReviewResult).filter_by(
            tenant_id=resolved_tenant, source_job_id=job_id,
            source_result_digest=digest).first() if digest else None
        simulation = db.query(ScoreSimulation).filter_by(
            tenant_id=resolved_tenant, review_id=review.id).first() if review else None
        ready = (job.status == "awaiting_review" and result is not None
                 and (attempt is None or (attempt.submission_digest == digest
                                          and review is not None and simulation is not None)))
        return {"job_id": job_id, "job_status": job.status,
                "result": result, "is_external": attempt is not None,
                "attempt_id": attempt.id if attempt else None,
                "source_result_digest": digest,
                "review": review_detail(db, review.id) if review else None,
                "simulation": simulation_detail(db, simulation.id) if simulation else None,
                "ready_for_accept": ready}
    except Exception as e:
        raise _err(e)


@router.get("/jobs/{job_id}/reviews")
def list_result_reviews_api(job_id: int, tenant_id: int = Query(...),
                                user=Depends(require_password_current),
                            db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(r) for r in list_result_reviews(db, tenant_id, job_id)]
    except Exception as e:
        raise _err(e)
