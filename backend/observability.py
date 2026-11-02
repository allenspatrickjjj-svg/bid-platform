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
                agent: str | None = None, provider: str | None = None,
                model: str | None = None, execution_mode: str | None = None,
                success: bool | None = None, limit: int = 100) -> list[AITrace]:
    """按多维过滤列出租户 trace（按时间倒序，limit 截断）。"""
    q = db.query(AITrace).filter(AITrace.tenant_id == tenant_id)
    if project_id is not None:
        q = q.filter(AITrace.project_id == project_id)
    if agent:
        q = q.filter(AITrace.agent == agent)
    if provider:
        q = q.filter(AITrace.provider == provider)
    if model:
        q = q.filter(AITrace.model == model)
    if execution_mode:
        q = q.filter(AITrace.execution_mode == execution_mode)
    if success is True:
        from sqlalchemy import or_
        q = q.filter(or_(AITrace.failure == "", AITrace.failure.is_(None)))
    elif success is False:
        q = q.filter(AITrace.failure.isnot(None), AITrace.failure != "")
    return q.order_by(AITrace.id.desc()).limit(limit).all()


def trace_summary(db: Session, tenant_id: int,
                  project_id: int | None = None,
                  agent: str | None = None, provider: str | None = None,
                  model: str | None = None,
                  execution_mode: str | None = None) -> dict:
    """AI Trace 聚合：总量 / token / cost / 成功失败 / 平均延迟 / 按 provider·model·mode 分组。"""
    rows = list_traces(db, tenant_id, project_id=project_id, agent=agent,
                       provider=provider, model=model,
                       execution_mode=execution_mode, limit=100000)

    def _group(key: str) -> dict:
        out: dict = {}
        for t in rows:
            k = getattr(t, key) or "(unknown)"
            out.setdefault(k, {"count": 0, "tokens": 0, "cost": 0.0,
                               "latency_ms": 0})
            out[k]["count"] += 1
            out[k]["tokens"] += int(t.token_usage or 0)
            out[k]["cost"] = round(out[k]["cost"] + float(t.cost or 0.0), 4)
            out[k]["latency_ms"] += int(t.latency_ms or 0)
        return out

    total = len(rows)
    success_cnt = sum(1 for t in rows if not t.failure)
    return {
        "tenant_id": tenant_id,
        "total_traces": total,
        "total_tokens": sum(int(t.token_usage or 0) for t in rows),
        "total_cost": round(sum(float(t.cost or 0.0) for t in rows), 4),
        "success_count": success_cnt,
        "failure_count": total - success_cnt,
        "avg_latency_ms": round(sum(int(t.latency_ms or 0) for t in rows) / total, 2) if total else 0.0,
        "by_provider": _group("provider"),
        "by_model": _group("model"),
        "by_execution_mode": _group("execution_mode"),
    }


# ----------------------------------------------------------------------
# Audit Log
# ----------------------------------------------------------------------

def record_audit(db: Session, tenant_id: int, *,
                 user_id: int | None = None, project_id: int | None = None,
                 entity_type: str = "", entity_id: int | None = None,
                 action: str = "", detail: str = "",
                 commit: bool = True) -> AuditLog:
    """记录人工操作；``commit=False`` 时由调用方统一提交同一事务。"""
    get_tenant(db, tenant_id)
    log = AuditLog(tenant_id=tenant_id, user_id=user_id, project_id=project_id,
                   entity_type=entity_type, entity_id=entity_id,
                   action=action, detail=(detail or "")[:500])
    db.add(log)
    if commit:
        db.commit()
        db.refresh(log)
    else:
        db.flush()
    return log


def list_audits(db: Session, tenant_id: int, entity_type: str | None = None,
                entity_id: int | None = None) -> list[AuditLog]:
    q = db.query(AuditLog).filter(AuditLog.tenant_id == tenant_id)
    if entity_type:
        q = q.filter(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        q = q.filter(AuditLog.entity_id == entity_id)
    return q.order_by(AuditLog.id).all()


def _kv(detail: str | None) -> dict[str, str]:
    """解析 ``key=value key2=value2`` 形式的审计 detail（容错，不抛异常）。"""
    out: dict[str, str] = {}
    for tok in (detail or "").split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def ai_decision_veto_report(db: Session, tenant_id: int,
                            project_id: int | None = None) -> dict:
    """D-03（Phase 54）：AI 投标建议 vs 人工决策的**分歧率报表**（只读聚合）。

    数据来源是既有审计事件，不新建表、不改写任何状态：
    - ``ai_suggestion``：每生成一条 AI 建议记 1 次（含 ``suggestion=``）；
    - ``veto_ai_suggestion``：人工最终结论与 AI 建议不一致时记 1 次
      （detail 含 ``ai=`` 与 ``human=``，见 v11 决策端点）。

    返回：
    - 顶层计数与 ``veto_rate``（= veto / referenced_decisions，分母是
      "引用了 AI 建议的人工决策数"，即 decide 审计里带 ai_suggestion= 的条数；
      没引用建议的人工决策不参与，避免把无关决策算成分母稀释分歧率）；
    - ``by_project``：按项目聚合；``veto_events``：分歧明细（可追溯 ai/human）。
    """
    q = db.query(AuditLog).filter(
        AuditLog.tenant_id == tenant_id,
        AuditLog.action.in_(["ai_suggestion", "veto_ai_suggestion", "decide"]),
    )
    if project_id is not None:
        q = q.filter(AuditLog.project_id == project_id)
    rows = q.order_by(AuditLog.id).all()

    suggestions = [r for r in rows if r.action == "ai_suggestion"]
    vetoes = [r for r in rows if r.action == "veto_ai_suggestion"]
    # 引用了 AI 建议的人工决策数（agreed=true/false 都算"参考了建议"）
    referenced = [r for r in rows
                  if r.action == "decide" and "ai_suggestion=" in (r.detail or "")]

    by_project: dict[int, dict] = {}

    def _bucket(pid: int | None) -> dict:
        key = pid if pid is not None else -1
        b = by_project.get(key)
        if b is None:
            b = {"project_id": pid, "suggestions": 0, "vetoes": 0,
                 "referenced_decisions": 0}
            by_project[key] = b
        return b

    for r in suggestions:
        _bucket(r.project_id)["suggestions"] += 1
    for r in referenced:
        _bucket(r.project_id)["referenced_decisions"] += 1

    veto_events = []
    for r in vetoes:
        kv = _kv(r.detail)
        _bucket(r.project_id)["vetoes"] += 1
        veto_events.append({
            "project_id": r.project_id,
            "audit_id": r.id,
            "ai_suggestion": kv.get("ai"),
            "human_decision": kv.get("human"),
            "suggestion_job": kv.get("suggestion_job"),
            "created_at": r.created_at,
        })

    def _rate(v: int, d: int) -> float | None:
        # 无引用建议的决策时分母为 0 —— 诚实返回 None（不伪造 0%）。
        return round(v / d, 4) if d else None

    projects_out = []
    for b in by_project.values():
        b = dict(b)
        b["veto_rate"] = _rate(b["vetoes"], b["referenced_decisions"])
        projects_out.append(b)
    projects_out.sort(key=lambda b: (b["project_id"] is None, b["project_id"] or 0))

    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "suggestions": len(suggestions),
        "vetoes": len(vetoes),
        "referenced_decisions": len(referenced),
        "veto_rate": _rate(len(vetoes), len(referenced)),
        "by_project": projects_out,
        "veto_events": veto_events,
    }


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _trace_dict(t: AITrace) -> dict:
    return serialize(t)


def _audit_dict(a: AuditLog) -> dict:
    return serialize(a)
