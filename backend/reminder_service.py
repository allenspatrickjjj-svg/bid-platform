"""Phase 38 — 主动提醒（Reminder）服务层 + 到期扫描。

支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 38
  "Reminder 表 + 定时扫描 job + 站内通知面板"；Non-goals：不接外部邮件/短信。

设计要点：
- **口径单一**：``remind_at`` 是绝对触发时间（落库时由 ``planned_at - lead_minutes``
  折算），扫描只做字符串/时间比较，不在每次扫描时重复换算。
- **幂等只发一次**：扫描只推进 ``pending → sent`` 并回填 ``sent_at``；重复扫描
  不会重复通知（第二次查到 0 条）。``cancelled`` / ``dismissed`` 不参与扫描。
- **租户隔离**：所有查询按 ``tenant_id`` 过滤；跨租户 ID → ``ReminderTenancyError``
  → 路由层 404（不泄露存在性）。
- **身份在路由层**：``created_by`` 由服务端会话派生，绝不取请求体。
- **逾期标记**：``mark_overdue_milestones`` 把「计划时间已过且无实际时间」的
  pending 节点标记为 missed（仍可事后 complete，保留迟到事实）。
"""
from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy.orm import Session

from milestone_service import format_dt, get_milestone, parse_dt
from models import ProjectMilestone, Reminder

CHANNEL_IN_APP = "in_app"


# ----------------------------------------------------------------------
# 异常
# ----------------------------------------------------------------------

class ReminderError(Exception):
    """提醒域基础错误。"""


class ReminderValidationError(ReminderError):
    """输入校验失败（→ 400）。"""


class ReminderNotFoundError(ReminderError):
    """资源不存在（→ 404）。"""


class ReminderTenancyError(ReminderError):
    """跨租户访问（→ 404，不泄露存在性）。"""


class ReminderLifecycleError(ReminderError):
    """状态冲突（→ 409）。"""


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ----------------------------------------------------------------------
# 读
# ----------------------------------------------------------------------

def get_reminder(db: Session, tenant_id: int, reminder_id: int) -> Reminder:
    r = (db.query(Reminder)
         .filter(Reminder.id == reminder_id, Reminder.tenant_id == tenant_id)
         .first())
    if r is None:
        raise ReminderTenancyError("提醒不存在或不属于当前租户")
    return r


def list_reminders(db: Session, tenant_id: int, *,
                   status: Optional[str] = None,
                   milestone_id: Optional[int] = None) -> list[Reminder]:
    """按租户列举提醒（站内通知面板数据源），按触发时间升序。"""
    q = db.query(Reminder).filter(Reminder.tenant_id == tenant_id)
    if status is not None:
        q = q.filter(Reminder.status == status)
    if milestone_id is not None:
        q = q.filter(Reminder.milestone_id == milestone_id)
    return sorted(q.all(), key=lambda r: (r.remind_at or "", r.id))


def reminder_dict(r: Reminder, milestone: Optional[ProjectMilestone] = None) -> dict:
    return {
        "id": r.id,
        "tenant_id": r.tenant_id,
        "milestone_id": r.milestone_id,
        "remind_at": r.remind_at,
        "lead_minutes": r.lead_minutes,
        "channel": r.channel,
        "status": r.status,
        "message": r.message,
        "sent_at": r.sent_at,
        "created_by": r.created_by,
        "created_at": r.created_at,
        "milestone_type": getattr(milestone, "milestone_type", None),
        "milestone_title": getattr(milestone, "title", None),
        "milestone_planned_at": getattr(milestone, "planned_at", None),
    }


def reminder_dicts(db: Session, tenant_id: int,
                   rows: list[Reminder]) -> list[dict]:
    """批量补里程碑上下文（站内面板需要标题/计划时间，避免 N+1）。"""
    ids = {r.milestone_id for r in rows}
    by_id: dict[int, ProjectMilestone] = {}
    if ids:
        by_id = {
            m.id: m for m in
            db.query(ProjectMilestone)
            .filter(ProjectMilestone.tenant_id == tenant_id,
                    ProjectMilestone.id.in_(ids))
            .all()
        }
    return [reminder_dict(r, by_id.get(r.milestone_id)) for r in rows]


# ----------------------------------------------------------------------
# 写
# ----------------------------------------------------------------------

def create_reminder(db: Session, tenant_id: int, *, actor: str,
                    milestone_id: int,
                    remind_at: Optional[str] = None,
                    lead_minutes: Optional[int] = None,
                    message: Optional[str] = None) -> Reminder:
    """为里程碑建提醒：``remind_at`` 显式给定，或由 ``planned_at - lead_minutes`` 折算。"""
    m = get_milestone(db, tenant_id, milestone_id)   # tenant 守卫（跨租户 → 404）

    lead = 0
    if lead_minutes is not None:
        try:
            lead = int(lead_minutes)
        except (TypeError, ValueError):
            raise ReminderValidationError("lead_minutes 必须为整数") from None
        if lead < 0:
            raise ReminderValidationError("lead_minutes 不能为负")

    if remind_at is not None and str(remind_at).strip():
        remind_dt = parse_dt(remind_at, "提醒时间")
    else:
        if not m.planned_at:
            raise ReminderValidationError(
                "里程碑缺少计划时间（planned_at），无法推算提醒时间；请显式传入 remind_at")
        remind_dt = parse_dt(m.planned_at, "里程碑计划时间") - \
            datetime.timedelta(minutes=lead)

    text = (message or "").strip() or (
        f"{m.title}｜计划 {m.planned_at or '未定'}｜提前 {lead} 分钟")
    row = Reminder(
        tenant_id=tenant_id,
        milestone_id=m.id,
        remind_at=format_dt(remind_dt),
        lead_minutes=lead,
        channel=CHANNEL_IN_APP,
        status="pending",
        message=text,
        sent_at=None,
        created_by=actor,
        created_at=_now(),
    )
    db.add(row)
    db.flush()
    return row


def cancel_reminder(db: Session, tenant_id: int, reminder_id: int, *,
                    actor: str) -> Reminder:
    """取消提醒（pending → cancelled）；已发送/已忽略不可取消（历史已发生）。"""
    r = get_reminder(db, tenant_id, reminder_id)
    if r.status != "pending":
        raise ReminderLifecycleError(
            f"提醒当前状态 {r.status} 不可取消（仅 pending 可取消）")
    r.status = "cancelled"
    db.flush()
    return r


def dismiss_reminder(db: Session, tenant_id: int, reminder_id: int, *,
                     actor: str) -> Reminder:
    """忽略提醒（pending/sent → dismissed，站内面板"已读/忽略"）。"""
    r = get_reminder(db, tenant_id, reminder_id)
    if r.status not in ("pending", "sent"):
        raise ReminderLifecycleError(
            f"提醒当前状态 {r.status} 不可忽略（仅 pending/sent 可忽略）")
    r.status = "dismissed"
    db.flush()
    return r


# ----------------------------------------------------------------------
# 扫描（定时 job 的核心；与 HTTP 面解耦，便于单测与外部调度复用）
# ----------------------------------------------------------------------

def scan_due_reminders(db: Session, tenant_id: int, *,
                       now: Optional[str] = None,
                       limit: int = 200) -> list[dict]:
    """把到期未发的 pending 提醒推进为 sent（幂等：重复扫描不重复发送）。

    时间列统一 "%Y-%m-%d %H:%M"，按字符串比较即等价于时间先后（同格式定长）。
    """
    now_str = format_dt(parse_dt(now, "扫描时间")) if now else _now()
    rows = (db.query(Reminder)
            .filter(Reminder.tenant_id == tenant_id,
                    Reminder.status == "pending",
                    Reminder.channel == CHANNEL_IN_APP,
                    Reminder.remind_at <= now_str)
            .order_by(Reminder.remind_at, Reminder.id)
            .limit(limit)
            .all())
    fired: list[dict] = []
    for r in rows:
        r.status = "sent"
        r.sent_at = now_str
        fired.append(reminder_dict(r))
    db.flush()
    return fired


def mark_overdue_milestones(db: Session, tenant_id: int, *,
                            now: Optional[str] = None) -> int:
    """把「计划时间已过且未完成」的 pending 节点标记为 missed，返回条数。

    仅 pending → missed；done / cancelled 不参与。missed 仍可事后 complete
    （保留迟到事实，而不是抹掉节点）。
    """
    now_str = format_dt(parse_dt(now, "扫描时间")) if now else _now()
    rows = (db.query(ProjectMilestone)
            .filter(ProjectMilestone.tenant_id == tenant_id,
                    ProjectMilestone.status == "pending",
                    ProjectMilestone.planned_at.isnot(None),
                    ProjectMilestone.planned_at <= now_str,
                    ProjectMilestone.actual_at.is_(None))
            .all())
    for m in rows:
        m.status = "missed"
        m.updated_at = now_str
    db.flush()
    return len(rows)


def scan_all_tenants(db: Session, *, now: Optional[str] = None) -> dict:
    """全租户扫描（后台循环入口）：逐租户发送到期提醒并标记逾期节点。

    租户集合来自「有待发提醒」或「有待办里程碑」，不会扫无关租户。
    """
    now_str = format_dt(parse_dt(now, "扫描时间")) if now else _now()
    tenant_ids = {row[0] for row in
                  db.query(Reminder.tenant_id)
                  .filter(Reminder.status == "pending").distinct().all()}
    tenant_ids |= {row[0] for row in
                   db.query(ProjectMilestone.tenant_id)
                   .filter(ProjectMilestone.status == "pending").distinct().all()}

    sent = missed = 0
    for tenant_id in sorted(tenant_ids):
        sent += len(scan_due_reminders(db, tenant_id, now=now_str))
        missed += mark_overdue_milestones(db, tenant_id, now=now_str)
    if sent or missed:
        db.commit()
    return {"tenants": len(tenant_ids), "sent": sent, "missed": missed,
            "scanned_at": now_str}
