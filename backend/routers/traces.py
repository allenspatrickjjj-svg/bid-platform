"""V1.0-15 — Observability（AITrace / AuditLog / Cost）REST 访问面。

TASK-026 的 AITrace / AuditLog 服务层此前无 HTTP 面，前端无法查看
AI 调用追踪、成本、审计与成功/失败统计。本文件补上。

支持（AITrace 列表）：
- 按 tenant（路径）/ project / agent / provider / model / execution_mode /
  success（true=成功 / false=失败）过滤。
- 展示 request_id / trace_id / provider / model / latency / token / cost /
  execution_mode / failure（已白名单截断）。

聚合（trace_summary）：总量 / token / cost / 成功失败 / 平均延迟 / 分组。

审计（AuditLog）：按 tenant / entity_type / entity_id 过滤。

【红线】展示字段仅为 AITrace/AuditLog 列，代码无 API Key / Authorization /
Secret / raw prompt 存储，故无敏感信息泄漏面；跨租户读取由 tenant_id
路径强制隔离（跨租户 404 / 列表空集）。
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db, serialize
from observability import (
    ObservabilityError,
    get_trace,
    list_audits,
    list_traces,
    trace_summary,
)

router = APIRouter(prefix="/api", tags=["observability"])


def _err(e: Exception) -> HTTPException:
    if isinstance(e, ObservabilityError):
        return HTTPException(status_code=404, detail=str(e))
    return HTTPException(status_code=500, detail=str(e))


@router.get("/tenants/{tenant_id}/traces")
def list_traces_api(tenant_id: int,
                    project_id: int | None = Query(None),
                    agent: str | None = Query(None),
                    provider: str | None = Query(None),
                    model: str | None = Query(None),
                    execution_mode: str | None = Query(None),
                    success: bool | None = Query(None),
                    limit: int = Query(100),
                    db: Session = Depends(get_db)):
    try:
        return [serialize(t) for t in list_traces(
            db, tenant_id, project_id=project_id, agent=agent,
            provider=provider, model=model, execution_mode=execution_mode,
            success=success, limit=max(1, min(limit, 1000)))]
    except Exception as e:
        raise _err(e)


@router.get("/tenants/{tenant_id}/traces/summary")
def trace_summary_api(tenant_id: int,
                      project_id: int | None = Query(None),
                      agent: str | None = Query(None),
                      provider: str | None = Query(None),
                      model: str | None = Query(None),
                      execution_mode: str | None = Query(None),
                      db: Session = Depends(get_db)):
    try:
        return trace_summary(db, tenant_id, project_id=project_id, agent=agent,
                             provider=provider, model=model,
                             execution_mode=execution_mode)
    except Exception as e:
        raise _err(e)


@router.get("/traces/{trace_id}")
def get_trace_api(trace_id: str, tenant_id: int = Query(...),
                  db: Session = Depends(get_db)):
    try:
        return serialize(get_trace(db, tenant_id, trace_id))
    except Exception as e:
        raise _err(e)


@router.get("/tenants/{tenant_id}/audits")
def list_audits_api(tenant_id: int,
                    entity_type: str | None = Query(None),
                    entity_id: int | None = Query(None),
                    db: Session = Depends(get_db)):
    try:
        return [serialize(a) for a in list_audits(db, tenant_id,
                                                  entity_type=entity_type,
                                                  entity_id=entity_id)]
    except Exception as e:
        raise _err(e)