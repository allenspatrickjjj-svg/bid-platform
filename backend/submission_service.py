"""Phase 39.1 — 递交/封装/开标物流留痕服务层。

支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 39
  "递交/封装/开标物流记录（复用里程碑域）；电子投标上传回执/最终递交确认"
  Acceptance："递交全过程留痕"。

安全与语义约束：
- **tenant 守卫**：所有读/写按 ``tenant_id`` 过滤；跨租户 ID → ``LogisticsTenancyError``
  → 路由层 404（不泄露存在性）。
- **身份服务端派生**：``confirmed_by`` / ``confirmed_at`` 由本层写入
  （``actor`` 来自路由层会话），绝不取请求体；``handler`` 是"现场经办人"这一
  业务事实，允许人工填写，与身份字段区分。
- **留痕不可回退**：``planned → done`` 后不可再改不可取消；``planned → cancelled``。
  重复确认 → ``LogisticsLifecycleError``（409），避免覆盖真实发生时间。
- **序列校验**（让"全过程留痕"有齿）：最终递交需先有封装或上传回执（done）；
  开标需先有最终递交（done）。缺失 → 409 并指出缺哪一步。
"""
from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy.orm import Session

from models import (
    LOGISTICS_CHANNELS,
    LOGISTICS_RECORD_TYPES,
    ProjectMilestone,
    SubmissionLogistics,
    Tender,
)

TYPE_LABELS = {
    "package": "封装",
    "upload_receipt": "电子上传回执",
    "final_submit": "最终递交",
    "opening": "开标",
}

STATUS_LABELS = {"planned": "待确认", "done": "已留痕", "cancelled": "已取消"}

# 序列前置：某类型确认前必须已有一类 done 记录（同租户同招标）。
_SEQUENCE_REQUIRES = {
    "final_submit": ("package", "upload_receipt"),
    "opening": ("final_submit",),
}

_DT_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S",
               "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d")


class LogisticsError(Exception):
    """物流域基础错误。"""


class LogisticsValidationError(LogisticsError):
    """输入校验失败（→ 400）。"""


class LogisticsNotFoundError(LogisticsError):
    """资源不存在（→ 404）。"""


class LogisticsTenancyError(LogisticsError):
    """跨租户访问（→ 404，不泄露存在性）。"""


class LogisticsLifecycleError(LogisticsError):
    """状态/序列冲突（→ 409）。"""


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _parse_dt(value: str, field: str) -> str:
    if value is None or not str(value).strip():
        raise LogisticsValidationError(f"{field}不能为空")
    raw = str(value).strip()
    for fmt in _DT_FORMATS:
        try:
            return datetime.datetime.strptime(raw, fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    raise LogisticsValidationError(
        f"{field}格式非法：{raw!r}（支持 YYYY-MM-DD、YYYY-MM-DD HH:MM[:SS]）")


def _opt_dt(value: Optional[str], field: str) -> Optional[str]:
    if value is None or not str(value).strip():
        return None
    return _parse_dt(value, field)


# ----------------------------------------------------------------------
# tenant 守卫
# ----------------------------------------------------------------------

def get_tender(db: Session, tenant_id: int, tender_id: int) -> Tender:
    t = (db.query(Tender)
         .filter(Tender.id == tender_id, Tender.tenant_id == tenant_id)
         .first())
    if t is None:
        raise LogisticsTenancyError("招标不存在或不属于当前租户")
    return t


def get_milestone(db: Session, tenant_id: int,
                  milestone_id: int) -> ProjectMilestone:
    m = (db.query(ProjectMilestone)
         .filter(ProjectMilestone.id == milestone_id,
                 ProjectMilestone.tenant_id == tenant_id)
         .first())
    if m is None:
        raise LogisticsTenancyError("里程碑不存在或不属于当前租户")
    return m


def get_record(db: Session, tenant_id: int, record_id: int) -> SubmissionLogistics:
    r = (db.query(SubmissionLogistics)
         .filter(SubmissionLogistics.id == record_id,
                 SubmissionLogistics.tenant_id == tenant_id)
         .first())
    if r is None:
        raise LogisticsTenancyError("物流记录不存在或不属于当前租户")
    return r


# ----------------------------------------------------------------------
# 读
# ----------------------------------------------------------------------

def _order_key(r: SubmissionLogistics):
    return (r.occurred_at or "", r.created_at or "", r.id)


def list_records(db: Session, tenant_id: int, *,
                 tender_id: Optional[int] = None,
                 milestone_id: Optional[int] = None,
                 record_type: Optional[str] = None) -> list[SubmissionLogistics]:
    q = db.query(SubmissionLogistics).filter(
        SubmissionLogistics.tenant_id == tenant_id)
    if tender_id is not None:
        q = q.filter(SubmissionLogistics.tender_id == tender_id)
    if milestone_id is not None:
        q = q.filter(SubmissionLogistics.milestone_id == milestone_id)
    if record_type is not None:
        q = q.filter(SubmissionLogistics.record_type == record_type)
    return sorted(q.all(), key=_order_key)


def record_dict(r: SubmissionLogistics) -> dict:
    return {
        "id": r.id,
        "tenant_id": r.tenant_id,
        "tender_id": r.tender_id,
        "milestone_id": r.milestone_id,
        "record_type": r.record_type,
        "record_label": TYPE_LABELS.get(r.record_type, r.record_type),
        "status": r.status,
        "status_label": STATUS_LABELS.get(r.status, r.status),
        "occurred_at": r.occurred_at,
        "carrier": r.carrier,
        "tracking_no": r.tracking_no,
        "receipt_no": r.receipt_no,
        "receipt_channel": r.receipt_channel,
        "location": r.location,
        "handler": r.handler,
        "note": r.note,
        "confirmed_by": r.confirmed_by,
        "confirmed_at": r.confirmed_at,
        "created_by": r.created_by,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


def sequence_progress(db: Session, tenant_id: int, tender_id: int) -> dict:
    """递交全过程进度（供驾驶舱/时间控制台展示"缺哪一步"）。"""
    rows = list_records(db, tenant_id, tender_id=tender_id)
    done = {r.record_type for r in rows if r.status == "done"}
    steps = [
        {"record_type": rt, "label": TYPE_LABELS[rt], "done": rt in done}
        for rt in LOGISTICS_RECORD_TYPES
    ]
    missing = [s["label"] for s in steps if not s["done"]]
    return {
        "tender_id": tender_id,
        "steps": steps,
        "done_count": len(done),
        "total": len(LOGISTICS_RECORD_TYPES),
        "next_missing": missing[0] if missing else None,
        "complete": not missing,
    }


# ----------------------------------------------------------------------
# 写
# ----------------------------------------------------------------------

def _validate_type(record_type: str) -> str:
    rt = (record_type or "").strip()
    if rt not in LOGISTICS_RECORD_TYPES:
        raise LogisticsValidationError(
            f"记录类型非法：{record_type!r}（允许 {list(LOGISTICS_RECORD_TYPES)}）")
    return rt


def _validate_channel(channel: Optional[str]) -> Optional[str]:
    if channel is None or not str(channel).strip():
        return None
    ch = str(channel).strip()
    if ch not in LOGISTICS_CHANNELS:
        raise LogisticsValidationError(
            f"回执渠道非法：{channel!r}（允许 {list(LOGISTICS_CHANNELS)}）")
    return ch


def create_record(db: Session, tenant_id: int, *, actor: str,
                  record_type: str,
                  tender_id: Optional[int] = None,
                  milestone_id: Optional[int] = None,
                  occurred_at: Optional[str] = None,
                  carrier: Optional[str] = None,
                  tracking_no: Optional[str] = None,
                  receipt_no: Optional[str] = None,
                  receipt_channel: Optional[str] = None,
                  location: Optional[str] = None,
                  handler: Optional[str] = None,
                  note: Optional[str] = None) -> SubmissionLogistics:
    """登记一条物流留痕（默认 planned；确认留痕走 confirm_record）。"""
    rt = _validate_type(record_type)
    ch = _validate_channel(receipt_channel)

    if tender_id is None and milestone_id is None:
        raise LogisticsValidationError("物流记录必须关联招标或里程碑之一")

    if tender_id is not None:
        get_tender(db, tenant_id, tender_id)
    if milestone_id is not None:
        m = get_milestone(db, tenant_id, milestone_id)
        if tender_id is None:
            tender_id = m.tender_id
        elif m.tender_id is not None and m.tender_id != tender_id:
            raise LogisticsValidationError("里程碑不属于该招标")

    row = SubmissionLogistics(
        tenant_id=tenant_id,
        tender_id=tender_id,
        milestone_id=milestone_id,
        record_type=rt,
        status="planned",
        occurred_at=_opt_dt(occurred_at, "发生时间"),
        carrier=carrier,
        tracking_no=tracking_no,
        receipt_no=receipt_no,
        receipt_channel=ch,
        location=location,
        handler=handler,
        note=note,
        confirmed_by=None,
        confirmed_at=None,
        created_by=actor,
        created_at=_now(),
        updated_at=None,
    )
    db.add(row)
    db.flush()
    return row


def _require_receipt(row: SubmissionLogistics) -> None:
    """按记录类型校验"确认留痕"所需证据（fail closed，不猜）。"""
    if row.record_type == "upload_receipt" and not (row.receipt_no or "").strip():
        raise LogisticsValidationError("电子上传回执必须填写回执编号（receipt_no）")
    if row.record_type == "final_submit" and not (
            (row.receipt_no or "").strip()
            or (row.receipt_channel in ("onsite", "courier"))):
        raise LogisticsValidationError(
            "最终递交必须填写回执编号，或声明现场/快递渠道（receipt_channel）")
    if row.record_type == "package" and not (
            (row.carrier or "").strip() or (row.tracking_no or "").strip()
            or (row.handler or "").strip()):
        raise LogisticsValidationError(
            "封装记录至少需要承运方、物流单号或经办人之一（留痕证据）")


def _check_sequence(db: Session, tenant_id: int,
                    row: SubmissionLogistics) -> None:
    required = _SEQUENCE_REQUIRES.get(row.record_type)
    if not required or row.tender_id is None:
        return
    done_types = {r.record_type for r in
                  list_records(db, tenant_id, tender_id=row.tender_id)
                  if r.status == "done"}
    if not (set(required) & done_types):
        labels = " 或 ".join(TYPE_LABELS[t] for t in required)
        raise LogisticsLifecycleError(
            f"「{TYPE_LABELS[row.record_type]}」确认前需先留痕：{labels}")


def confirm_record(db: Session, tenant_id: int, record_id: int, *,
                   actor: str,
                   occurred_at: Optional[str] = None,
                   receipt_no: Optional[str] = None,
                   receipt_channel: Optional[str] = None,
                   carrier: Optional[str] = None,
                   tracking_no: Optional[str] = None,
                   location: Optional[str] = None,
                   handler: Optional[str] = None,
                   note: Optional[str] = None) -> SubmissionLogistics:
    """确认留痕（planned → done）：补齐证据、写服务端身份与时间。"""
    row = get_record(db, tenant_id, record_id)
    if row.status == "done":
        raise LogisticsLifecycleError("该记录已确认留痕，不可重复确认")
    if row.status == "cancelled":
        raise LogisticsLifecycleError("该记录已取消，不可确认")

    if receipt_no is not None:
        row.receipt_no = receipt_no
    if receipt_channel is not None:
        row.receipt_channel = _validate_channel(receipt_channel)
    if carrier is not None:
        row.carrier = carrier
    if tracking_no is not None:
        row.tracking_no = tracking_no
    if location is not None:
        row.location = location
    if handler is not None:
        row.handler = handler
    if note is not None:
        row.note = note

    _require_receipt(row)
    _check_sequence(db, tenant_id, row)

    row.occurred_at = _opt_dt(occurred_at, "发生时间") or row.occurred_at or _now()
    row.status = "done"
    row.confirmed_by = actor
    row.confirmed_at = _now()
    row.updated_at = _now()
    db.flush()
    return row


def cancel_record(db: Session, tenant_id: int, record_id: int, *,
                  actor: str) -> SubmissionLogistics:
    row = get_record(db, tenant_id, record_id)
    if row.status != "planned":
        raise LogisticsLifecycleError(
            f"记录当前状态 {row.status} 不可取消（仅 planned 可取消）")
    row.status = "cancelled"
    row.updated_at = _now()
    db.flush()
    return row
