"""TASK-026 — Observability / Audit / Cost 服务层（生产可观测性，Phase G）。

目标（docs/task-roadmap.md）：
- AI Trace / Request ID / Trace ID / Agent Execution / Token Usage / Cost /
  Latency / Provider / Model / Failure / Audit Log。
- 必须能够追溯：
    谁 → 在什么项目 → 使用哪个 Agent → 调用哪个 Model/Provider
    → 产生什么 AI 结果 → 谁修改 → 谁最终确认

设计：
- `trace_ai_call()`：记录一次 AI 调用（AITrace）。
  Provider / Model 通过可注入的 resolver 解析（默认 simulated），
  【不硬编码 Provider/Model】，不侵入 AI 主链（Gateway/Router/Adapter）。
- `record_audit()`：记录人工操作（谁修改 / 谁最终确认）。
- 全部按 tenant_id 隔离，跨租户默认拒绝。

边界：
- 本 TASK 不实现 TASK-027 Production（Docker / PostgreSQL / Redis / Worker）。
"""
from __future__ import annotations

import uuid
from typing import Callable, Optional

from sqlalchemy.orm import Session

from database import serialize
from models import AITrace, AuditLog
from tenant import get_tenant


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class ObservabilityError(Exception):
    """可观测性基础错误。"""


# Provider/Model 解析器类型（可注入，避免硬编码）
ProviderResolver = Callable[[], Optional[str]]
ModelResolver = Callable[[], Optional[str]]


def _default_provider_resolver() -> Optional[str]:
    """默认 Provider 解析：simulated（不硬编码具体 Provider）。"""
    return "simulated"


def _default_model_resolver() -> Optional[str]:
    """默认 Model 解析：simulated（不硬编码具体 Model）。"""
    return "simulated"


# ----------------------------------------------------------------------
# AI Trace
# ----------------------------------------------------------------------

def trace_ai_call(
    db: Session,
    tenant_id: int,
    *,
    capability: str = "",
    agent: str = "",
    project_id: int | None = None,
    user_id: int | None = None,
    request_id: Optional[str] = None,
    trace_id: Optional[str] = None,
    execution_mode: str = "simulated",
    token_usage: int = 0,
    cost: float = 0.0,
    latency_ms: int = 0,
    failure: str = "",
    result_summary: str = "",
    provider_resolver: Optional[ProviderResolver] = None,
    model_resolver: Optional[ModelResolver] = None,
) -> AITrace:
    """记录一次 AI 调用。

    provider/model 通过注入的 resolver 获取（默认 simulated，不硬编码）。
    failure 白名单化截断。
    """
    get_tenant(db, tenant_id)
    prov = (provider_resolver or _default_provider_resolver)()
    mdl = (model_resolver or _default_model_resolver)()

    tr = AITrace(
        tenant_id=tenant_id,
        request_id=request_id or f"req_{uuid.uuid4().hex[:12]}",
        trace_id=trace_id or f"trace_{uuid.uuid4().hex[:12]}",
        agent=agent or "", project_id=project_id,
        capability=capability or "",
        provider=prov or "simulated", model=mdl or "simulated",
        execution_mode=execution_mode or "simulated",
        token_usage=int(token_usage or 0),
        cost=round(float(cost or 0.0), 4),
        latency_ms=int(latency_ms or 0),
        failure="".join(ch for ch in (failure or "") if ch.isprintable())[:300],
        result_summary=(result_summary or "")[:500],
        user_id=user_id,
    )
    db.add(tr)
    db.commit()
    db.refresh(tr)
    return tr


def get_trace(db: Session, tenant_id: int, trace_id: str) -> AITrace:
    """按 trace_id 读取 trace（【V1.0-03】必须同时校验 tenant_id，禁止跨租户读取）。"""
    tr = (db.query(AITrace)
          .filter(AITrace.tenant_id == tenant_id,
                  AITrace.trace_id == trace_id)
          .first())
    if not tr:
        raise ObservabilityError(f"Trace 不存在或不属于该租户: {trace_id}")
    return tr


def list_traces(db: Session, tenant_id: int, project_id: int | None = None,
                limit: int = 100) -> list[AITrace]:
    q = db.query(AITrace).filter(AITrace.tenant_id == tenant_id)
    if project_id is not None:
        q = q.filter(AITrace.project_id == project_id)
    return q.order_by(AITrace.id.desc()).limit(limit).all()


# ----------------------------------------------------------------------
# Audit Log
# ----------------------------------------------------------------------

def record_audit(db: Session, tenant_id: int, *,
                 user_id: int | None = None, project_id: int | None = None,
                 entity_type: str = "", entity_id: int | None = None,
                 action: str = "", detail: str = "") -> AuditLog:
    """记录人工操作（谁修改 / 谁最终确认）。"""
    get_tenant(db, tenant_id)
    log = AuditLog(tenant_id=tenant_id, user_id=user_id, project_id=project_id,
                   entity_type=entity_type, entity_id=entity_id,
                   action=action, detail=(detail or "")[:500])
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def list_audits(db: Session, tenant_id: int, entity_type: str | None = None,
                entity_id: int | None = None) -> list[AuditLog]:
    q = db.query(AuditLog).filter(AuditLog.tenant_id == tenant_id)
    if entity_type:
        q = q.filter(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        q = q.filter(AuditLog.entity_id == entity_id)
    return q.order_by(AuditLog.id).all()


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _trace_dict(t: AITrace) -> dict:
    return serialize(t)


def _audit_dict(a: AuditLog) -> dict:
    return serialize(a)
