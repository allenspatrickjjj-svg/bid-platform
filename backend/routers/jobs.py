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


@router.get("/tenants/{tenant_id}/jobs")
def list_jobs_api(tenant_id: int,
                  status: str | None = Query(None),
                  job_type: str | None = Query(None),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    # BP-SEC-FIX-07：路径 tenant_id 仅是目标选择，必须经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        jobs = list_jobs(db, tenant_id, status=status, job_type=job_type)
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