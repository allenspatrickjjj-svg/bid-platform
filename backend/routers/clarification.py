"""澄清问询函 API（TP-BC-01）。

草稿→人工编辑→审核确认→导出。正式确认需 agent.review，身份取自认证上下文。
"""
from __future__ import annotations

import io
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from database import get_db
from models import (BidDocument, BizProject, ClarificationItem,
                    ClarificationLetter, Project)
from auth import require_password_current
from legacy_tenant_http import require_legacy_tenant
from identity_bridge import resolve_principal
from rbac import has_permission
import clarification as rules

router = APIRouter(prefix="/api/clarification", tags=["clarification"])


def _now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _project(db: Session, tenant_id: int, project_id: int):
    """项目校验跨双平面：canonical biz_projects 优先，回退 legacy projects。

    业务页面用 biz_projects 的 id；仅校验 legacy 会让真实业务项目 404。
    """
    row = db.query(BizProject).filter(
        BizProject.id == project_id, BizProject.tenant_id == tenant_id).first()
    if row is not None:
        return row
    return db.query(Project).filter(
        Project.id == project_id, Project.tenant_id == tenant_id).first()


def _letter(db: Session, tenant_id: int, letter_id: int) -> ClarificationLetter:
    row = db.query(ClarificationLetter).filter(
        ClarificationLetter.id == letter_id,
        ClarificationLetter.tenant_id == tenant_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="问询函不存在")
    return row


def _can_confirm(db: Session, tenant_id: int, user) -> str:
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="缺少已绑定身份主体")
    if not has_permission(db, tenant_id, principal.id, "agent.review"):
        raise HTTPException(status_code=403, detail="缺少 agent.review 权限")
    return f"user:{user.id}"


def _serialize(letter: ClarificationLetter, items) -> dict:
    return {
        "id": letter.id, "project_id": letter.project_id,
        "document_id": letter.document_id, "title": letter.title,
        "reference_no": letter.reference_no, "status": letter.status,
        "version": int(letter.version or 0), "created_by": letter.created_by,
        "confirmed_by": letter.confirmed_by, "confirmed_at": letter.confirmed_at,
        "items": [{
            "id": i.id, "order": i.item_order, "title": i.title,
            "question_type": i.question_type, "source_quote": i.source_quote,
            "source_locator": i.source_locator, "question": i.question,
            "suggestion": i.suggestion, "severity": i.severity, "included": bool(i.included),
        } for i in items],
    }


def _items(db: Session, letter_id: int):
    return (db.query(ClarificationItem)
            .filter(ClarificationItem.letter_id == letter_id)
            .order_by(ClarificationItem.item_order, ClarificationItem.id).all())


@router.post("/letters")
def create_letter(payload: dict = Body(...),
                  tenant_id: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """基于招标文件生成问询函草稿（规则检测，逐条带原文）。"""
    document_id = payload.get("document_id")
    doc = None
    if document_id is not None:
        doc = db.query(BidDocument).filter(
            BidDocument.id == int(document_id),
            BidDocument.tenant_id == tenant_id).first()
        if doc is None:
            raise HTTPException(status_code=404, detail="文档不存在")
    project_id = payload.get("project_id") or (doc.project_id if doc else None)
    if project_id is not None:
        p = _project(db, tenant_id, int(project_id))
        if p is None:
            raise HTTPException(status_code=404, detail="项目不存在")

    raw_text = (payload.get("text") or "").strip()
    source_text = raw_text or ((doc.content or "") if doc else "")
    found = rules.detect(source_text)
    now = _now()
    letter = ClarificationLetter(
        tenant_id=tenant_id, project_id=project_id,
        document_id=doc.id if doc else None,
        title=(payload.get("title") or "招标文件澄清问题函").strip(),
        status="DRAFT", version=0, created_by=f"user:{user.id}",
        created_at=now, updated_at=now,
    )
    db.add(letter); db.flush()
    for idx, item in enumerate(found, start=1):
        db.add(ClarificationItem(
            letter_id=letter.id, tenant_id=tenant_id, item_order=idx,
            title=str(item["title"])[:120], question_type=item["question_type"],
            source_quote=item["source_quote"], source_locator=item["source_locator"],
            question=item["question"], suggestion=item["suggestion"],
            severity=item["severity"], included=True, created_at=now,
        ))
    db.commit()
    return _serialize(letter, _items(db, letter.id))


@router.get("/letters")
def list_letters(project_id: int,
                 tenant_id: int = Depends(require_legacy_tenant),
                 user=Depends(require_password_current),
                 db: Session = Depends(get_db)):
    rows = (db.query(ClarificationLetter)
            .filter(ClarificationLetter.tenant_id == tenant_id,
                    ClarificationLetter.project_id == project_id)
            .order_by(ClarificationLetter.id.desc()).all())
    return {"letters": [{"id": r.id, "title": r.title, "status": r.status,
                         "version": int(r.version or 0),
                         "items": len(_items(db, r.id))} for r in rows]}


@router.get("/letters/{letter_id}")
def get_letter(letter_id: int,
               tenant_id: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    letter = _letter(db, tenant_id, letter_id)
    return _serialize(letter, _items(db, letter.id))


@router.put("/letters/{letter_id}")
def save_draft(letter_id: int, payload: dict = Body(...),
               tenant_id: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    """人工编辑：整函保存，带 expected_version；已确认函件不可再改。"""
    letter = _letter(db, tenant_id, letter_id)
    if letter.status == "CONFIRMED":
        raise HTTPException(status_code=409, detail={"code": "ALREADY_CONFIRMED"})
    expected = payload.get("expected_version")
    current = int(letter.version or 0)
    if expected is not None and int(expected) != current:
        raise HTTPException(status_code=409, detail={
            "code": "VERSION_CONFLICT", "expected": expected, "actual": current})
    if "title" in payload:
        letter.title = str(payload["title"]).strip() or letter.title
    items = payload.get("items")
    if isinstance(items, list):
        keep_ids = []
        for idx, raw in enumerate(items, start=1):
            if not isinstance(raw, dict):
                continue
            title = (raw.get("title") or "").strip()
            question = (raw.get("question") or "").strip()
            if not title or not question:
                raise HTTPException(status_code=400, detail="问题标题与内容必填")
            row = None
            if raw.get("id"):
                row = (db.query(ClarificationItem)
                       .filter(ClarificationItem.id == int(raw["id"]),
                               ClarificationItem.letter_id == letter.id).first())
            if row is None:
                row = ClarificationItem(letter_id=letter.id, tenant_id=tenant_id,
                                        created_at=_now())
                db.add(row)
            row.item_order = idx
            row.title = title[:120]
            row.question = question
            row.question_type = raw.get("question_type") or row.question_type
            row.suggestion = raw.get("suggestion") if raw.get("suggestion") is not None else row.suggestion
            row.severity = raw.get("severity") or row.severity
            row.included = bool(raw.get("included", True))
            keep_ids.append(row)
        for row in _items(db, letter.id):
            if row not in keep_ids:
                db.delete(row)
    letter.version = current + 1
    letter.updated_at = _now()
    db.commit()
    return _serialize(letter, _items(db, letter.id))


@router.post("/letters/{letter_id}/confirm")
def confirm(letter_id: int,
            tenant_id: int = Depends(require_legacy_tenant),
            user=Depends(require_password_current),
            db: Session = Depends(get_db)):
    """正式确认：需 agent.review；幂等（已确认返回 200 同状态）。"""
    actor = _can_confirm(db, tenant_id, user)
    letter = _letter(db, tenant_id, letter_id)
    if letter.status == "CONFIRMED":
        return _serialize(letter, _items(db, letter.id))
    included = [i for i in _items(db, letter.id) if i.included]
    if not included:
        raise HTTPException(status_code=409, detail="没有可确认的问题条目")
    letter.status = "CONFIRMED"
    letter.confirmed_by = actor
    letter.confirmed_at = _now()
    letter.version = int(letter.version or 0) + 1
    letter.updated_at = letter.confirmed_at
    db.commit()
    return _serialize(letter, _items(db, letter.id))


@router.get("/letters/{letter_id}/export")
def export_docx(letter_id: int,
                tenant_id: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    """导出正式问询函（仅 CONFIRMED 可导出；内容取自服务端已保存版本）。"""
    letter = _letter(db, tenant_id, letter_id)
    if letter.status != "CONFIRMED":
        raise HTTPException(status_code=409, detail={"code": "NOT_CONFIRMED"})
    from docx import Document

    p = _project(db, tenant_id, letter.project_id) if letter.project_id else None
    doc = Document()
    doc.add_heading(letter.title, 0)
    doc.add_paragraph(f"项目：{getattr(p, 'name', '—')}")
    doc.add_paragraph(f"编号：{letter.reference_no or f'CL-{letter.id:04d}'}")
    doc.add_paragraph(f"日期：{(letter.confirmed_at or '')[:10]}")
    doc.add_paragraph(f"确认人：{letter.confirmed_by or ''}")
    doc.add_paragraph("")
    n = 0
    for item in _items(db, letter.id):
        if not item.included:
            continue
        n += 1
        doc.add_paragraph(f"{n}. {item.title}", style="Heading 2")
        doc.add_paragraph(f"问题：{item.question}")
        if item.source_quote:
            doc.add_paragraph(f"原文依据（{item.source_locator or '原文'}）：{item.source_quote}")
        if item.suggestion:
            doc.add_paragraph(f"说明：{item.suggestion}")
    buf = io.BytesIO(); doc.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="clarification-{letter.id}.docx"'},
    )
