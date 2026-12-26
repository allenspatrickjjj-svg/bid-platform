"""TASK-012 — Workflow / AI Job Core 服务层（AIJob 生命周期）。

职责（docs/task-roadmap.md）：
- 统一的 AI Job：pending → running → completed | failed | cancelled | awaiting_review。
- Job 创建、状态流转（合法迁移校验）、失败/取消处理、结果暂存。
- tenant 归属 + 跨租户默认拒绝。

AI 输出安全：
- result_json 是 AI Recommendation，**不等于最终业务版本**；
  人工确认（Accept/Reject/Revise）在 TASK-024 External Result Pipeline 落地，
  本阶段仅暂存推荐结果。
- 不读写明文 secret；error_message 白名单化，不含敏感信息。

边界：本阶段只建 Job 核心，不实现具体业务工作流（TASK-013+ 业务域）。
"""
from __future__ import annotations

import datetime
import json
from typing import Optional

from sqlalchemy.orm import Session

from database import serialize
from models import AIJob
from tenant import get_tenant


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class JobError(Exception):
    """AI Job 基础错误。"""


class JobNotFoundError(JobError):
    """Job 不存在。"""


class JobInvalidTransitionError(JobError):
    """非法状态迁移。"""


class JobResultError(JobError):
    """Job 结果写入失败（非 completed/awaiting_review 状态）。"""


# ----------------------------------------------------------------------
# 状态机
# ----------------------------------------------------------------------

PENDING = "pending"
RUNNING = "running"
COMPLETED = "completed"
FAILED = "failed"
CANCELLED = "cancelled"
AWAITING_REVIEW = "awaiting_review"

ALL_STATUSES = {PENDING, RUNNING, COMPLETED, FAILED, CANCELLED, AWAITING_REVIEW}

# 合法状态迁移
TRANSITIONS = {
    PENDING: {RUNNING, CANCELLED, FAILED},
    RUNNING: {COMPLETED, FAILED, CANCELLED, AWAITING_REVIEW},
    COMPLETED: set(),           # 终态（后续人工流程 TASK-024）
    FAILED: set(),              # 终态
    CANCELLED: set(),           # 终态
    AWAITING_REVIEW: {COMPLETED, FAILED},   # 人工复核后可回到 completed/failed（TASK-024 扩展）
}


def validate_status(status: str) -> str:
    if status not in ALL_STATUSES:
        raise JobError(f"未知状态: {status}")
    return status


def is_terminal(status: str) -> bool:
    return status in {COMPLETED, FAILED, CANCELLED}


def assert_valid_transition(current: str, next_: str) -> None:
    """校验状态迁移合法性，非法则抛 JobInvalidTransitionError。"""
    if current not in ALL_STATUSES or next_ not in ALL_STATUSES:
        raise JobError(f"非法状态: {current}->{next_}")
    if next_ not in TRANSITIONS.get(current, set()):
        raise JobInvalidTransitionError(
            f"非法状态迁移: {current} -> {next_}")


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ----------------------------------------------------------------------
# Job CRUD 与生命周期
# ----------------------------------------------------------------------

def _pick(data: Optional[dict], key: str) -> Optional[int]:
    if not isinstance(data, dict):
        return None
    val = data.get(key)
    try:
        return int(val) if val not in (None, "") else None
    except (TypeError, ValueError):
        return None


def create_job(db: Session, tenant_id: int, job_type: str,
               capability: str = "",
               input_data: Optional[dict] = None,
               priority: int = 0,
               idempotency_key: Optional[str] = None,
               biz_project_id: Optional[int] = None,
               tender_id: Optional[int] = None,
               source: str = "",
               created_by: str = "") -> AIJob:
    """创建 Job（初始 pending）。"""
    job_type = (job_type or "").strip()
    if not job_type:
        raise JobError("job_type 不能为空")
    get_tenant(db, tenant_id)
    job = AIJob(
        tenant_id=tenant_id,
        job_type=job_type,
        capability=capability or "",
        status=PENDING,
        priority=priority,
        input_json=json.dumps(input_data, ensure_ascii=False) if input_data else "{}",
        idempotency_key=idempotency_key,
        # 归属：显式传入优先；否则仅从 input_data 里已存在的键取值（不推断）
        biz_project_id=biz_project_id if biz_project_id is not None else _pick(input_data, "project_id"),
        tender_id=tender_id if tender_id is not None else _pick(input_data, "tender_id"),
        source=source or None,
        created_by=created_by or None,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_job(db: Session, job_id: int) -> AIJob:
    job = db.query(AIJob).filter(AIJob.id == job_id).first()
    if not job:
        raise JobNotFoundError(f"Job 不存在: {job_id}")
    return job


def list_jobs(db: Session, tenant_id: int,
              status: Optional[str] = None,
              job_type: Optional[str] = None,
              project_id: Optional[int] = None,
              limit: Optional[int] = None,
              offset: int = 0) -> list[AIJob]:
    """列出某租户下的 Job（隔离）。"""
    q = db.query(AIJob).filter(AIJob.tenant_id == tenant_id)
    if status:
        validate_status(status)
        q = q.filter(AIJob.status == status)
    if job_type:
        q = q.filter(AIJob.job_type == job_type)
    if project_id is not None:
        # 服务端项目过滤：只返回显式归属该 canonical 项目的任务
        q = q.filter(AIJob.biz_project_id == project_id)
    # REPAIR-31：分页（默认仍全量，保持旧调用兼容；上限 200）
    q = q.order_by(AIJob.id)
    if offset:
        q = q.offset(max(0, offset))
    if limit is not None:
        q = q.limit(max(1, min(int(limit), 200)))
    return q.all()


# ----------------------------------------------------------------------
# 状态流转
# ----------------------------------------------------------------------

def transition_job(db: Session, job_id: int, next_status: str,
                   *, error_message: str = "", commit: bool = True) -> AIJob:
    """将 Job 流转到 next_status（校验合法迁移）。"""
    job = get_job(db, job_id)
    validate_status(next_status)
    assert_valid_transition(job.status, next_status)

    now = _now()
    if job.status == PENDING and next_status == RUNNING:
        job.started_at = now
    if next_status in (COMPLETED, FAILED, CANCELLED, AWAITING_REVIEW):
        job.finished_at = now
    if next_status == FAILED:
        # 白名单化：错误信息不含敏感内容（只保留前 200 个可打印字符）
        job.error_message = "".join(ch for ch in (error_message or "") if ch.isprintable())[:200]

    job.status = next_status
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(job)
    return job


# ----------------------------------------------------------------------
# 结果暂存（AI Recommendation，非最终版本）
# ----------------------------------------------------------------------

def set_job_result(db: Session, job_id: int, result: dict, *, commit: bool = True) -> AIJob:
    """暂存 AI 结果（仅限 completed / awaiting_review 状态）。

    【AI 输出安全】result 是 AI Recommendation，须经人工确认（TASK-024）
    后才能成为最终业务版本。
    """
    job = get_job(db, job_id)
    if job.status not in (COMPLETED, AWAITING_REVIEW):
        raise JobResultError(
            f"只能在 completed / awaiting_review 状态写入结果，当前: {job.status}")
    # 【V1.0-05 修复】外部 AI（如 WorkBuddy）经 MCP 传入的 result 可能含
    # 非 ASCII / surrogate 字符，ensure_ascii=False 在写库时对 surrogate 报
    # "surrogates not allowed"。统一 ensure_ascii=True：非 ASCII 全部转义为
    # \uXXXX 存储（语义不变，json.loads 读取时天然还原），绝不触发编码错误。
    try:
        job.result_json = json.dumps(result, ensure_ascii=True)
        if commit:
            db.commit()
        else:
            db.flush()
    except Exception:
        db.rollback()  # flush 失败后回滚会话，避免脏事务连锁（可安全重试）
        raise
    db.refresh(job)
    return job


def get_job_result(db: Session, job_id: int) -> Optional[dict]:
    """读取 Job 的 AI 结果（Recommendation）。无结果返回 None。"""
    job = get_job(db, job_id)
    if not job.result_json:
        return None
    try:
        return json.loads(job.result_json)
    except Exception:
        return None


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _job_dict(job: AIJob) -> dict:
    d = serialize(job)
    return d
