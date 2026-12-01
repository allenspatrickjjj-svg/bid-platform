"""投标评分工作台服务（SCORING_WORKBENCH_01）。

原则
----
* 不新建评分标准：只读既有 ScoreCard / BizScoreItem / Requirement / Evidence。
* 招标分值只读；方案建议得分另存，绝不回写评分项。
* 所有写入带 tenant_id；查询一律先按 tenant 过滤再按项目过滤。
* 总结为确定性文本，数据缺失处写「待确认」，不编造指标。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from models import (BizProject, BizScoreItem, Evidence, Requirement, ScoreCard,
                    Tender, WorkbenchChapter, WorkbenchChapterScore,
                    WorkbenchSummary, WorkbenchTask, WorkbenchTaskVersion)

COMMERCIAL_SOLUTION_WORDS = ("售后", "进度", "培训", "质量", "运维", "服务", "应急", "组织")
PRICE_WORDS = ("报价", "价格")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _cards(db: Session, tenant_id: int, pid: int) -> List[ScoreCard]:
    tenders = (db.query(Tender)
               .filter(Tender.tenant_id == tenant_id, Tender.biz_project_id == pid).all())
    if not tenders:
        return []
    ids = [t.id for t in tenders]
    return (db.query(ScoreCard)
            .filter(ScoreCard.tenant_id == tenant_id, ScoreCard.tender_id.in_(ids))
            .order_by(ScoreCard.id).all())


def _items(db: Session, tenant_id: int, card_id: int) -> List[BizScoreItem]:
    return (db.query(BizScoreItem)
            .filter(BizScoreItem.tenant_id == tenant_id,
                    BizScoreItem.score_card_id == card_id)
            .order_by(BizScoreItem.id).all())


def _requirement(db: Session, tenant_id: int, item: BizScoreItem) -> Optional[Requirement]:
    if not item.requirement_id:
        return None
    return (db.query(Requirement)
            .filter(Requirement.id == item.requirement_id,
                    Requirement.tenant_id == tenant_id).first())


def _evidence_count(db: Session, tenant_id: int, item_id: int) -> int:
    return (db.query(Evidence)
            .filter(Evidence.tenant_id == tenant_id, Evidence.score_item_id == item_id)
            .count())


def _category(card: ScoreCard, items: List[BizScoreItem]) -> str:
    name = card.name or ""
    if "技术" in name:
        return "technical"
    if "商务" in name:
        return "commercial"
    if "价格" in name:
        return "price"
    for it in items:
        if getattr(it, "category", None) in ("technical", "commercial", "price"):
            return it.category
    return "technical"


def overview(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    project = (db.query(BizProject)
               .filter(BizProject.id == pid, BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise LookupError("项目不存在或不属于当前租户")

    cards = _cards(db, tenant_id, pid)
    groups: Dict[str, List[Dict[str, Any]]] = {"technical": [], "commercial": [], "price": []}
    totals: Dict[str, float] = {"technical": 0.0, "commercial": 0.0, "price": 0.0}
    tasks = (db.query(WorkbenchTask)
             .filter(WorkbenchTask.tenant_id == tenant_id,
                     WorkbenchTask.biz_project_id == pid).all())
    task_by_item = {t.score_item_id: t for t in tasks if t.score_item_id}

    for card in cards:
        items = _items(db, tenant_id, card.id)
        cat = _category(card, items)
        for it in items:
            req = _requirement(db, tenant_id, it)
            t = task_by_item.get(it.id)
            groups[cat].append({
                "item_id": it.id,
                "card_id": card.id,
                "card_name": card.name,
                "name": it.name,
                "max_score": float(it.max_score or 0),
                "weight": float(it.weight or 0),
                "requirement": (req.content if req else "") or "",
                "requirement_name": (req.name if req else ""),
                "evidence_count": _evidence_count(db, tenant_id, it.id),
                "has_evidence": _evidence_count(db, tenant_id, it.id) > 0,
                "task_id": t.id if t else None,
                "task_status": t.status if t else None,
                "task_version": t.version if t else None,
            })
            totals[cat] = round(totals[cat] + float(it.max_score or 0), 2)

    chapters = (db.query(WorkbenchChapter)
                .filter(WorkbenchChapter.tenant_id == tenant_id,
                        WorkbenchChapter.biz_project_id == pid)
                .order_by(WorkbenchChapter.order_no, WorkbenchChapter.id).all())
    summary = (db.query(WorkbenchSummary)
               .filter(WorkbenchSummary.tenant_id == tenant_id,
                       WorkbenchSummary.biz_project_id == pid).first())
    return {
        "project": {"id": project.id, "code": project.code, "name": project.name},
        "totals": totals,
        "groups": groups,
        "chapters": [{"id": c.id, "name": c.name, "category": c.category,
                      "order_no": c.order_no, "status": c.status,
                      "objective": c.objective} for c in chapters],
        "summary": {"exists": summary is not None,
                    "updated_at": summary.updated_at if summary else None},
        "tasks": [{"id": t.id, "title": t.title, "status": t.status,
                   "version": t.version, "score_item_id": t.score_item_id,
                   "chapter_id": t.chapter_id} for t in tasks],
    }


# ---------------------------------------------------------------- 建设内容总结

def build_summary_text(db: Session, tenant_id: int, pid: int) -> str:
    project = (db.query(BizProject)
               .filter(BizProject.id == pid, BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise LookupError("项目不存在或不属于当前租户")
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id, Tender.biz_project_id == pid).first())
    reqs = (db.query(Requirement)
            .filter(Requirement.tenant_id == tenant_id,
                    Requirement.tender_id == (tender.id if tender else -1))
            .order_by(Requirement.id).all())

    lines: List[str] = ["一、项目基本信息"]
    lines.append(f"项目名称：{project.name}")
    lines.append(f"项目编号：{project.code or '待确认'}")
    lines.append(f"采购单位：{(tender.tenderer if tender and tender.tenderer else '待确认')}")
    lines.append(f"招标代理：{(tender.agency if tender and tender.agency else '待确认')}")
    lines.append(f"预算金额：{_money(tender.budget) if tender and tender.budget else '待确认'}")

    lines += ["", "二、建设目标"]
    lines.append(project.description.strip() if project.description
                 else "待确认：招标文件中未提取到明确的建设目标表述。")

    tech_items = [r for r in reqs if (r.category or "") == "technical"]
    lines += ["", "三、建设范围与主要设备"]
    if tech_items:
        for r in tech_items:
            qty = _qty_from(r.content)
            lines.append(f"- {r.name}{('（' + qty + '）') if qty else ''}")
    else:
        lines.append("待确认：未识别到设备/技术要求清单。")

    lines += ["", "四、核心技术要求"]
    if tech_items:
        for r in tech_items[:40]:
            body = _short(r.content, 200)
            lines.append(f"- {r.name}：{body or '待确认'}")
    else:
        lines.append("待确认：未识别到技术要求条目。")

    cards = _cards(db, tenant_id, pid)
    tech_card = next((c for c in cards if "技术" in (c.name or "")), None)
    lines += ["", "五、评分构成"]
    for card in cards:
        items = _items(db, tenant_id, card.id)
        if not items:
            continue
        total = round(sum(float(i.max_score or 0) for i in items), 2)
        lines.append(f"{card.name}：合计 {total} 分，共 {len(items)} 项")
        for it in items:
            lines.append(f"  - {it.name}（{float(it.max_score or 0)} 分）")
    if not cards:
        lines.append("待确认：尚未建评分卡。")

    lines += ["", "六、实施与验收要求"]
    lines.append("按招标文件技术规格书与评标办法执行；"
                 "本节具体条款待与招标原文核对后补充（待确认）。")
    lines += ["", "七、售后与运维要求"]
    after = [r for r in reqs if any(w in (r.name or "") for w in ("售后", "运维", "质保"))]
    if after:
        for r in after:
            lines.append(f"- {r.name}：{_short(r.content, 150) or '待确认'}")
    else:
        lines.append("待确认：未单独提取售后/运维条款。")

    return "\n".join(lines)


def _money(v: Any) -> str:
    try:
        return f"{float(v):,.2f} 元"
    except (TypeError, ValueError):
        return str(v)


def _short(text: Optional[str], n: int) -> str:
    t = re.sub(r"\s+", " ", (text or "")).strip()
    return t[:n]


def _qty_from(text: Optional[str]) -> str:
    m = re.search(r"\|\s*(\d{1,5})\s*\|", text or "")
    return f"{m.group(1)} 台/套" if m else ""


def summary_docx(db: Session, tenant_id: int, pid: int) -> bytes:
    """把建设内容总结导出为 DOCX（确定性：同文本同排版，逐字节可复现）。"""
    import io

    from docx import Document
    from docx.shared import Pt

    saved = get_summary(db, tenant_id, pid)
    text = (saved.get("content") or "").strip() or build_summary_text(db, tenant_id, pid)

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "微软雅黑"
    style.font.size = Pt(10.5)

    project = (db.query(BizProject)
               .filter(BizProject.id == pid, BizProject.tenant_id == tenant_id).first())
    doc.add_heading(f"{project.name if project else '项目'} — 建设内容总结", level=1)
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.match(r"^[一二三四五六七八九十]+、", s):
            doc.add_heading(s, level=2)
        else:
            doc.add_paragraph(s)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def task_docx(db: Session, tenant_id: int, task_id: int) -> bytes:
    """把某条编写任务的正文导出成 DOCX（草稿/审核稿均可）。"""
    import io

    from docx import Document
    from docx.shared import Pt

    t = (db.query(WorkbenchTask)
         .filter(WorkbenchTask.id == task_id,
                 WorkbenchTask.tenant_id == tenant_id).first())
    if t is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    doc = Document()
    doc.styles["Normal"].font.name = "微软雅黑"
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading(t.title, level=1)
    doc.add_paragraph(f"状态：{t.status} · 版本 v{t.version}")
    for line in (t.content or "").splitlines():
        s = line.strip()
        if not s:
            continue
        if re.match(r"^[一二三四五六七八九十]+、", s):
            doc.add_heading(s, level=2)
        else:
            doc.add_paragraph(s)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def get_summary(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    row = (db.query(WorkbenchSummary)
           .filter(WorkbenchSummary.tenant_id == tenant_id,
                   WorkbenchSummary.biz_project_id == pid).first())
    if row is None:
        return {"content": "", "source": None, "updated_at": None, "exists": False}
    return {"content": row.content or "", "source": row.source,
            "updated_at": row.updated_at, "exists": True}


def save_summary(db: Session, tenant_id: int, pid: int, content: str,
                 user, source: str = "manual") -> Dict[str, Any]:
    row = (db.query(WorkbenchSummary)
           .filter(WorkbenchSummary.tenant_id == tenant_id,
                   WorkbenchSummary.biz_project_id == pid).first())
    if row is None:
        row = WorkbenchSummary(tenant_id=tenant_id, biz_project_id=pid, content=content)
        db.add(row)
    else:
        row.content = content
    row.source = source
    row.updated_by = getattr(user, "username", "")
    row.updated_at = _now()
    db.commit()
    return {"content": row.content, "source": row.source, "updated_at": row.updated_at}


# ---------------------------------------------------------------- 标书框架

def _chapter_from_item(it: BizScoreItem, req: Optional[Requirement],
                       order_no: int, category: str) -> Dict[str, Any]:
    rule = (req.content if req else "") or ""
    return {
        "name": it.name,
        "order_no": order_no,
        "category": category,
        "objective": f"覆盖「{it.name}」全部评分要点，争取 {float(it.max_score or 0)} 分",
        "focus": _short(rule, 400) or "待与招标原文核对评分细则",
        "details": "结合本项目设备与实施范围逐条响应，避免空泛表述",
        "materials": "按招标要求提供对应证明材料（方案/证书/承诺函）",
    }


def generate_outline(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    existing = (db.query(WorkbenchChapter)
                .filter(WorkbenchChapter.tenant_id == tenant_id,
                        WorkbenchChapter.biz_project_id == pid).count())
    if existing:
        return list_outline(db, tenant_id, pid)

    cards = _cards(db, tenant_id, pid)
    if not cards:
        raise ValueError("项目尚未建立评分卡，无法生成标书框架")

    order = 0
    made = 0
    for card in cards:
        items = _items(db, tenant_id, card.id)
        cat = _category(card, items)
        if cat == "price":
            continue  # 价格只展示规则，本期不生成章节
        for it in items:
            name = it.name or ""
            if cat == "commercial" and not any(w in name for w in COMMERCIAL_SOLUTION_WORDS):
                continue  # 纯资质/业绩类走证明材料，不生成方案章节
            order += 1
            payload = _chapter_from_item(it, _requirement(db, tenant_id, it), order, cat)
            ch = WorkbenchChapter(tenant_id=tenant_id, biz_project_id=pid,
                                  created_at=_now(), **payload)
            db.add(ch)
            db.flush()
            db.add(WorkbenchChapterScore(tenant_id=tenant_id, chapter_id=ch.id,
                                         score_item_id=it.id))
            made += 1
    if made == 0:
        raise ValueError("没有可生成章节的评分项（均为证明材料类）")
    db.commit()
    return list_outline(db, tenant_id, pid)


def list_outline(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    chapters = (db.query(WorkbenchChapter)
                .filter(WorkbenchChapter.tenant_id == tenant_id,
                        WorkbenchChapter.biz_project_id == pid)
                .order_by(WorkbenchChapter.order_no, WorkbenchChapter.id).all())
    out = []
    for ch in chapters:
        links = (db.query(WorkbenchChapterScore)
                 .filter(WorkbenchChapterScore.tenant_id == tenant_id,
                         WorkbenchChapterScore.chapter_id == ch.id).all())
        ids = [l.score_item_id for l in links]
        items = (db.query(BizScoreItem)
                 .filter(BizScoreItem.tenant_id == tenant_id,
                         BizScoreItem.id.in_(ids)).all()) if ids else []
        out.append({
            "id": ch.id, "name": ch.name, "order_no": ch.order_no,
            "category": ch.category, "objective": ch.objective,
            "focus": ch.focus, "details": ch.details, "materials": ch.materials,
            "status": ch.status,
            "score_items": [{"id": i.id, "name": i.name,
                             "max_score": float(i.max_score or 0)} for i in items],
            "score_total": round(sum(float(i.max_score or 0) for i in items), 2),
        })
    return {"chapters": out, "count": len(out),
            "score_total": round(sum(c["score_total"] for c in out), 2)}


# ---------------------------------------------------------------- 编写任务

def create_task(db: Session, tenant_id: int, pid: int, *,
                score_item_id: Optional[int], chapter_id: Optional[int],
                title: Optional[str], user) -> Dict[str, Any]:
    if not score_item_id and not chapter_id:
        raise ValueError("必须指定评分项或章节")
    if score_item_id:
        item = (db.query(BizScoreItem)
                .filter(BizScoreItem.id == score_item_id,
                        BizScoreItem.tenant_id == tenant_id).first())
        if item is None:
            raise LookupError("评分项不存在或不属于当前租户")
        title = title or f"方案编写：{item.name}"
    dup = (db.query(WorkbenchTask)
           .filter(WorkbenchTask.tenant_id == tenant_id,
                   WorkbenchTask.biz_project_id == pid,
                   WorkbenchTask.score_item_id == (score_item_id or -1),
                   WorkbenchTask.chapter_id == (chapter_id or -1)).first())
    if dup is not None:
        return {"id": dup.id, "existing": True}

    t = WorkbenchTask(tenant_id=tenant_id, biz_project_id=pid,
                      score_item_id=score_item_id, chapter_id=chapter_id,
                      title=title or "方案编写", status="draft", version=1,
                      assignee=getattr(user, "username", ""),
                      created_at=_now(), updated_at=_now())
    db.add(t)
    db.commit()
    return {"id": t.id, "existing": False}


def list_tasks(db: Session, tenant_id: int, pid: int) -> List[Dict[str, Any]]:
    rows = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.tenant_id == tenant_id,
                    WorkbenchTask.biz_project_id == pid)
            .order_by(WorkbenchTask.id).all())
    return [{"id": t.id, "title": t.title, "status": t.status, "version": t.version,
             "content": t.content or "", "score_item_id": t.score_item_id,
             "chapter_id": t.chapter_id, "updated_at": t.updated_at,
             "review_note": t.review_note} for t in rows]


ALLOWED_STATUS = ("draft", "pending_review", "approved", "rejected")


def update_task(db: Session, tenant_id: int, task_id: int, *,
                content: Optional[str] = None, status: Optional[str] = None,
                assignee: Optional[str] = None, review_note: Optional[str] = None,
                user) -> Dict[str, Any]:
    t = (db.query(WorkbenchTask)
         .filter(WorkbenchTask.id == task_id,
                 WorkbenchTask.tenant_id == tenant_id).first())
    if t is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    if status and status not in ALLOWED_STATUS:
        raise ValueError(f"非法状态：{status}")
    changed = False
    if content is not None and content != (t.content or ""):
        t.content = content
        changed = True
    if status and status != t.status:
        if status == "pending_review":
            # 服务端质量闸门：低分且无放行则拒绝，前端无法绕过
            import quality_analysis as qa

            gate = qa.submit_gate(db, tenant_id, task_id)
            if gate["blocked"]:
                raise ValueError(gate["message"] +
                                 "（放行需具备审核权限并填写理由）")
        t.status = status
        changed = True
    if changed:
        # 正文或状态任一变更都推进版本号，版本快照才可对齐
        t.version = int(t.version or 1) + 1
    if assignee is not None:
        t.assignee = assignee
    if review_note is not None:
        t.review_note = review_note
    if changed:
        t.updated_at = _now()
        db.add(WorkbenchTaskVersion(tenant_id=tenant_id, task_id=t.id,
                                    version=t.version, content=t.content,
                                    status=t.status,
                                    saved_by=getattr(user, "username", ""),
                                    saved_at=_now()))
        db.commit()
    if changed:
        # 每次正文/状态变更都留一条质量快照：版本与分数绑定，不继承旧版本
        try:
            import quality_analysis as qa

            qa.evaluate_task(db, tenant_id, task_id, persist=True, user=user)
        except Exception:  # noqa: BLE001
            pass

    return {"id": t.id, "status": t.status, "version": t.version,
            "updated_at": t.updated_at}


def line_diff(old: str, new: str, context: int = 2) -> Dict[str, Any]:
    """行级 diff（统一格式），返回带类型的行与增删统计。"""
    import difflib

    a = (old or "").splitlines()
    b = (new or "").splitlines()
    out: List[Dict[str, Any]] = []
    added = removed = 0
    for line in difflib.unified_diff(a, b, lineterm="", n=context):
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("@@"):
            out.append({"type": "hunk", "text": line})
            continue
        if line.startswith("+"):
            added += 1
            out.append({"type": "add", "text": line[1:]})
        elif line.startswith("-"):
            removed += 1
            out.append({"type": "del", "text": line[1:]})
        else:
            out.append({"type": "same", "text": line[1:] if line.startswith(" ") else line})
    return {"lines": out, "added": added, "removed": removed,
            "old_lines": len(a), "new_lines": len(b),
            "changed": added > 0 or removed > 0}


def task_diff(db: Session, tenant_id: int, task_id: int, *,
              from_version: Optional[int] = None,
              to_version: Optional[int] = None) -> Dict[str, Any]:
    """对比两个版本；默认取「最新版本」与「上一版本」。"""
    t = (db.query(WorkbenchTask)
         .filter(WorkbenchTask.id == task_id,
                 WorkbenchTask.tenant_id == tenant_id).first())
    if t is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    versions = (db.query(WorkbenchTaskVersion)
                .filter(WorkbenchTaskVersion.tenant_id == tenant_id,
                        WorkbenchTaskVersion.task_id == task_id)
                .order_by(WorkbenchTaskVersion.version).all())
    if not versions:
        return {"from": None, "to": None, "lines": [], "added": 0, "removed": 0,
                "changed": False, "note": "该任务还没有版本记录"}
    to_v = to_version if to_version is not None else versions[-1].version
    from_v = from_version
    if from_v is None:
        older = [v for v in versions if v.version < to_v]
        from_v = older[-1].version if older else to_v
    old = next((v.content for v in versions if v.version == from_v), "")
    new = next((v.content for v in versions if v.version == to_v), "")
    result = line_diff(old or "", new or "")
    result.update({"from": from_v, "to": to_v,
                   "from_status": next((v.status for v in versions if v.version == from_v), None),
                   "to_status": next((v.status for v in versions if v.version == to_v), None)})
    return result


def task_versions(db: Session, tenant_id: int, task_id: int) -> List[Dict[str, Any]]:
    rows = (db.query(WorkbenchTaskVersion)
            .filter(WorkbenchTaskVersion.tenant_id == tenant_id,
                    WorkbenchTaskVersion.task_id == task_id)
            .order_by(WorkbenchTaskVersion.version.desc()).all())
    return [{"version": r.version, "status": r.status, "saved_by": r.saved_by,
             "saved_at": r.saved_at, "chars": len(r.content or "")} for r in rows]


def progress(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    data = overview(db, tenant_id, pid)
    counts = {"draft": 0, "pending_review": 0, "approved": 0, "rejected": 0, "none": 0}
    covered = 0.0
    for cat in ("technical", "commercial"):
        for it in data["groups"][cat]:
            st = it["task_status"] or "none"
            counts[st] = counts.get(st, 0) + 1
            if st == "approved":
                covered = round(covered + it["max_score"], 2)
    total = round(data["totals"]["technical"] + data["totals"]["commercial"], 2)
    return {"counts": counts, "approved_score": covered, "solution_total": total,
            "coverage": round(covered / total * 100, 1) if total else 0.0}
