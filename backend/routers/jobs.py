"""V1.0-13 — AI 任务（Job）REST 访问面 + 结果确收列表。

TASK-012 的 AIJob 服务层此前无 HTTP 面，前端无法列出外部 AI 任务、
查看 Recommendation、进行人工确认闭环。本文件补上：
- 列出租户 AI Job（可按状态/类型过滤）
- Job 详情
- Job 结果（Recommendation）读取

人工确认（accept/reject/revise）走 V1.0-10 workspace.py 的
`/api/jobs/{job_id}/review`（human_review 幂等 + final 只由人工产生）。

设计：挂在 main.py 认证保护之下；租户隔离（跨租户 404 不暴露存在性）。
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db, serialize
from auth import require_password_current
from legacy_tenant_http import resolve_tenant_for_user
from enterprise import CrossTenantError
from job import (
    JobError,
    JobNotFoundError,
    get_job,
    get_job_result,
    list_jobs,
)

router = APIRouter(prefix="/api", tags=["bidops-jobs"])


def _err(e: Exception) -> HTTPException:
    from safe_errors import internal_error
    if isinstance(e, (JobNotFoundError, CrossTenantError)):
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    if isinstance(e, JobError):
        return HTTPException(status_code=400, detail=str(e))
    return internal_error(e)


@router.get("/jobs/{job_id}/chain")
def job_chain_api(job_id: int, tenant_id: int = Query(...),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """REPAIR-40 —— 任务全链路上下文（服务端 JOIN，禁止按 ID 猜关联）。

    只返回与 job.tender_id / job.biz_project_id 有真实外键链的对象：
    招标 → 技术分析版本 → 方案 → 报价 → 交付包 → 复盘。
    """
    resolved = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        job = get_job(db, job_id)
        if job.tenant_id != resolved:
            raise HTTPException(status_code=404, detail="任务不存在或无权访问")
    except JobNotFoundError:
        raise HTTPException(status_code=404, detail="任务不存在或无权访问")

    from models import (BizProject, DeliveryPackage, Quote, QuoteVersion,
                        Retrospective, Solution, Tender, TenderAnalysis,
                        TenderAnalysisVersion)

    tender = (db.query(Tender).filter(Tender.id == job.tender_id,
                                      Tender.tenant_id == resolved).first()
              if job.tender_id else None)
    project_id = job.biz_project_id or (tender.biz_project_id if tender else None)
    project = (db.query(BizProject).filter(BizProject.id == project_id,
                                           BizProject.tenant_id == resolved).first()
               if project_id else None)

    analysis = []
    if tender:
        analysis = (db.query(TenderAnalysisVersion)
                    .join(TenderAnalysis,
                          TenderAnalysis.id == TenderAnalysisVersion.tender_analysis_id)
                    .filter(TenderAnalysis.tenant_id == resolved,
                            TenderAnalysis.tender_id == tender.id)
                    .order_by(TenderAnalysisVersion.id.desc()).all())

    solutions = []
    quotes = []
    if tender:
        solutions = (db.query(Solution)
                     .filter(Solution.tenant_id == resolved,
                             Solution.tender_id == tender.id).all())
        quote_ids = [q.id for q in db.query(Quote).filter(
            Quote.tenant_id == resolved, Quote.tender_id == tender.id).all()]
        if quote_ids:
            quotes = (db.query(QuoteVersion)
                      .filter(QuoteVersion.tenant_id == resolved,
                              QuoteVersion.quote_id.in_(quote_ids)).all())

    delivery = []
    retro = []
    if project_id:
        delivery = (db.query(DeliveryPackage)
                    .filter(DeliveryPackage.tenant_id == resolved,
                            DeliveryPackage.biz_project_id == project_id).all())
        if tender:
            retro = (db.query(Retrospective)
                     .filter(Retrospective.tenant_id == resolved,
                             Retrospective.tender_id == tender.id).all())

    def _row(x, keys):
        return {k: getattr(x, k, None) for k in keys}

    return {
        "job_id": job.id, "job_status": job.status,
        "tenant_id": resolved, "project_id": project_id,
        "tender_id": tender.id if tender else None,
        "project": _row(project, ("id", "code", "name")) if project else None,
        "tender": _row(tender, ("id", "code", "title")) if tender else None,
        "analysis_versions": [_row(a, ("id", "version_no", "status")) for a in analysis],
        "solutions": [_row(x, ("id", "name", "status")) for x in solutions],
        "quote_versions": [_row(x, ("id", "quote_id", "version_no", "status",
                                    "source_analysis_version_id")) for x in quotes],
        "delivery_packages": [_row(x, ("id", "title", "status")) for x in delivery],
        "retrospectives": [_row(x, ("id", "status", "knowledge_status",
                                    "knowledge_document_id")) for x in retro],
        "result_available": bool(job.result_json),
    }


@router.get("/tenants/{tenant_id}/jobs")
def list_jobs_api(tenant_id: int,
                  status: str | None = Query(None),
                  job_type: str | None = Query(None),
                  project_id: int | None = Query(None),
                  limit: int | None = Query(None),
                  offset: int = Query(0),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    # BP-SEC-FIX-07：路径 tenant_id 仅是目标选择，必须经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        jobs = list_jobs(db, tenant_id, status=status, job_type=job_type,
                         project_id=project_id, limit=limit, offset=offset)
        out = []
        for j in jobs:
            d = serialize(j)
            # Recommendation 字段（不返回原始 input_json/result_json 大块）
            d["result"] = get_job_result(db, j.id) if j.result_json else None
            out.append(d)
        return out
    except Exception as e:
        raise _err(e)


@router.get("/jobs/{job_id}")
def get_job_api(job_id: int, tenant_id: int = Query(...),
                    user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        j = get_job(db, job_id)
        if j.tenant_id != tenant_id:
            raise CrossTenantError("Job 不属于该租户")
        d = serialize(j)
        d["result"] = get_job_result(db, job_id) if j.result_json else None
        return d
    except Exception as e:
        raise _err(e)


@router.get("/jobs/{job_id}/result")
def get_job_result_api(job_id: int, tenant_id: int = Query(...),
                           user=Depends(require_password_current),
                       db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        j = get_job(db, job_id)
        if j.tenant_id != tenant_id:
            raise CrossTenantError("Job 不属于该租户")
        return {"job_id": job_id, "result": get_job_result(db, job_id)}
    except Exception as e:
        raise _err(e)