"""D-01（Phase 52）— 平台兜底**候选扫描**（标记，不执行）。

用户裁定（2026-10-26，见 `docs/authorization-decisions-v1.2.md` D-01 补充条款）：

1. **超时阈值 = 10 分钟**，与既有 `LEASE_TTL_MINUTES` 完全一致（不引入第二套超时）；
2. **仅标记 + 人工触发**：扫描只产出「可接手候选清单」，**绝不自动执行**；
   真正执行仍须人工调用 `POST /api/external-dispatch/{id}/execute-platform`；
3. **lease 未过期不可接手**：只要外部 `lease_expires_at` 仍在未来，
   即使状态看起来像卡住，也**不**列进候选（宁可慢，不可双执行）。

两种候选成因（互斥）：
- ``unclaimed_timeout``：attempt 处于 READY/DISPATCHED，创建超过阈值 → 一直没人领；
- ``lease_expired``：attempt 处于 CLAIMED/RUNNING，lease 已过期 → 领取者失联。
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from models import ExternalDispatch, ExternalExecutionAttempt

#: 与 external_dispatch / platform_executor 一致的 lease 语义
FALLBACK_TIMEOUT_MINUTES = 10

REASON_UNCLAIMED = "unclaimed_timeout"
REASON_LEASE_EXPIRED = "lease_expired"


def _parse(value):
    """解析 ISO 字符串时间；解析不了返回 None（视为无 lease）。"""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except Exception:
        return None


def lease_active(attempt, now: datetime | None = None) -> bool:
    """外部执行器是否仍持有有效 lease（**未过期即视为持有**）。"""
    now = now or datetime.now()
    expiry = _parse(getattr(attempt, "lease_expires_at", None))
    return expiry is not None and expiry > now


def classify(attempt, now: datetime | None = None) -> dict | None:
    """判定单个 attempt 是否属于兜底候选；不属于返回 None。"""
    now = now or datetime.now()
    kind = getattr(attempt, "executor_kind", "external") or "external"
    status = (getattr(attempt, "status", "") or "").upper()

    # 平台自己执行过的、已提交/失败的，都不再是候选
    if kind == "platform":
        return None
    if status in ("SUBMITTED", "FAILED", "CANCELLED"):
        return None

    # 规则 3：lease 未过期 → 一律不接手（无论看起来多像卡住）
    if lease_active(attempt, now):
        return None

    if status in ("CLAIMED", "RUNNING"):
        expiry = _parse(getattr(attempt, "lease_expires_at", None))
        return {
            "reason": REASON_LEASE_EXPIRED,
            "detail": ("外部执行器 lease 已过期（领取后失联）"
                       if expiry else "外部执行器无 lease 记录（视同失联）"),
        }

    if status in ("READY", "DISPATCHED"):
        created = _parse(getattr(attempt, "created_at", None))
        if created is None:
            return None
        if now - created < timedelta(minutes=FALLBACK_TIMEOUT_MINUTES):
            return None
        return {
            "reason": REASON_UNCLAIMED,
            "detail": f"超过 {FALLBACK_TIMEOUT_MINUTES} 分钟无人领取",
        }

    return None


def evaluate_candidates(db: Session, tenant_id: int, now: datetime | None = None,
                        limit: int = 200) -> list[dict]:
    """扫描本租户的兜底候选（只读，不改任何状态）。"""
    now = now or datetime.now()
    rows = (db.query(ExternalExecutionAttempt, ExternalDispatch)
            .join(ExternalDispatch,
                  ExternalExecutionAttempt.dispatch_id == ExternalDispatch.id)
            .filter(ExternalExecutionAttempt.tenant_id == tenant_id)
            .order_by(ExternalExecutionAttempt.id)
            .limit(limit)
            .all())

    out = []
    for attempt, dispatch in rows:
        verdict = classify(attempt, now)
        if verdict is None:
            continue
        out.append({
            "dispatch_id": dispatch.id,
            "attempt_id": attempt.id,
            "attempt_no": attempt.attempt_no,
            "task_id": dispatch.task_id,
            "status": attempt.status,
            "executor": attempt.executor,
            "executor_kind": getattr(attempt, "executor_kind", "external"),
            "lease_expires_at": attempt.lease_expires_at,
            "created_at": attempt.created_at,
            "reason": verdict["reason"],
            "detail": verdict["detail"],
            # 标记 ≠ 执行：仍需人工调用 execute-platform
            "can_execute": True,
            "requires_human_trigger": True,
        })
    return out
