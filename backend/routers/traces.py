"""V1.0-15 — Observability（AITrace / AuditLog / Cost）REST 访问面。

【V1.0-55 / Phase 11.2】新增 ``/tenants/{id}/ai/metrics``：
时间窗口 + 分桶时间序列 + p50/p95 延迟 + 错误率 + provider/model/agent 多维分解。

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

from ai_metrics import (
    MAX_BUCKETS,
    MAX_SAMPLES,
    MAX_WINDOW_MINUTES,
    MetricsValidationError,
    ai_metrics,
)
from alerting import AlertingValidationError, evaluate_alerts
from database import get_db, serialize
from auth import require_password_current
from legacy_tenant_http import resolve_tenant_for_user
from observability import (
    ObservabilityError,
    get_trace,
    list_audits,
    list_traces,
    trace_summary,
)

router = APIRouter(prefix="/api", tags=["observability"])


def _err(e: Exception) -> HTTPException:
    from safe_errors import internal_error
    if isinstance(e, ObservabilityError):
        return HTTPException(status_code=404, detail=str(e))
    return internal_error(e)


@router.get("/tenants/{tenant_id}/traces")
def list_traces_api(tenant_id: int,
                    project_id: int | None = Query(None),
                    agent: str | None = Query(None),
                    provider: str | None = Query(None),
                    model: str | None = Query(None),
                    execution_mode: str | None = Query(None),
                    success: bool | None = Query(None),
                    limit: int = Query(100),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    # BP-SEC-FIX-07：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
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
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    # BP-SEC-FIX-07：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return trace_summary(db, tenant_id, project_id=project_id, agent=agent,
                             provider=provider, model=model,
                             execution_mode=execution_mode)
    except Exception as e:
        raise _err(e)


@router.get("/tenants/{tenant_id}/ai/metrics")
def ai_metrics_api(tenant_id: int,
                   window_minutes: int = Query(1440),
                   bucket_minutes: int = Query(60),
                   project_id: int | None = Query(None),
                   agent: str | None = Query(None),
                   provider: str | None = Query(None),
                   model: str | None = Query(None),
                   execution_mode: str | None = Query(None),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """Phase 11.2 指标采集：窗口内调用量 / 延迟分位 / 成本 / 错误率 + 时间序列。"""
    # BP-SEC-FIX-07：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return ai_metrics(
            db, tenant_id, window_minutes=window_minutes,
            bucket_minutes=bucket_minutes, project_id=project_id, agent=agent,
            provider=provider, model=model, execution_mode=execution_mode)
    except MetricsValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise _err(e)


@router.get("/tenants/{tenant_id}/ai/alerts")
def ai_alerts_api(tenant_id: int,
                  window_minutes: int = Query(60),
                  error_rate: float | None = Query(None),
                  p95_latency_ms: float | None = Query(None),
                  cost: float | None = Query(None),
                  min_calls: int | None = Query(None),
                  project_id: int | None = Query(None),
                  agent: str | None = Query(None),
                  provider: str | None = Query(None),
                  model: str | None = Query(None),
                  execution_mode: str | None = Query(None),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """Phase 11.3 告警：按窗口指标做阈值判定（阈值可用查询参数覆盖内置默认值）。"""
    # BP-SEC-FIX-07：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return evaluate_alerts(
            db, tenant_id, window_minutes=window_minutes,
            thresholds={"error_rate": error_rate, "p95_latency_ms": p95_latency_ms,
                        "cost": cost, "min_calls": min_calls},
            project_id=project_id, agent=agent, provider=provider, model=model,
            execution_mode=execution_mode)
    except AlertingValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise _err(e)


@router.get("/traces/{trace_id}")
def get_trace_api(trace_id: str, tenant_id: int = Query(...),
                      user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return serialize(get_trace(db, tenant_id, trace_id))
    except Exception as e:
        raise _err(e)


@router.get("/tenants/{tenant_id}/audits")
def list_audits_api(tenant_id: int,
                    entity_type: str | None = Query(None),
                    entity_id: int | None = Query(None),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    # BP-SEC-FIX-07：路径 tenant_id 需经会话成员校验（fail closed）。
    tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(a) for a in list_audits(db, tenant_id,
                                                  entity_type=entity_type,
                                                  entity_id=entity_id)]
    except Exception as e:
        raise _err(e)