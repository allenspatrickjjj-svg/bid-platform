"""REPAIR-24 — 飞轮复盘服务（状态机 + 知识回流，幂等）。

状态机
    DRAFT → PENDING_REVIEW → CONFIRMED
                           ↘ REJECTED → （可重新 submit 回 PENDING_REVIEW）

红线
    * 同一 (tenant, tender) 仅一份复盘（数据库唯一约束兜底）
    * 只有 CONFIRMED 才能沉淀知识；AI/自动流程不得直接写 CONFIRMED
    * 沉淀复用 knowledge_documents，source_type='retrospective'，按唯一约束幂等
    * 所有跨租户访问一律 404，不泄露存在性
"""
from __future__ import annotations

import datetime
import hashlib
import json
from typing import Iterable, Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import (BizProject, KnowledgeDocument, Retrospective,
                    RetrospectiveFinding, Tender, Tenant)
from models_bid_knowledge import BidCase, FailureCase

FINDING_KINDS = ("success", "failure", "risk", "improvement")
OUTCOMES = ("won", "lost", "invalid", "abandoned", "unknown")
EDITABLE = ("DRAFT", "REJECTED")


class RetrospectiveError(Exception):
    """领域错误基类。"""


class RetrospectiveNotFound(RetrospectiveError):
    pass


class RetrospectiveConflict(RetrospectiveError):
    pass


class RetrospectiveValidation(RetrospectiveError):
    pass


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def get_tenant(db: Session, tenant_id: int) -> Tenant:
    row = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if row is None:
        raise RetrospectiveNotFound("租户不存在")
    return row


def get_retro(db: Session, tenant_id: int, retro_id: int) -> Retrospective:
    row = (db.query(Retrospective)
           .filter(Retrospective.id == retro_id,
                   Retrospective.tenant_id == tenant_id).first())
    if row is None:
        raise RetrospectiveNotFound("复盘不存在或无权访问")
    return row


def get_by_tender(db: Session, tenant_id: int, tender_id: int) -> Optional[Retrospective]:
    return (db.query(Retrospective)
            .filter(Retrospective.tenant_id == tenant_id,
                    Retrospective.tender_id == tender_id).first())


def create_or_get(db: Session, tenant_id: int, tender_id: int, *,
                  outcome: str = "unknown", summary: str = "",
                  actor: str = "") -> tuple[Retrospective, bool]:
    """创建复盘草稿；同一招标重复调用返回既有记录（幂等）。"""
    if outcome not in OUTCOMES:
        raise RetrospectiveValidation(f"outcome 必须为 {OUTCOMES}，实际 {outcome!r}")
    tender = (db.query(Tender)
              .filter(Tender.id == tender_id, Tender.tenant_id == tenant_id).first())
    if tender is None or not tender.biz_project_id:
        raise RetrospectiveNotFound("招标不存在、未归属项目或无权访问")
    project = (db.query(BizProject)
               .filter(BizProject.id == tender.biz_project_id,
                       BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise RetrospectiveNotFound("项目不存在或无权访问")

    existing = get_by_tender(db, tenant_id, tender_id)
    if existing is not None:
        return existing, False

    row = Retrospective(tenant_id=tenant_id, biz_project_id=project.id,
                        tender_id=tender_id, outcome=outcome,
                        summary=(summary or None), status="DRAFT",
                        created_by=actor or None, knowledge_status="NONE",
                        created_at=_now(), updated_at=_now())
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # 并发创建：唯一约束兜底，回读已有记录
        db.rollback()
        again = get_by_tender(db, tenant_id, tender_id)
        if again is None:
            raise RetrospectiveConflict("复盘创建冲突，请重试")
        return again, False
    db.refresh(row)
    return row, True


def update_draft(db: Session, row: Retrospective, *, outcome=None, summary=None) -> Retrospective:
    if row.status not in EDITABLE:
        raise RetrospectiveConflict(f"{row.status} 状态不可编辑（仅草稿/驳回可改）")
    if outcome is not None:
        if outcome not in OUTCOMES:
            raise RetrospectiveValidation(f"outcome 必须为 {OUTCOMES}")
        row.outcome = outcome
    if summary is not None:
        row.summary = summary or None
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return row


def add_finding(db: Session, row: Retrospective, *, kind: str, content: str,
                title: str = "", evidence_kind: str = "", evidence_id=None,
                evidence_note: str = "") -> RetrospectiveFinding:
    if row.status not in EDITABLE:
        raise RetrospectiveConflict(f"{row.status} 状态不可追加条目")
    if kind not in FINDING_KINDS:
        raise RetrospectiveValidation(f"kind 必须为 {FINDING_KINDS}，实际 {kind!r}")
    text = (content or "").strip()
    if not text:
        raise RetrospectiveValidation("content 不得为空")
    order_no = (db.query(func.coalesce(func.max(RetrospectiveFinding.order_no), 0))
                .filter(RetrospectiveFinding.retrospective_id == row.id).scalar() or 0) + 1
    item = RetrospectiveFinding(
        tenant_id=row.tenant_id, retrospective_id=row.id, kind=kind,
        title=(title or None), content=text,
        evidence_kind=(evidence_kind or None),
        evidence_id=int(evidence_id) if evidence_id not in (None, "") else None,
        evidence_note=(evidence_note or None), order_no=order_no,
        created_at=_now())
    db.add(item)
    row.updated_at = _now()
    db.commit()
    db.refresh(item)
    return item


def delete_finding(db: Session, row: Retrospective, finding_id: int) -> None:
    if row.status not in EDITABLE:
        raise RetrospectiveConflict(f"{row.status} 状态不可删除条目")
    item = (db.query(RetrospectiveFinding)
            .filter(RetrospectiveFinding.id == finding_id,
                    RetrospectiveFinding.retrospective_id == row.id,
                    RetrospectiveFinding.tenant_id == row.tenant_id).first())
    if item is None:
        raise RetrospectiveNotFound("条目不存在")
    db.delete(item)
    row.updated_at = _now()
    db.commit()


def submit(db: Session, row: Retrospective, actor: str) -> Retrospective:
    if row.status not in EDITABLE:
        raise RetrospectiveConflict(f"{row.status} 状态不可提交")
    if not (row.findings or []):
        raise RetrospectiveValidation("至少需要一条复盘条目才能提交审核")
    row.status = "PENDING_REVIEW"
    row.submitted_by = actor or None
    row.submitted_at = _now()
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return row


def confirm(db: Session, row: Retrospective, actor: str) -> Retrospective:
    """人工确认（Human Gate）。只允许 PENDING_REVIEW → CONFIRMED。"""
    if row.status != "PENDING_REVIEW":
        raise RetrospectiveConflict(f"仅 PENDING_REVIEW 可确认（当前 {row.status}）")
    # 单账号环境（如新建租户只有一名管理员）必须能走完闭环；
    # 因此不硬性禁止自审，但由调用方在审计里标注 self_review=true（见路由层）。
    row.status = "CONFIRMED"
    row.confirmed_by = actor or None
    row.confirmed_at = _now()
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return row


def reject(db: Session, row: Retrospective, actor: str, reason: str) -> Retrospective:
    if row.status != "PENDING_REVIEW":
        raise RetrospectiveConflict(f"仅 PENDING_REVIEW 可驳回（当前 {row.status}）")
    if not (reason or "").strip():
        raise RetrospectiveValidation("驳回必须填写原因")
    row.status = "REJECTED"
    row.rejected_reason = reason.strip()
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return row


def _build_document(row: Retrospective) -> tuple[str, str]:
    tender = row.tender
    label = {"success": "成功经验", "failure": "失败原因",
             "risk": "问题与风险", "improvement": "改进措施"}
    lines = [f"招标: {tender.title if tender else row.tender_id}",
             f"结果: {row.outcome}",
             f"复盘摘要: {row.summary or '（未填写）'}"]
    for kind in FINDING_KINDS:
        items = [f for f in row.findings if f.kind == kind]
        if not items:
            continue
        lines.append(f"\n【{label[kind]}】")
        for idx, f in enumerate(items, start=1):
            ev = f"（证据 {f.evidence_kind}#{f.evidence_id}）" if f.evidence_kind else ""
            lines.append(f"{idx}. {f.title + '：' if f.title else ''}{f.content}{ev}")
    return f"复盘-{tender.title or row.tender_id}", "\n".join(lines)


def deposit_knowledge(db: Session, row: Retrospective, *, commit: bool = True) -> dict:
    """CONFIRMED 复盘沉淀到租户投标经验库（幂等）。"""
    if row.status != "CONFIRMED":
        raise RetrospectiveConflict(
            f"只有 CONFIRMED 复盘可沉淀知识（当前 {row.status}）")
    if row.knowledge_document_id:
        case = sync_case(db, row, commit=commit)
        return {"retrospective_id": row.id,
                "knowledge_document_id": row.knowledge_document_id,
                "deposited": False, "idempotent": True, **case}

    existing = (db.query(KnowledgeDocument)
                .filter(KnowledgeDocument.tenant_id == row.tenant_id,
                        KnowledgeDocument.source_type == "retrospective",
                        KnowledgeDocument.source_id == row.id).first())
    if existing is not None:
        row.knowledge_document_id = existing.id
        row.knowledge_status = "DEPOSITED"
        row.deposited_at = row.deposited_at or _now()
        # REPAIR-47A-08：本条与「已回填 knowledge_document_id」的早退分支必须一致——
        # 两处都是幂等重放，都必须重新同步案例，否则「文档已存在但案例缺失」时
        # 永远补不上案例（复盘中 source 与案例投影会脱节）。
        case = sync_case(db, row, commit=False)
        if commit:
            db.commit()
        return {"retrospective_id": row.id, "knowledge_document_id": existing.id,
                "deposited": True, "idempotent": True, **case}

    import flywheel as fw
    import rag
    kb = fw._ensure_knowledge_base(db, row.tenant_id, commit=False)  # noqa: SLF001
    title, body = _build_document(row)
    doc = rag.add_document(db, kb.id, row.tenant_id, title=title, content=body,
                           source="retrospective", commit=False)
    doc.source_type = "retrospective"
    doc.source_id = row.id
    doc.content_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
    doc.provenance = json.dumps({
        "retrospective_id": row.id, "tender_id": row.tender_id,
        "biz_project_id": row.biz_project_id, "outcome": row.outcome,
        "confirmed_by": row.confirmed_by, "confirmed_at": row.confirmed_at,
        "finding_count": len(row.findings or []),
    }, ensure_ascii=False)
    row.knowledge_document_id = doc.id
    row.knowledge_status = "DEPOSITED"
    row.deposited_at = _now()
    row.updated_at = _now()
    case = sync_case(db, row, commit=False)
    if commit:
        db.commit()
    return {"retrospective_id": row.id, "knowledge_document_id": doc.id,
            "deposited": True, "idempotent": False, **case}


def sync_case(db: Session, row: Retrospective, *, commit: bool = True) -> dict:
    """把 CONFIRMED 复盘投影为案例中心可读的案例（幂等）。

    设计（ADR-E）：案例行只放标题与结论摘要，正文/证据仍在复盘表；
    通过 source_retrospective_id 双向可追溯，不重复保存正文。
    """
    if row.status != "CONFIRMED":
        raise RetrospectiveConflict(
            f"只有 CONFIRMED 复盘可进入正式案例（当前 {row.status}）")
    if row.outcome == "won":
        kind = "success"
    elif row.outcome in ("lost", "invalid", "abandoned"):
        kind = "failure"
    else:
        return {"case_kind": None, "case_id": None,
                "skipped": "outcome=unknown 不生成案例"}

    tender = row.tender
    title = (tender.title if tender is not None else f"招标#{row.tender_id}")
    findings = row.findings or []

    def _join(k: str) -> str:
        return "\n".join(f.content for f in findings if f.kind == k)

    if kind == "success":
        existing = (db.query(BidCase)
                    .filter(BidCase.tenant_id == row.tenant_id,
                            BidCase.source_retrospective_id == row.id).first())
        target = existing or BidCase(
            tenant_id=row.tenant_id, project_id=row.biz_project_id,
            case_code=f"RETRO-{row.id}", case_name=title,
            source_retrospective_id=row.id)
        target.biz_project_id = row.biz_project_id
        target.tender_id = row.tender_id
        target.case_name = title
        target.bidding_unit = (tender.tenderer if tender is not None else None)
        target.lifecycle_status = "APPROVED"
        target.human_approval_state = "APPROVED"
        target.updated_at = func.now()
        if existing is None:
            db.add(target)
    else:
        existing = (db.query(FailureCase)
                    .filter(FailureCase.tenant_id == row.tenant_id,
                            FailureCase.source_retrospective_id == row.id).first())
        target = existing or FailureCase(
            tenant_id=row.tenant_id, project_name=title,
            source_retrospective_id=row.id)
        target.project_name = title
        target.biz_project_id = row.biz_project_id
        target.tender_id = row.tender_id
        target.failure_reasons = _join("failure") or None
        target.improvement_suggestions = _join("improvement") or None
        target.competition_analysis = _join("risk") or None
        target.human_approval_state = "APPROVED"
        if existing is None:
            db.add(target)

    if commit:
        db.commit()
        db.refresh(target)
    else:
        db.flush()
    return {"case_kind": kind, "case_id": target.id, "created": existing is None}


def list_cases(db: Session, tenant_id: int, *, kind=None, project_id=None,
               q=None, limit: int = 50, offset: int = 0) -> dict:
    """案例中心统一读取（success=bid_cases / failure=failure_cases）。"""
    items = []
    if kind in (None, "success"):
        qs = (db.query(BidCase)
              .filter(BidCase.tenant_id == tenant_id,
                      BidCase.source_retrospective_id.isnot(None)))
        if project_id is not None:
            qs = qs.filter(BidCase.biz_project_id == project_id)
        if q:
            qs = qs.filter(BidCase.case_name.ilike(f"%{q}%"))
        for c in qs.order_by(BidCase.id.desc()).limit(limit).offset(offset).all():
            items.append({"kind": "success", "case_id": c.id, "title": c.case_name,
                          "tenant_id": c.tenant_id, "biz_project_id": c.biz_project_id,
                          "tender_id": c.tender_id,
                          "retrospective_id": c.source_retrospective_id,
                          "approval": c.human_approval_state,
                          "created_at": c.created_at.isoformat() if c.created_at else None})
    if kind in (None, "failure"):
        qs = (db.query(FailureCase)
              .filter(FailureCase.tenant_id == tenant_id,
                      FailureCase.source_retrospective_id.isnot(None)))
        if project_id is not None:
            qs = qs.filter(FailureCase.biz_project_id == project_id)
        if q:
            qs = qs.filter(FailureCase.project_name.ilike(f"%{q}%"))
        for c in qs.order_by(FailureCase.id.desc()).limit(limit).offset(offset).all():
            items.append({"kind": "failure", "case_id": c.id, "title": c.project_name,
                          "tenant_id": c.tenant_id, "biz_project_id": c.biz_project_id,
                          "tender_id": c.tender_id,
                          "retrospective_id": c.source_retrospective_id,
                          "approval": c.human_approval_state,
                          "created_at": c.created_at.isoformat() if c.created_at else None})
    items.sort(key=lambda x: (x["created_at"] or ""), reverse=True)
    return {"total": len(items), "count": len(items), "items": items}


def case_detail(db: Session, tenant_id: int, kind: str, case_id: int) -> dict:
    """案例详情：回溯原始复盘、招标、项目与条目（证据）。"""
    model = BidCase if kind == "success" else FailureCase
    row = (db.query(model)
           .filter(model.id == case_id, model.tenant_id == tenant_id).first())
    if row is None:
        raise RetrospectiveNotFound("案例不存在或无权访问")
    retro = None
    if row.source_retrospective_id:
        retro = (db.query(Retrospective)
                 .filter(Retrospective.id == row.source_retrospective_id,
                         Retrospective.tenant_id == tenant_id).first())
    return {
        "kind": kind, "case_id": row.id,
        "title": getattr(row, "case_name", None) or getattr(row, "project_name", None),
        "tenant_id": row.tenant_id, "biz_project_id": row.biz_project_id,
        "tender_id": row.tender_id, "retrospective_id": row.source_retrospective_id,
        "approval": row.human_approval_state,
        "retrospective": retro_dict(retro) if retro is not None else None,
    }


def retro_dict(row: Retrospective, *, with_findings: bool = True) -> dict:
    data = {
        "id": row.id, "tenant_id": row.tenant_id,
        "biz_project_id": row.biz_project_id, "tender_id": row.tender_id,
        "outcome": row.outcome, "status": row.status,
        "summary": row.summary, "created_by": row.created_by,
        "submitted_by": row.submitted_by, "submitted_at": row.submitted_at,
        "confirmed_by": row.confirmed_by, "confirmed_at": row.confirmed_at,
        "rejected_reason": row.rejected_reason,
        "knowledge_status": row.knowledge_status,
        "knowledge_document_id": row.knowledge_document_id,
        "deposited_at": row.deposited_at,
        "created_at": row.created_at, "updated_at": row.updated_at,
    }
    if with_findings:
        data["findings"] = [{
            "id": f.id, "kind": f.kind, "title": f.title, "content": f.content,
            "evidence_kind": f.evidence_kind, "evidence_id": f.evidence_id,
            "evidence_note": f.evidence_note, "order_no": f.order_no,
        } for f in (row.findings or [])]
    return data


def list_retros(db: Session, tenant_id: int, *, project_id=None,
                tender_id=None, status=None, limit: int = 50, offset: int = 0) -> dict:
    q = db.query(Retrospective).filter(Retrospective.tenant_id == tenant_id)
    if project_id is not None:
        q = q.filter(Retrospective.biz_project_id == project_id)
    if tender_id is not None:
        q = q.filter(Retrospective.tender_id == tender_id)
    if status:
        q = q.filter(Retrospective.status == status)
    total = q.count()
    rows = q.order_by(Retrospective.id.desc()).offset(offset).limit(limit).all()
    return {"total": total, "count": len(rows), "limit": limit, "offset": offset,
            "items": [retro_dict(r, with_findings=False) for r in rows]}
