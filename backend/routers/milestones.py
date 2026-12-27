"""Phase 38 — 项目时间控制（里程碑 + 倒排计划）HTTP 面。

安全约束（与 commercial.py / selection.py 守卫范式一致）：
- 操作者身份取自服务端会话 ``require_password_current``；``created_by`` 由
  ``_operator`` 派生，**绝不取请求体**；
- 身份解析链：authenticated User → Identity Bridge → TenantUser → RBAC → 事务；
- 跨租户 ID 一律 404（不泄露存在性）；权限不足 403；生命周期冲突 409；参数非法 400；
- ``actual_at`` 只经 ``POST /{id}/complete`` 由服务端写入，请求体不能直接置状态。

端点（Phase 38.3）：
  POST   /api/milestones                  新建里程碑            milestone.write
  GET    /api/milestones                  按招标/项目列举        milestone.read
  PATCH  /api/milestones/{id}             编辑计划与随行信息     milestone.write
  POST   /api/milestones/{id}/complete    回填实际完成时间       milestone.write
  POST   /api/milestones/{id}/cancel      取消节点              milestone.write
  POST   /api/milestones/backplan         由 bid_deadline 倒排   milestone.write
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import milestone_service as svc
import rbac as rbac_service
import reminder_service as rsvc
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from models import User

router = APIRouter(tags=["milestones"])


def _body(payload: Any) -> dict:
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return payload


def _operator(db: Session, user) -> str:
    """服务端身份标签（外侧身份），不取请求体中的任何姓名字段。"""
    row = db.query(User).filter(User.id == user.id).first()
    if row is not None and row.username:
        return row.username
    return f"user:{user.id}"


def _actor(db: Session, user, requested, permission: str):
    """解析「会话租户 + 服务端身份主体 + 权限」三元组（fail closed）。"""
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    principal = resolve_principal(db, user.id, tenant_id)
    allowed = bool(principal is not None
                   and rbac_service.has_permission(
                       db, tenant_id, principal.id, permission))
    return tenant_id, principal, allowed


def _require(tenant_id, principal, allowed, permission: str):
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"缺少 {permission} 权限或未绑定身份主体")
    return tenant_id, principal


def _int(value, field: str) -> int:
    """必填整数字段（非法 → 400，而不是 500）。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"{field} 必须为整数") from None


def _int_opt(value, field: str):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _int(value, field)


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.MilestoneTenancyError):
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, svc.MilestoneNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, svc.MilestoneLifecycleError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, svc.MilestoneValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="里程碑请求未通过服务端校验")


def _audit(db: Session, tenant_id: int, *, action: str, principal,
           entity_id: int | None = None, entity_type: str = "milestone",
           detail: str = ""):
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type=entity_type, entity_id=entity_id,
        action=action, detail=detail)


# ----------------------------------------------------------------------
# 里程碑 CRUD
# ----------------------------------------------------------------------

@router.post("/api/milestones")
def create_milestone(payload: Any = Body(default=None),
                     session_tenant: int = Depends(require_legacy_tenant),
                     user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    """新建里程碑（planned_at 可空，供后续倒排或人工补齐）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id") or session_tenant, "milestone.write")
    _require(tenant_id, principal, allowed, "milestone.write")

    milestone_type = body.get("milestone_type")
    if not isinstance(milestone_type, str):
        raise HTTPException(status_code=400, detail="milestone_type 必须为字符串")
    try:
        row = svc.create_milestone(
            db, tenant_id, actor=_operator(db, user),
            milestone_type=milestone_type,
            title=body.get("title"),
            planned_at=body.get("planned_at"),
            buffer_minutes=body.get("buffer_minutes"),
            biz_project_id=_int_opt(body.get("biz_project_id"), "biz_project_id"),
            tender_id=_int_opt(body.get("tender_id"), "tender_id"),
            location=body.get("location"), transport=body.get("transport"),
            lodging=body.get("lodging"), ca_ukey=body.get("ca_ukey"))
        # REPAIR-47A-23：审计与业务必须在**同一次提交**里。
        # 原顺序是 `db.commit()` 之后才 `_audit(...)`：业务已落库，审计再单独
        # 提交；审计失败时业务已持久化，端点却抛出 500（假失败），调用方重试
        # 就会重复创建。服务层只 `flush`（`db.add + db.flush`），因此把审计
        # 提前到提交之前即可让「业务 + 审计」一次提交、一起成功或一起回滚。
        # `_audit` 内部走的 `record_audit(commit=True)` 就是这次提交；
        # 紧随其后的 `db.commit()` 在该事务已提交后为空操作，保留仅为显式收尾。
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=row.id,
               detail=f"{row.milestone_type} tender={row.tender_id}")
        db.commit()
    except svc.MilestoneError as exc:
        raise _map_error(exc) from exc
    return svc.milestone_dict(row)


@router.get("/api/milestones")
def list_milestones(tender_id: int = Query(default=None),
                    biz_project_id: int = Query(default=None),
                    tenant_id: int = Query(default=None),
                    session_tenant: int = Depends(require_legacy_tenant),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """按招标/项目列举里程碑（按计划时间升序）。"""
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    # 路由级 require_legacy_tenant 已按 X-Tenant-ID 完成成员校验并绑定租户，直接采用。
    tenant_id = session_tenant
    tid, principal, allowed = _actor(db, user, tenant_id or session_tenant, "milestone.read")
    _require(tid, principal, allowed, "milestone.read")
    rows = svc.list_milestones(db, tid, tender_id=tender_id,
                               biz_project_id=biz_project_id)
    return {"items": [svc.milestone_dict(m) for m in rows], "total": len(rows)}


@router.patch("/api/milestones/{milestone_id}")
def update_milestone(milestone_id: int,
                     payload: Any = Body(default=None),
                     tenant_id: int = Query(default=None),
                     session_tenant: int = Depends(require_legacy_tenant),
                     user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    """编辑计划时间/余量/随行信息（done/cancelled 属历史证据，不可改）。"""
    tid, principal, allowed = _actor(db, user, tenant_id or session_tenant, "milestone.write")
    _require(tid, principal, allowed, "milestone.write")
    body = _body(payload)

    allowed_fields = ("title", "planned_at", "buffer_minutes",
                      "location", "transport", "lodging", "ca_ukey")
    if not any(k in body for k in allowed_fields):
        raise HTTPException(status_code=400, detail="未提供任何可编辑字段")
    # 显式拒绝状态机绕过：完成/取消必须走专用端点。
    for forbidden in ("actual_at", "status"):
        if forbidden in body:
            raise HTTPException(
                status_code=400,
                detail=f"{forbidden} 不可直接写入，请使用 complete/cancel 端点")

    try:
        row = svc.update_milestone(
            db, tid, milestone_id, actor=_operator(db, user),
            **{k: body[k] for k in allowed_fields if k in body})
        # REPAIR-47A-23：审计与业务同一次提交（理由见 create_milestone）。
        _audit(db, tid, action="update", principal=principal,
               entity_id=row.id,
               detail=",".join(k for k in allowed_fields if k in body))
        db.commit()
    except svc.MilestoneError as exc:
        raise _map_error(exc) from exc
    return svc.milestone_dict(row)


@router.post("/api/milestones/{milestone_id}/complete")
def complete_milestone(milestone_id: int,
                       payload: Any = Body(default=None),
                       tenant_id: int = Query(default=None),
                       session_tenant: int = Depends(require_legacy_tenant),
                       user=Depends(require_password_current),
                       db: Session = Depends(get_db)):
    """回填实际完成时间（actual_at 由服务端时间写入；不接受状态直写）。"""
    tid, principal, allowed = _actor(db, user, tenant_id or session_tenant, "milestone.write")
    _require(tid, principal, allowed, "milestone.write")
    body = _body(payload)
    try:
        row = svc.complete_milestone(
            db, tid, milestone_id, actor=_operator(db, user),
            actual_at=body.get("actual_at"))
        # REPAIR-47A-23：审计与业务同一次提交（理由见 create_milestone）。
        _audit(db, tid, action="complete", principal=principal,
               entity_id=row.id, detail=f"actual_at={row.actual_at}")
        db.commit()
    except svc.MilestoneError as exc:
        raise _map_error(exc) from exc
    return svc.milestone_dict(row)


@router.post("/api/milestones/{milestone_id}/cancel")
def cancel_milestone(milestone_id: int,
                     payload: Any = Body(default=None),
                     tenant_id: int = Query(default=None),
                     session_tenant: int = Depends(require_legacy_tenant),
                     user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    """取消里程碑（pending/missed → cancelled；done 不可取消）。"""
    tid, principal, allowed = _actor(db, user, tenant_id or session_tenant, "milestone.write")
    _require(tid, principal, allowed, "milestone.write")
    _body(payload)  # 仅校验 JSON 形状；取消不需要额外字段
    try:
        row = svc.cancel_milestone(db, tid, milestone_id,
                                  actor=_operator(db, user))
        # REPAIR-47A-23：审计与业务同一次提交（理由见 create_milestone）。
        _audit(db, tid, action="cancel", principal=principal,
               entity_id=row.id, detail="cancelled")
        db.commit()
    except svc.MilestoneError as exc:
        raise _map_error(exc) from exc
    return svc.milestone_dict(row)


# ----------------------------------------------------------------------
# 倒排计划
# ----------------------------------------------------------------------

@router.post("/api/milestones/backplan")
def backplan(payload: Any = Body(default=None),
             session_tenant: int = Depends(require_legacy_tenant),
             user=Depends(require_password_current),
             db: Session = Depends(get_db)):
    """由招标截止时间倒排七类节点（默认不覆盖已存在计划；replan 显式重排）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id") or session_tenant, "milestone.write")
    _require(tenant_id, principal, allowed, "milestone.write")

    tender_id = _int(body.get("tender_id"), "tender_id")
    overrides = body.get("buffer_overrides")
    if overrides is not None and not isinstance(overrides, dict):
        raise HTTPException(status_code=400, detail="buffer_overrides 必须是对象")
    try:
        out = svc.backplan(
            db, tenant_id, tender_id, actor=_operator(db, user),
            replan=bool(body.get("replan", False)),
            anchor=body.get("anchor"), buffer_overrides=overrides)
        # REPAIR-47A-23：审计与业务同一次提交（理由见 create_milestone）。
        # 倒排会批量创建/更新多条里程碑，此前先 commit 再审计 —— 审计失败时
        # 整批已落库却回 500，重试会再跑一次 backplan。
        _audit(db, tenant_id, action="backplan", principal=principal,
               entity_id=tender_id, entity_type="tender",
               detail=f"created={out['created']} updated={out['updated']} "
                      f"skipped={out['skipped']} anchor={out['anchor']}")
        db.commit()
    except svc.MilestoneError as exc:
        raise _map_error(exc) from exc
    return out


# ----------------------------------------------------------------------
# 提醒（Phase 38.4）：站内通知面板数据源 + 到期扫描触发
# ----------------------------------------------------------------------

def _map_reminder_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (rsvc.ReminderTenancyError, svc.MilestoneTenancyError)):
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, rsvc.ReminderNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, rsvc.ReminderLifecycleError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, (rsvc.ReminderValidationError, svc.MilestoneValidationError)):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="提醒请求未通过服务端校验")


@router.post("/api/reminders")
def create_reminder(payload: Any = Body(default=None),
                    session_tenant: int = Depends(require_legacy_tenant),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """为里程碑建站内提醒（remind_at 或 planned_at − lead_minutes）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id") or session_tenant, "reminder.write")
    _require(tenant_id, principal, allowed, "reminder.write")

    milestone_id = _int(body.get("milestone_id"), "milestone_id")
    try:
        row = rsvc.create_reminder(
            db, tenant_id, actor=_operator(db, user),
            milestone_id=milestone_id,
            remind_at=body.get("remind_at"),
            lead_minutes=body.get("lead_minutes"),
            message=body.get("message"))
        # REPAIR-47A-23：审计与业务同一次提交（理由见 create_milestone）。
        _audit(db, tenant_id, action="create", principal=principal,
               entity_id=row.id, entity_type="reminder",
               detail=f"milestone={milestone_id} remind_at={row.remind_at}")
        db.commit()
    except (rsvc.ReminderError, svc.MilestoneError) as exc:
        raise _map_reminder_error(exc) from exc
    return rsvc.reminder_dicts(db, tenant_id, [row])[0]


@router.get("/api/reminders")
def list_reminders(status: str = Query(default=None),
                   milestone_id: int = Query(default=None),
                   tenant_id: int = Query(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """站内通知面板数据源（按提醒时间升序）。"""
    # BP-SEC-POLICY-12：客户端 tenant_id 仅作租户选择，必须经会话成员校验。
    # 路由级 require_legacy_tenant 已按 X-Tenant-ID 完成成员校验并绑定租户，直接采用。
    tenant_id = session_tenant
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "reminder.read")
    _require(tid, principal, allowed, "reminder.read")
    rows = rsvc.list_reminders(db, tid, status=status, milestone_id=milestone_id)
    return {"items": rsvc.reminder_dicts(db, tid, rows), "total": len(rows)}


@router.post("/api/reminders/scan")
def scan_reminders(payload: Any = Body(default=None),
                   tenant_id: int = Query(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """手动触发本租户扫描（幂等：仅推进到期 pending → sent）。"""
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "reminder.write")
    _require(tid, principal, allowed, "reminder.write")
    body = _body(payload)
    now = body.get("now")
    try:
        fired = rsvc.scan_due_reminders(db, tid, now=now)
        missed = rsvc.mark_overdue_milestones(db, tid, now=now)
        # REPAIR-47A-23：审计与业务同一次提交（理由见 create_milestone）。
        _audit(db, tid, action="scan", principal=principal, entity_type="reminder",
               detail=f"sent={len(fired)} missed={missed}")
        db.commit()
    except (rsvc.ReminderError, svc.MilestoneError) as exc:
        raise _map_reminder_error(exc) from exc
    return {"sent": len(fired), "missed": missed,
            "items": fired}


@router.post("/api/reminders/{reminder_id}/cancel")
def cancel_reminder(reminder_id: int,
                    payload: Any = Body(default=None),
                    tenant_id: int = Query(default=None),
                    session_tenant: int = Depends(require_legacy_tenant),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """取消提醒（pending → cancelled）。"""
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "reminder.write")
    _require(tid, principal, allowed, "reminder.write")
    _body(payload)
    try:
        row = rsvc.cancel_reminder(db, tid, reminder_id,
                                   actor=_operator(db, user))
        # REPAIR-47A-23：审计与业务同一次提交（理由见 create_milestone）。
        _audit(db, tid, action="cancel", principal=principal,
               entity_id=row.id, entity_type="reminder", detail="cancelled")
        db.commit()
    except rsvc.ReminderError as exc:
        raise _map_reminder_error(exc) from exc
    return rsvc.reminder_dicts(db, tid, [row])[0]


@router.post("/api/reminders/{reminder_id}/dismiss")
def dismiss_reminder(reminder_id: int,
                     payload: Any = Body(default=None),
                     tenant_id: int = Query(default=None),
                     session_tenant: int = Depends(require_legacy_tenant),
                     user=Depends(require_password_current),
                     db: Session = Depends(get_db)):
    """忽略/已读提醒（pending/sent → dismissed）。"""
    tid, principal, allowed = _actor(
        db, user, tenant_id or session_tenant, "reminder.write")
    _require(tid, principal, allowed, "reminder.write")
    _body(payload)
    try:
        row = rsvc.dismiss_reminder(db, tid, reminder_id,
                                    actor=_operator(db, user))
        # REPAIR-47A-23：审计与业务同一次提交（理由见 create_milestone）。
        _audit(db, tid, action="dismiss", principal=principal,
               entity_id=row.id, entity_type="reminder", detail="dismissed")
        db.commit()
    except rsvc.ReminderError as exc:
        raise _map_reminder_error(exc) from exc
    return rsvc.reminder_dicts(db, tid, [row])[0]
