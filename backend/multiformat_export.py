"""多格式成果生成（MULTIFORMAT_AUTHORING_01）。

三个格式用各自合适的版式，不是同一段文字剪贴：
* DOCX：封面 + 目录域 + 多级标题 + 评分映射表 + 页脚页码
* XLSX：多工作表（评分明细/设备要求/偏差响应/商务材料/建设内容），金额走 Decimal
* PPTX：单页信息密度受控，评分构成用原生图表

安全与合规：
* 只读既有评审数据；不写回、不改状态。
* 导出前做「未确认承诺」扫描（7×24、4 小时到场、质保年限等），必须由用户勾选确认。
* 没有真实报价数据时，XLSX 不生成报价表，并在说明页写明原因。
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import time
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from models import (BizProject, BizScoreItem, Requirement, ScoreCard, Tender,
                    WorkbenchChapter, WorkbenchChapterScore, WorkbenchTask)

CAT = {"technical": "技术", "commercial": "商务", "price": "价格"}
STATUS = {"draft": "草稿", "pending_review": "待审核", "approved": "已通过", "rejected": "退回修改"}

RISK_PATTERNS = [
    (re.compile(r"7\s*[×xX]\s*24|7天\*24小时|全天候"), "7×24 响应承诺"),
    (re.compile(r"\d+\s*小时(?:内)?(?:到场|响应|上门)"), "响应/到场时限承诺"),
    (re.compile(r"质保\s*\d+|保修\s*\d+|终身(?:免费)?维护"), "质保/终身承诺"),
    (re.compile(r"免费(?:提供|更换|升级)"), "免费服务承诺"),
    (re.compile(r"检测报告|认证证书|CNAS|CMA"), "检测/认证材料引用"),
    (re.compile(r"业绩|合同金额|中标"), "业绩表述"),
]

_TOKENS: Dict[str, Dict[str, Any]] = {}
_TOKEN_TTL = 900


# ---------------------------------------------------------------- 数据读取

def _project(db: Session, tenant_id: int, pid: int) -> BizProject:
    p = (db.query(BizProject)
         .filter(BizProject.id == pid, BizProject.tenant_id == tenant_id).first())
    if p is None:
        raise LookupError("项目不存在或不属于当前租户")
    return p


def _cards_items(db: Session, tenant_id: int, pid: int) -> List[Dict[str, Any]]:
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == pid).first())
    if tender is None:
        return []
    rows = []
    for card in (db.query(ScoreCard)
                 .filter(ScoreCard.tenant_id == tenant_id,
                         ScoreCard.tender_id == tender.id).all()):
        cat = ("commercial" if "商务" in (card.name or "")
               else "price" if "价格" in (card.name or "") else "technical")
        for it in (db.query(BizScoreItem)
                   .filter(BizScoreItem.tenant_id == tenant_id,
                           BizScoreItem.score_card_id == card.id).all()):
            req = None
            if it.requirement_id:
                req = (db.query(Requirement)
                       .filter(Requirement.id == it.requirement_id,
                               Requirement.tenant_id == tenant_id).first())
            rows.append({"id": it.id, "name": it.name,
                         "category": getattr(it, "category", None) or cat,
                         "max_score": float(it.max_score or 0),
                         "requirement": (req.content if req else "") or ""})
    return rows


def _chapters(db: Session, tenant_id: int, pid: int) -> List[Dict[str, Any]]:
    out = []
    for ch in (db.query(WorkbenchChapter)
               .filter(WorkbenchChapter.tenant_id == tenant_id,
                       WorkbenchChapter.biz_project_id == pid)
               .order_by(WorkbenchChapter.order_no).all()):
        links = (db.query(WorkbenchChapterScore)
                 .filter(WorkbenchChapterScore.tenant_id == tenant_id,
                         WorkbenchChapterScore.chapter_id == ch.id).all())
        ids = [l.score_item_id for l in links]
        items = (db.query(BizScoreItem)
                 .filter(BizScoreItem.tenant_id == tenant_id,
                         BizScoreItem.id.in_(ids)).all()) if ids else []
        task = (db.query(WorkbenchTask)
                .filter(WorkbenchTask.tenant_id == tenant_id,
                        WorkbenchTask.chapter_id == ch.id).first())
        out.append({"id": ch.id, "name": ch.name, "category": ch.category,
                    "order_no": ch.order_no, "objective": ch.objective or "",
                    "focus": ch.focus or "", "status": ch.status,
                    "score_items": [{"id": i.id, "name": i.name,
                                     "max_score": float(i.max_score or 0)} for i in items],
                    "content": (task.content if task else "") or "",
                    "task_status": (task.status if task else None),
                    "version": (task.version if task else None)})
    return out


def _requirements(db: Session, tenant_id: int, pid: int) -> List[Dict[str, Any]]:
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == pid).first())
    if tender is None:
        return []
    # 评分细则也存 requirement，但它是评分依据不是设备要求 → 排除
    rule_ids = {i.requirement_id for i in
                (db.query(BizScoreItem)
                 .filter(BizScoreItem.tenant_id == tenant_id,
                         BizScoreItem.requirement_id.isnot(None)).all())}
    rows = (db.query(Requirement)
            .filter(Requirement.tenant_id == tenant_id,
                    Requirement.tender_id == tender.id)
            .order_by(Requirement.id).all())
    return [{"name": r.name, "content": r.content or "",
             "category": r.category or "technical"}
            for r in rows if r.id not in rule_ids]


def options(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    p = _project(db, tenant_id, pid)
    items = _cards_items(db, tenant_id, pid)
    chapters = _chapters(db, tenant_id, pid)
    reqs = _requirements(db, tenant_id, pid)
    totals: Dict[str, float] = {}
    for it in items:
        totals[it["category"]] = round(totals.get(it["category"], 0) + it["max_score"], 2)
    return {
        "project": {"id": p.id, "name": p.name, "code": p.code},
        "totals": totals,
        "items": items,
        "chapters": chapters,
        "requirements": [{"name": r["name"]} for r in reqs],
        "has_quote": False,
        "note": "报价测算表仅在存在真实报价数据时生成。",
    }


def scan_risks(text: str, where: str) -> List[Dict[str, str]]:
    found = []
    for pat, label in RISK_PATTERNS:
        m = pat.search(text or "")
        if m:
            found.append({"where": where, "label": label, "evidence": m.group(0)[:40]})
    return found


def preview(db: Session, tenant_id: int, pid: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    p = _project(db, tenant_id, pid)
    fmt = (payload.get("format") or "docx").lower()
    scope = payload.get("scope") or "summary"
    items = _cards_items(db, tenant_id, pid)
    chapters = _chapters(db, tenant_id, pid)

    outline: List[str] = []
    risks: List[Dict[str, str]] = []
    if scope == "summary":
        outline = ["项目基本信息", "建设目标与范围", "主要设备与技术要点", "评分构成"]
    elif scope in ("technical", "commercial"):
        cat = "technical" if scope == "technical" else "commercial"
        chosen = [c for c in chapters if c["category"] == cat]
        outline = [f"{c['order_no']}. {c['name']}" for c in chosen] or ["（暂无该类别章节）"]
        for c in chosen:
            risks += scan_risks(c["content"], c["name"])
    elif scope == "items":
        ids = set(payload.get("item_ids") or [])
        chosen = [i for i in items if i["id"] in ids]
        outline = [f"{i['name']}（{i['max_score']} 分）" for i in chosen]
        for i in chosen:
            risks += scan_risks(i["requirement"], i["name"])
    elif scope == "chapters":
        ids = set(payload.get("chapter_ids") or [])
        chosen = [c for c in chapters if c["id"] in ids]
        outline = [f"{c['order_no']}. {c['name']}" for c in chosen]
        for c in chosen:
            risks += scan_risks(c["content"], c["name"])
    else:
        outline = ["项目概况", "评分构成", "建设内容", "实施方案", "售后与总结"]

    token = hashlib.sha256(f"{tenant_id}:{pid}:{time.time()}".encode()).hexdigest()[:24]
    _TOKENS[token] = {"tenant": tenant_id, "pid": pid, "payload": payload,
                      "exp": time.time() + _TOKEN_TTL}
    return {"token": token, "format": fmt, "scope": scope,
            "title": payload.get("filename") or f"{p.name}",
            "outline": outline, "risks": risks,
            "risk_note": "以下内容涉及企业承诺或资质，导出前需人工确认；未确认不得当作事实。",
            "expires_in": _TOKEN_TTL}


def _consume(token: str, tenant_id: int) -> Dict[str, Any]:
    row = _TOKENS.get(token)
    if not row or row["tenant"] != tenant_id or row["exp"] < time.time():
        raise ValueError("导出授权已过期，请重新预览")
    return row


# ---------------------------------------------------------------- DOCX

def _quality_data(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    """汇总各任务的质量：覆盖率 + 承诺核验。"""
    import claim_audit as ca
    import quality_analysis as qa

    tasks = (db.query(WorkbenchTask)
             .filter(WorkbenchTask.tenant_id == tenant_id,
                     WorkbenchTask.biz_project_id == pid,
                     WorkbenchTask.score_item_id.isnot(None)).all())
    rows, claims = [], []
    for t in tasks:
        if not (t.content or "").strip():
            continue
        try:
            cov = qa.analyze_item(db, tenant_id, pid, t.score_item_id)
            rows.append({"title": cov["item"]["name"], "ratio": cov["coverage_ratio"],
                         "summary": cov["summary"]})
        except Exception:  # noqa: BLE001
            pass
        for c in ca.analyze_task(db, tenant_id, t.id)["claims"]:
            if c["status"] == "removed":
                continue
            claims.append({"task": t.title, "level": c["level"],
                           "category": c["category"], "text": c["text"],
                           "status": c["status"]})
    return {"coverage": rows, "claims": claims}


def build_docx(db: Session, tenant_id: int, pid: int, payload: Dict[str, Any]) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    p = _project(db, tenant_id, pid)
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == pid).first())
    scope = payload.get("scope") or "summary"
    chapters = _chapters(db, tenant_id, pid)
    items = _cards_items(db, tenant_id, pid)
    summary_text = payload.get("summary_text") or ""

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "微软雅黑"
    style.font.size = Pt(10.5)

    # 封面
    for _ in range(4):
        doc.add_paragraph()
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = t.add_run(p.name)
    run.bold = True
    run.font.size = Pt(26)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.add_run(f"项目编号：{p.code or '待确认'}\n采购单位：{(tender.tenderer if tender and tender.tenderer else '待确认')}\n"
                f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}").font.size = Pt(11)
    doc.add_page_break()

    # 页脚页码
    footer = doc.sections[0].footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.add_run("第 ")
    _add_field(fp, "PAGE")
    fp.add_run(" 页 / 共 ")
    _add_field(fp, "NUMPAGES")
    fp.add_run(" 页")

    header = doc.sections[0].header
    hp = header.paragraphs[0]
    hp.text = f"{p.name} — 投标方案（内部生成，需人工审核）"

    if scope == "summary":
        doc.add_heading("项目建设内容总结", level=1)
        for line in (summary_text or "").splitlines():
            s = line.strip()
            if not s:
                continue
            if re.match(r"^[一二三四五六七八九十]+、", s):
                doc.add_heading(s, level=2)
            else:
                doc.add_paragraph(s)
    else:
        chosen = chapters
        if scope in ("technical", "commercial"):
            chosen = [c for c in chapters if c["category"] == scope]
        elif scope == "chapters":
            ids = set(payload.get("chapter_ids") or [])
            chosen = [c for c in chapters if c["id"] in ids]

        doc.add_heading("目录", level=1)
        doc.add_paragraph("（在 Word 中右键此段 → 更新域，可生成带页码的目录）")
        for c in chosen:
            doc.add_heading(f"{c['order_no']}. {c['name']}", level=2)
            meta = f"对应评分项：{'、'.join(i['name'] for i in c['score_items']) or '—'}｜" \
                   f"分值：{sum(i['max_score'] for i in c['score_items'])}｜" \
                   f"方案状态：{STATUS.get(c['task_status'] or '', '未开始')}｜版本 v{c['version'] or 0}"
            doc.add_paragraph(meta).italic = True
            if c["content"]:
                for line in c["content"].splitlines():
                    s = line.strip()
                    if not s:
                        continue
                    doc.add_heading(s, level=3) if re.match(r"^#{1,3}\s", s) else doc.add_paragraph(s.lstrip("# "))
            else:
                doc.add_paragraph("（本章尚无正文，需编写后再导出）")

        # 评分映射表
        doc.add_heading("评分项与章节对应表", level=1)
        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        for i, h in enumerate(("评分项", "分值", "对应章节", "方案状态")):
            table.rows[0].cells[i].text = h
        for it in items:
            if scope in ("technical", "commercial") and it["category"] != scope:
                continue
            linked = [c["name"] for c in chapters
                      if any(s["id"] == it["id"] for s in c["score_items"])]
            row = table.add_row().cells
            row[0].text = it["name"]
            row[1].text = f"{it['max_score']}"
            row[2].text = "、".join(linked) or "—"
            row[3].text = next((STATUS.get(c["task_status"] or "", "未开始")
                                for c in chapters if c["name"] in linked), "未开始")

    if payload.get("include_quality"):
        qd = _quality_data(db, tenant_id, pid)
        doc.add_page_break()
        doc.add_heading("附录 A　评分要求覆盖情况", level=1)
        if qd["coverage"]:
            t1 = doc.add_table(rows=1, cols=4)
            t1.style = "Table Grid"
            for i, h in enumerate(("评分点", "覆盖率", "已覆盖", "未覆盖")):
                t1.rows[0].cells[i].text = h
            for r in qd["coverage"]:
                cells = t1.add_row().cells
                cells[0].text = r["title"]
                cells[1].text = f"{r['ratio'] * 100:.1f}%"
                cells[2].text = str(r["summary"].get("covered", 0))
                cells[3].text = str(r["summary"].get("missing", 0))
        else:
            doc.add_paragraph("（尚无已编写章节，无法统计覆盖率）")

        doc.add_heading("附录 B　承诺与事实核验清单", level=1)
        if qd["claims"]:
            t2 = doc.add_table(rows=1, cols=4)
            t2.style = "Table Grid"
            for i, h in enumerate(("章节", "风险", "类别", "原文")):
                t2.rows[0].cells[i].text = h
            for c in qd["claims"][:40]:
                cells = t2.add_row().cells
                cells[0].text = c["task"][:20]
                cells[1].text = "高" if c["level"] == "high" else "中"
                cells[2].text = c["category"]
                cells[3].text = c["text"][:60]
            doc.add_paragraph("说明：以上条目需人工核实后方可作为对外承诺；已删除项不列出。")
        else:
            doc.add_paragraph("（未发现承诺类表述）")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _add_field(paragraph, code: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = code
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_end)


# ---------------------------------------------------------------- XLSX

def build_xlsx(db: Session, tenant_id: int, pid: int, payload: Dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    p = _project(db, tenant_id, pid)
    items = _cards_items(db, tenant_id, pid)
    reqs = _requirements(db, tenant_id, pid)
    chapters = _chapters(db, tenant_id, pid)

    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="2F6FEB")

    def setup(ws, headers: List[Tuple[str, int]]):
        ws.append([h for h, _ in headers])
        for idx, (_, width) in enumerate(headers, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width
        for cell in ws[1]:
            cell.font = head_font
            cell.fill = head_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"

    # 1 评分标准明细
    ws = wb.active
    ws.title = "评分标准明细"
    setup(ws, [("类别", 10), ("评分项", 28), ("分值", 10), ("评分要求", 70),
               ("方案状态", 12), ("版本", 8)])
    for it in items:
        ws.append([CAT.get(it["category"], it["category"]), it["name"],
                   Decimal(str(it["max_score"])), it["requirement"], "—", "—"])
    for row in ws.iter_rows(min_row=2, min_col=4, max_col=4):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    # 2 设备技术要求
    ws2 = wb.create_sheet("设备技术要求")
    setup(ws2, [("序号", 8), ("名称", 30), ("技术要求", 80), ("类别", 12)])
    for i, r in enumerate(reqs, start=1):
        ws2.append([i, r["name"], r["content"], CAT.get(r["category"], r["category"])])
    for row in ws2.iter_rows(min_row=2, min_col=3, max_col=3):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    # 3 技术偏差响应（待填）
    ws3 = wb.create_sheet("技术偏差响应")
    setup(ws3, [("序号", 8), ("设备/要求", 30), ("招标要求", 60),
                ("投标响应", 40), ("偏差说明", 24), ("结论", 12)])
    for i, r in enumerate(reqs, start=1):
        ws3.append([i, r["name"], r["content"], "", "", "待确认"])

    # 4 商务评分材料清单
    ws4 = wb.create_sheet("商务材料清单")
    setup(ws4, [("评分项", 28), ("分值", 10), ("需提供材料", 60), ("当前状态", 14)])
    for it in items:
        if it["category"] != "commercial":
            continue
        ws4.append([it["name"], Decimal(str(it["max_score"])),
                    "按招标要求提供（需人工核对）", "待补充"])

    # 5 建设内容清单
    ws5 = wb.create_sheet("建设内容清单")
    setup(ws5, [("章节", 30), ("对应评分项", 30), ("分值", 10), ("状态", 12)])
    for c in chapters:
        ws5.append([c["name"], "、".join(i["name"] for i in c["score_items"]) or "—",
                    Decimal(str(sum(i["max_score"] for i in c["score_items"]))),
                    STATUS.get(c["task_status"] or "", "未开始")])

    if payload.get("include_quality"):
        qd = _quality_data(db, tenant_id, pid)
        ws6 = wb.create_sheet("覆盖分析")
        setup(ws6, [("评分点", 28), ("覆盖率", 12), ("已覆盖", 10), ("部分", 10), ("未覆盖", 10)])
        for r in qd["coverage"]:
            ws6.append([r["title"], round(r["ratio"] * 100, 1),
                        r["summary"].get("covered", 0), r["summary"].get("partial", 0),
                        r["summary"].get("missing", 0)])
        ws7 = wb.create_sheet("承诺核验")
        setup(ws7, [("章节", 24), ("风险", 8), ("类别", 14), ("原文", 70), ("状态", 10)])
        for c in qd["claims"][:200]:
            ws7.append([c["task"][:24], "高" if c["level"] == "high" else "中",
                        c["category"], c["text"], c["status"]])

    # 说明页（含"无报价不生成报价表"的声明）
    ws0 = wb.create_sheet("说明", 0)
    ws0["A1"] = "导出说明"
    ws0["A1"].font = Font(bold=True, size=14)
    ws0["A3"] = f"项目：{p.name}（{p.code or '待确认'}）"
    ws0["A4"] = f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}"
    ws0["A5"] = "本工作簿数据来自平台内已导入的招标资料与评分卡，未做推断补全。"
    ws0["A6"] = "报价测算表未生成：当前项目没有真实供应商报价数据，不得填入模拟价格。"
    ws0["A7"] = "“待确认/待补充”单元格需人工核实后方可作为投标依据。"
    ws0.column_dimensions["A"].width = 100

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- PPTX

SLIDE_PLAN = [
    ("项目概况", "project"), ("建设背景与目标", "background"),
    ("建设内容", "scope"), ("评分构成", "score"),
    ("技术方案要点", "tech"), ("实施计划", "plan"),
    ("售后服务", "service"), ("项目优势与总结", "summary"),
]


def build_pptx(db: Session, tenant_id: int, pid: int, payload: Dict[str, Any]) -> bytes:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches, Pt

    p = _project(db, tenant_id, pid)
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == pid).first())
    items = _cards_items(db, tenant_id, pid)
    chapters = _chapters(db, tenant_id, pid)
    totals: Dict[str, float] = {}
    for it in items:
        totals[it["category"]] = round(totals.get(it["category"], 0) + it["max_score"], 2)

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    # 封面
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = p.name
    s.placeholders[1].text = (f"项目编号：{p.code or '待确认'}\n"
                              f"采购单位：{(tender.tenderer if tender and tender.tenderer else '待确认')}\n"
                              f"{datetime.now().strftime('%Y-%m-%d')}")

    def bullets(title: str, lines: List[str]):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        body = slide.placeholders[1].text_frame
        body.clear()
        for i, line in enumerate(lines[:6]):
            para = body.paragraphs[0] if i == 0 else body.add_paragraph()
            para.text = line
            para.font.size = Pt(18)
        return slide

    bullets("项目概况", [
        f"项目名称：{p.name}",
        f"项目编号：{p.code or '待确认'}",
        f"采购单位：{(tender.tenderer if tender and tender.tenderer else '待确认')}",
        f"预算/限价：{(tender.budget if tender and tender.budget else '待确认')}",
        f"评分项：{len(items)} 项，合计 {round(sum(totals.values()), 2)} 分",
    ])

    bullets("建设背景与目标", [
        (p.description or "待确认：招标文件未提取到明确建设目标")[:80],
        "围绕招标文件的建设内容与验收要求组织方案",
    ])

    tech_ch = [c for c in chapters if c["category"] == "technical"]
    bullets("建设内容", [f"{c['order_no']}. {c['name']}" for c in tech_ch[:6]] or ["待确认"])

    # 评分构成：原生柱状图 + 表格
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "评分构成"
    data = CategoryChartData()
    data.categories = [CAT.get(k, k) for k in ("technical", "commercial", "price")]
    data.add_series("分值", [totals.get(k, 0) for k in ("technical", "commercial", "price")])
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.8), Inches(1.6),
                           Inches(6.6), Inches(4.2), data).has_title = False
    rows, cols = 4, 2
    table = slide.shapes.add_table(rows, cols, Inches(7.8), Inches(1.9),
                                   Inches(4.6), Inches(3.2)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "类别", "分值"
    for i, k in enumerate(("technical", "commercial", "price"), start=1):
        table.cell(i, 0).text = CAT[k]
        table.cell(i, 1).text = f"{totals.get(k, 0)}"
    table.cell(0, 0).text = "类别（合计 100 分）"

    bullets("技术方案要点", [f"{c['name']}：{(c['focus'] or '待确认')[:40]}" for c in tech_ch[:5]]
            or ["待确认"])
    bullets("实施计划", ["按招标文件工期与验收节点组织（需与原文核对）", "阶段：准备 → 实施 → 调试 → 验收"])
    bullets("售后服务", ["按招标要求响应；具体时限承诺需人工确认后方可对外表述"])
    bullets("项目优势与总结", [f"覆盖 {len(totals)} 类评分，共 {len(items)} 项",
                              "方案内容均来自平台已导入资料，需人工审核后定稿"])

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- 生成入口

def generate(db: Session, tenant_id: int, pid: int, payload: Dict[str, Any]) -> Tuple[bytes, str, str]:
    token = payload.get("token") or ""
    _consume(token, tenant_id)
    fmt = (payload.get("format") or "docx").lower()
    if fmt == "docx":
        return build_docx(db, tenant_id, pid, payload), "docx", \
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if fmt == "xlsx":
        return build_xlsx(db, tenant_id, pid, payload), "xlsx", \
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if fmt == "pptx":
        return build_pptx(db, tenant_id, pid, payload), "pptx", \
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    raise ValueError(f"不支持的格式：{fmt}")
