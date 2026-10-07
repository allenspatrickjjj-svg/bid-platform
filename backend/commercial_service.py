"""Phase 37 — Commercial Terms 服务层。

安全约束（与 R1 §9–§20 完整 LIVE 业务流一致）：
- **tenant 守卫**：所有读/写按 ``tenant_id`` 过滤；跨租户 ID 一律
  ``CommercialTenancyError`` → 路由层映射 404（不泄露跨租户存在性）。
- **身份/授权在路由层**：本层接收已解析的 ``tenant_id``；``created_by`` /
  ``approved_by`` 由路由层从服务端会话派生，**绝不接受请求体 actor/tenant**
  （``CLIENT_TRUSTED_COMMERCIAL_ACTOR=0``）。
- **状态机** ``DRAFT → SUBMITTED → APPROVED``；APPROVED 后任何内容变更 DENIED
  （``COMMERCIAL_APPROVED_MUTATION=0``）。
- **批准服务端身份派生**（``approved_by``），AI 不得直接批准；须人工触发。
- **digest** 为条款内容锁定摘要，APPROVED 后不可变。
"""
from __future__ import annotations

import datetime
import hashlib
import json
from typing import Optional

from sqlalchemy.orm import Session

from models import CommercialTerm, Tender

COMMERCIAL_STATUSES = ("DRAFT", "SUBMITTED", "APPROVED")
_ALLOWED_SUBMIT_TRANSITIONS = {("DRAFT", "SUBMITTED"), ("SUBMITTED", "SUBMITTED")}
_ALLOWED_APPROVE_TRANSITIONS = {("SUBMITTED", "APPROVED")}


# ----------------------------------------------------------------------
# 异常
# ----------------------------------------------------------------------

class CommercialError(Exception):
    """商务域基础错误。"""


class CommercialValidationError(CommercialError):
    """输入/状态校验失败（→ 400）。"""


class CommercialNotFoundError(CommercialError):
    """资源不存在（→ 404）。"""


class CommercialTenancyError(CommercialError):
    """跨租户访问（→ 404，不泄露存在性）。"""


class CommercialLifecycleError(CommercialError):
    """生命周期冲突（→ 409）。"""


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _compute_digest(name, payment, delivery, warranty, risk, note, status) -> str:
    payload = {
        "name": name or "",
        "payment": payment or "",
        "delivery": delivery or "",
        "warranty": warranty or "",
        "risk": risk or "",
        "note": note or "",
        "status": status,
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------
# tenant 守卫（读取）
# ----------------------------------------------------------------------

def get_tender(db: Session, tenant_id: int, tender_id: int) -> Tender:
    t = (db.query(Tender)
         .filter(Tender.id == tender_id, Tender.tenant_id == tenant_id)
         .first())
    if t is None:
        raise CommercialTenancyError("招标不存在或不属于当前租户")
    return t


def get_term(db: Session, tenant_id: int, term_id: int) -> CommercialTerm:
    t = (db.query(CommercialTerm)
         .filter(CommercialTerm.id == term_id,
                 CommercialTerm.tenant_id == tenant_id)
         .first())
    if t is None:
        raise CommercialTenancyError("商务条款不存在或不属于当前租户")
    return t


def get_term_by_tender(db: Session, tenant_id: int, tender_id: int) -> Optional[CommercialTerm]:
    return (db.query(CommercialTerm)
            .filter(CommercialTerm.tenant_id == tenant_id,
                    CommercialTerm.tender_id == tender_id)
            .first())


def ensure_term(db: Session, tenant_id: int, tender_id: int, *,
                created_by: str) -> CommercialTerm:
    get_tender(db, tenant_id, tender_id)
    row = get_term_by_tender(db, tenant_id, tender_id)
    if row is not None:
        return row
    row = CommercialTerm(
        tenant_id=tenant_id, tender_id=tender_id,
        name=None, status="DRAFT",
        payment=None, delivery=None, warranty=None, risk=None, note=None,
        created_by=created_by, approved_by=None,
        created_at=_now(), approved_at=None, digest=None,
    )
    db.add(row)
    db.flush()
    return row


def save_term(db: Session, tenant_id: int, tender_id: int, *, created_by: str,
              name: Optional[str] = None, payment: Optional[str] = None,
              delivery: Optional[str] = None, warranty: Optional[str] = None,
              risk: Optional[str] = None, note: Optional[str] = None) -> CommercialTerm:
    """保存/更新商务条款内容（APPROVED 后 DENIED）。"""
    term = ensure_term(db, tenant_id, tender_id, created_by=created_by)
    if term.status == "APPROVED":
        raise CommercialLifecycleError(
            "商务条款已批准，内容不可变更（须撤销批准后才能修改）")
    term.name = name
    term.payment = payment
    term.delivery = delivery
    term.warranty = warranty
    term.risk = risk
    term.note = note
    term.digest = _compute_digest(
        term.name, term.payment, term.delivery, term.warranty,
        term.risk, term.note, term.status)
    return term


def submit_term(db: Session, tenant_id: int, term_id: int, *,
                created_by: str) -> CommercialTerm:
    """提交商务条款（DRAFT/SUBMITTED → SUBMITTED）。"""
    term = get_term(db, tenant_id, term_id)
    if (term.status, "SUBMITTED") not in _ALLOWED_SUBMIT_TRANSITIONS:
        raise CommercialLifecycleError(
            f"商务条款当前状态 {term.status} 不可提交（须为 DRAFT）")
    term.status = "SUBMITTED"
    term.digest = _compute_digest(
        term.name, term.payment, term.delivery, term.warranty,
        term.risk, term.note, term.status)
    return term


def approve_term(db: Session, tenant_id: int, term_id: int, *,
                 approved_by: str) -> CommercialTerm:
    """批准商务条款（SUBMITTED → APPROVED，服务端身份派生）。"""
    term = get_term(db, tenant_id, term_id)
    if (term.status, "APPROVED") not in _ALLOWED_APPROVE_TRANSITIONS:
        raise CommercialLifecycleError(
            f"商务条款当前状态 {term.status} 不可批准（须先提交为 SUBMITTED）")
    term.status = "APPROVED"
    term.approved_by = approved_by
    term.approved_at = _now()
    term.digest = _compute_digest(
        term.name, term.payment, term.delivery, term.warranty,
        term.risk, term.note, term.status)
    return term


def commercial_dict(term: CommercialTerm) -> dict:
    return {
        "id": term.id,
        "tenant_id": term.tenant_id,
        "tender_id": term.tender_id,
        "name": term.name,
        "status": term.status,
        "payment": term.payment,
        "delivery": term.delivery,
        "warranty": term.warranty,
        "risk": term.risk,
        "note": term.note,
        "created_by": term.created_by,
        "approved_by": term.approved_by,
        "created_at": term.created_at,
        "approved_at": term.approved_at,
        "digest": term.digest,
    }
