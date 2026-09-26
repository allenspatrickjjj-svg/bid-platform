"""Phase 37.1 — Business AI Execution Projection（read-only DTO，非新 authority）。

定位（FROZEN SPEC §9）：
- `BusinessAIExecutionView` 是一个**只读投影**，聚合/投影已有 execution authority：
  AIJob（internal Platform AI）/ AITaskPackage → ExternalDispatch →
  ExternalExecutionAttempt（external WorkBuddy）/ ExternalResult(=AIJob.result_json) /
  ReviewResult（评审）/ ScoreSimulation（评分模拟）/ ResultReview（人工决定）。
- **不是新的 execution authority**：不写库、不建表、不改任何底层状态机。
  统一 UX = YES；统一 execution state authority = NO（internal 与 external 状态机
  各自保留，本投影仅做 UX 映射，不反向修改底层语义）。

关联（已知现状）：AITaskPackage 与 AIJob 之间无 DB 外键，靠
``AITaskPackage.input_json.job_id``（可选）关联；外键缺失为既有事实，投影对
缺失关联 fail-soft（对应字段为 None），绝不猜测/伪造关联。

状态映射（canonical UX state，仅投影层）：
- internal AIJob.status: pending→CREATED / running→RUNNING /
  completed→COMPLETED / awaiting_review→REVIEWING / failed→FAILED / cancelled→CANCELLED
- external Attempt.status: READY→QUEUED / DISPATCHED→QUEUED / CLAIMED→CLAIMED /
  RUNNING→RUNNING / SUBMITTED→SUBMITTED / FAILED→FAILED
- 人工决定（ResultReview.decision）存在时叠加 WAITING_HUMAN → ACCEPTED/REJECTED。
"""
from __future__ import annotations

import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import (
    AIJob, AITaskPackage, ExternalDispatch, ExternalExecutionAttempt,
    ResultReview, ReviewResult, ScoreSimulation,
)


# canonical UX states（投影层枚举，不写回底层）
UX_STATES = (
    "CREATED", "QUEUED", "CLAIMED", "RUNNING", "SUBMITTED", "COMPLETED",
    "REVIEWING", "WAITING_HUMAN", "ACCEPTED", "REJECTED", "FAILED",
    "EXPIRED", "CANCELLED",
)

_INTERNAL_STATUS_MAP = {
    "pending": "CREATED",
    "running": "RUNNING",
    "completed": "COMPLETED",
    "awaiting_review": "REVIEWING",
    "failed": "FAILED",
    "cancelled": "CANCELLED",
}

_EXTERNAL_STATUS_MAP = {
    "READY": "QUEUED",
    "DISPATCHED": "QUEUED",
    "CLAIMED": "CLAIMED",
    "RUNNING": "RUNNING",
    "SUBMITTED": "SUBMITTED",
    "FAILED": "FAILED",
    "EXPIRED": "EXPIRED",
    "CANCELLED": "CANCELLED",
}


def _load_json(text: Optional[str]) -> dict:
    if not text:
        return {}
    try:
        v = json.loads(text)
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _map_internal_status(status: Optional[str]) -> str:
    return _INTERNAL_STATUS_MAP.get(status or "", "CREATED")


def _map_external_status(status: Optional[str]) -> str:
    return _EXTERNAL_STATUS_MAP.get(status or "", "QUEUED")


def _decision_overlay(ux_state: str, decision: Optional[str]) -> str:
    """人工决定叠加层：accept/reject 覆盖为最终 UX state。"""
    if decision == "accept":
        return "ACCEPTED"
    if decision == "reject":
        return "REJECTED"
    return ux_state


# ----------------------------------------------------------------------
# 单条投影
# ----------------------------------------------------------------------

def project_internal_job(db: Session, job: AIJob) -> dict:
    """把一个 internal AIJob 投影为 BusinessAIExecutionView dict。"""
    result = _load_json(job.result_json)
    review = (db.query(ResultReview)
              .filter(ResultReview.job_id == job.id, ResultReview.tenant_id == job.tenant_id)
              .order_by(ResultReview.id.desc()).first())
    decision = review.decision if review else None
    ux = _map_internal_status(job.status)
    # 有结果但尚无人工决定 → 等待人工
    if job.status in ("completed", "awaiting_review") and decision is None and result:
        ux = "WAITING_HUMAN"
    ux = _decision_overlay(ux, decision)
    return {
        "execution_id": f"internal:{job.id}",
        "mode": "PLATFORM_AI",
        "job_id": job.id,
        "task_type": job.job_type,           # internal 以 job_type 标识
        "business_target": job.capability,
        "status": job.status,                # 底层真实状态（保留）
        "ux_state": ux,                      # canonical UX 投影（非权威）
        "created_by": None,                  # AIJob 无 created_by 字段（既有事实）
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.finished_at,
        "has_result": bool(result),
        "result_ref": f"aijob:{job.id}" if result else None,
        "review_status": (review.decision if review else None),
        "simulation_status": None,           # internal job 与 simulation 无直接外键
        "human_decision": decision,
        "error": job.error_message,
        "attempt_lineage": None,             # internal 无 retry lineage（既有事实）
    }


def project_external_attempt(
    db: Session,
    attempt: ExternalExecutionAttempt,
    dispatch: Optional[ExternalDispatch],
    package: Optional[AITaskPackage],
) -> dict:
    """把一个 external Attempt（经 dispatch→package）投影为 BusinessAIExecutionView。"""
    # ExternalResult 无独立表，落 AIJob.result_json（经 package.input_json.job_id 关联）
    job: Optional[AIJob] = None
    result: dict = {}
    if package is not None:
        pkg_input = _load_json(package.input_json)
        job_id = pkg_input.get("job_id")
        if isinstance(job_id, int):
            job = (db.query(AIJob)
                   .filter(AIJob.id == job_id, AIJob.tenant_id == attempt.tenant_id)
                   .first())
            if job is not None:
                result = _load_json(job.result_json)

    decision = None
    review = None
    if job is not None:
        review = (db.query(ResultReview)
                  .filter(ResultReview.job_id == job.id, ResultReview.tenant_id == attempt.tenant_id)
                  .order_by(ResultReview.id.desc()).first())
        decision = review.decision if review else None

    ux = _map_external_status(attempt.status)
    if attempt.status == "SUBMITTED" and decision is None and result:
        ux = "WAITING_HUMAN"
    ux = _decision_overlay(ux, decision)

    return {
        "execution_id": f"external:{attempt.id}",
        "mode": "WORKBUDDY",
        "job_id": job.id if job else None,
        "task_type": (package.objective if package else None),
        "business_target": (package.agent if package else None),
        "status": attempt.status,            # 底层真实状态（保留）
        "ux_state": ux,
        "created_by": (dispatch.requested_by if dispatch else None),
        "created_at": attempt.created_at,
        "started_at": None,
        "completed_at": attempt.updated_at if attempt.status in ("SUBMITTED", "FAILED") else None,
        "has_result": bool(result),
        "result_ref": f"aijob:{job.id}" if (job is not None and result) else None,
        "review_status": decision,
        "simulation_status": None,
        "human_decision": decision,
        "error": attempt.failure,
        "attempt_lineage": {
            "dispatch_id": attempt.dispatch_id,
            "attempt_no": attempt.attempt_no,
            "executor": attempt.executor,
            "idempotency_key": attempt.idempotency_key,
        },
    }


# ----------------------------------------------------------------------
# 列表投影（tenant 隔离，跨租户默认拒绝）
# ----------------------------------------------------------------------

def list_executions(db: Session, tenant_id: int) -> list[dict]:
    """聚合某租户下所有 Business AI Execution（internal + external），统一投影。

    只读；按 created_at / id 排序。不修改任何底层状态。
    """
    views: list[dict] = []

    jobs = (db.query(AIJob)
            .filter(AIJob.tenant_id == tenant_id)
            .order_by(AIJob.id).all())
    for j in jobs:
        views.append(project_internal_job(db, j))

    attempts = (db.query(ExternalExecutionAttempt)
                .filter(ExternalExecutionAttempt.tenant_id == tenant_id)
                .order_by(ExternalExecutionAttempt.id).all())
    # 预取 dispatch / package 减少 N+1
    dispatch_ids = {a.dispatch_id for a in attempts}
    dispatches = {d.id: d for d in (db.query(ExternalDispatch)
                  .filter(ExternalDispatch.tenant_id == tenant_id,
                          ExternalDispatch.id.in_(dispatch_ids)).all())} if dispatch_ids else {}
    task_ids = {d.task_id for d in dispatches.values()}
    packages = {p.task_id: p for p in (db.query(AITaskPackage)
                .filter(AITaskPackage.tenant_id == tenant_id,
                        AITaskPackage.task_id.in_(task_ids)).all())} if task_ids else {}

    for a in attempts:
        d = dispatches.get(a.dispatch_id)
        pkg = packages.get(d.task_id) if d else None
        views.append(project_external_attempt(db, a, d, pkg))

    # 统一排序：created_at 字符串 + execution_id 稳定次序
    views.sort(key=lambda v: (v.get("created_at") or "", v["execution_id"]))
    return views


def get_execution(db: Session, tenant_id: int, execution_id: str) -> Optional[dict]:
    """按 execution_id（internal:<id> / external:<id>）取单条投影。找不到返回 None。"""
    if execution_id.startswith("internal:"):
        try:
            jid = int(execution_id.split(":", 1)[1])
        except ValueError:
            return None
        job = (db.query(AIJob)
               .filter(AIJob.id == jid, AIJob.tenant_id == tenant_id).first())
        return project_internal_job(db, job) if job else None
    if execution_id.startswith("external:"):
        try:
            aid = int(execution_id.split(":", 1)[1])
        except ValueError:
            return None
        attempt = (db.query(ExternalExecutionAttempt)
                   .filter(ExternalExecutionAttempt.id == aid,
                           ExternalExecutionAttempt.tenant_id == tenant_id).first())
        if not attempt:
            return None
        dispatch = (db.query(ExternalDispatch)
                    .filter(ExternalDispatch.id == attempt.dispatch_id,
                            ExternalDispatch.tenant_id == tenant_id).first())
        package = None
        if dispatch is not None:
            package = (db.query(AITaskPackage)
                       .filter(AITaskPackage.task_id == dispatch.task_id,
                               AITaskPackage.tenant_id == tenant_id).first())
        return project_external_attempt(db, attempt, dispatch, package)
    return None
