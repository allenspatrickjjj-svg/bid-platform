"""历史方案模板库与 AI 编写任务包（AI_TEMPLATE_WORKSPACE_01）。

复用：docparse 提取文本、`wb_tasks` 承载草稿与版本、BID_DATA_ROOT 存原件（templates/<tenant>/）。
不新建方案编辑器，也不新建 AI Provider 配置。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from config import get_settings
from docparse import extract_text
from models import (BizProject, BizScoreItem, DocTemplate, DocTemplateMerge,
                    DocTemplateSection,
                    Requirement, ScoreCard, Tender, WorkbenchTask,
                    WorkbenchTaskVersion)

MAX_TEXT = 200_000
UPLOAD_CAP = 25 * 1024 * 1024

KINDS = {
    "technical": "技术方案",
    "after_sales": "售后服务",
    "implementation": "项目实施",
    "schedule": "项目进度",
    "training": "培训方案",
    "quality": "质量保障",
    "emergency": "应急预案",
    "commercial": "商务响应",
    "other": "其他",
}

# 章节标题：第X章 / 一、 / 1. / 1.1 / （一）
_HEAD = re.compile(
    r"^\s*(?:第[一二三四五六七八九十]+[章节部分]|[一二三四五六七八九十]+、|"
    r"（[一二三四五六七八九十]+）|\d{1,2}(?:\.\d{1,2}){0,3}[、.\s])\s*\S")

# 旧项目专有信息：出现即标记为不可直接复制
_SPECIFIC = re.compile(
    r"(合同编号|项目编号|甲方[:：]|客户名称|中标金额|设备型号|序列号|"
    r"联系人[:：]|联系电话|响应时限\s*\d+\s*小时|我公司于\s*\d{4})")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _root() -> str:
    """业务文件根：模板原件落在 <root>/templates/<tenant>/。

    与制品目录 BID_ARTIFACT_ROOT 分离（见 config.bid_data_root 注释）：
    模板树与制品树的层级约定不同，共用一个变量会导致其中一侧错位。

    解析统一走 `config.get_settings()`（OS env > backend/.env > 字段默认），
    不再各自读裸环境变量：否则 `.env` 只对一半模块生效，部署形态一变
    就会出现「配置里是 A、实际写到 B」的静默错位。
    """
    return get_settings().bid_data_root


def _store(tenant_id: int, sha: str, filename: str, data: bytes) -> str:
    try:
        rel = os.path.join("templates", str(tenant_id), f"{sha[:16]}_{os.path.basename(filename)}")
        path = os.path.join(_root(), rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            with open(path, "wb") as fh:
                fh.write(data)
        return rel
    except OSError:
        return ""


def split_sections(text: str) -> List[Dict[str, Any]]:
    """按标题切章节；没有标题的整篇作为一节。"""
    lines = (text or "").splitlines()
    sections: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    for raw in lines:
        line = raw.rstrip()
        if not line.strip():
            if cur is not None:
                cur["body"].append("")
            continue
        stripped = line.strip()
        if (stripped and len(stripped) <= 40 and "|" not in stripped
                and _HEAD.match(stripped) and not re.search(r"[。；]$", stripped)):
            if cur is not None:
                sections.append(cur)
            depth = 1
            s = stripped
            if re.match(r"^\d{1,2}\.\d", s):
                depth = 2
            elif re.match(r"^\d{1,2}\.\d{1,2}\.\d", s):
                depth = 3
            cur = {"level": depth, "title": s[:120], "body": []}
        else:
            if cur is None:
                cur = {"level": 1, "title": "（正文）", "body": []}
            cur["body"].append(line.strip())
    if cur is not None:
        sections.append(cur)
    out = []
    for i, sec in enumerate(sections, start=1):
        body = "\n".join(sec["body"]).strip()
        if not sec["title"] and not body:
            continue
        out.append({
            "level": sec["level"], "order_no": i, "title": sec["title"],
            "body": body[:8000],
            "kind": "heading" if sec["title"] != "（正文）" else "body",
            "generic": 0 if _SPECIFIC.search(body) else 1,
        })
    return out


# ---------------------------------------------------------------- 结构化解析

def _docx_blocks(data: bytes) -> List[Dict[str, Any]]:
    """按文档顺序取段落与表格；表格保留矩阵结构，不拍平。"""
    import io

    import docx as _docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = _docx.Document(io.BytesIO(data))
    out: List[Dict[str, Any]] = []
    order = 0
    body = doc.element.body
    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            para = Paragraph(child, doc)
            text = (para.text or "").strip()
            if not text:
                continue
            style = (para.style.name or "").lower()
            level = 0
            if style.startswith("heading"):
                digits = re.findall(r"\d+", style)
                level = int(digits[0]) if digits else 1
            elif _HEAD.match(text) and len(text) <= 40:
                level = 2 if re.match(r"^\d{1,2}\.\d", text) else 1
            order += 1
            out.append({"kind": "heading" if level else "body", "level": max(level, 1),
                        "order_no": order, "title": text[:120] if level else "（正文）",
                        "body": "" if level else text[:4000], "generic": 1})
        elif tag == "tbl":
            table = Table(child, doc)
            rows = []
            for r in table.rows[:30]:
                rows.append([c.text.strip().replace("\n", " ")[:60] for c in r.cells][:10])
            order += 1
            out.append({"kind": "table", "level": 2, "order_no": order,
                        "title": f"表格（{len(table.rows)}行×{len(table.columns)}列）",
                        "body": "", "generic": 1,
                        "meta_json": json.dumps({"rows": len(table.rows),
                                                 "cols": len(table.columns),
                                                 "matrix": rows}, ensure_ascii=False)})
    return out


def _xlsx_blocks(data: bytes) -> List[Dict[str, Any]]:
    """每个工作表一节，保留表头、行列数与合并单元格。"""
    import io

    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=False, data_only=True)
    out: List[Dict[str, Any]] = []
    for idx, ws in enumerate(wb.worksheets, start=1):
        header = []
        for row in ws.iter_rows(min_row=1, max_row=1, max_col=min(ws.max_column or 1, 12),
                                values_only=True):
            header = [str(c).strip() for c in row if c is not None]
        sample = []
        for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 15),
                                max_col=min(ws.max_column or 1, 10), values_only=True):
            sample.append(["" if c is None else str(c)[:40] for c in row])
        merged = [str(r) for r in list(getattr(ws, "merged_cells", []).ranges)[:10]] \
            if hasattr(ws, "merged_cells") else []
        out.append({"kind": "sheet", "level": 2, "order_no": idx,
                    "title": f"工作表：{ws.title}",
                    "body": " | ".join(header),
                    "generic": 0 if _SPECIFIC.search(" ".join(header)) else 1,
                    "meta_json": json.dumps({"sheet": ws.title,
                                             "rows": ws.max_row, "cols": ws.max_column,
                                             "header": header, "merged": merged,
                                             "sample": sample}, ensure_ascii=False)})
    return out


def _pdf_blocks(data: bytes) -> List[Dict[str, Any]]:
    """PDF：文字段落 + 表格结构化，并合并跨页续表。

    合并判定（满足任一即认为续表）：
    * 相邻页、列数一致；
    * 下一页首行与上一页表头相同（重复表头）→ 该行丢弃；
    * 或上一页表格底边落在页面下部 25% 且下一页首行首格不是表头样式。
    """
    import io

    import pdfplumber

    texts: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            found = page.find_tables() or []
            boxes = [t.bbox for t in found]

            def _inside(x, y, _boxes=boxes):
                return any(bx0 <= x <= bx1 and by0 <= y <= by1
                           for bx0, by0, bx1, by1 in _boxes)

            words = page.extract_words() or []
            lines: Dict[int, List[str]] = {}
            for w in words:
                cx = (w["x0"] + w["x1"]) / 2
                cy = (w["top"] + w["bottom"]) / 2
                if _inside(cx, cy):
                    continue
                lines.setdefault(int(round(w["top"])), []).append(w["text"])
            text = "\n".join(" ".join(v) for _, v in sorted(lines.items()))

            for sec in split_sections(text):
                texts.append({"page": pno, **dict(sec)})

            extracted = page.extract_tables() or []
            for ti, table in enumerate(extracted, start=1):
                matrix = [[(c or "").strip() for c in row] for row in table if row]
                if not matrix:
                    continue
                bbox = found[ti - 1].bbox if ti - 1 < len(found) else (0, 0, 0, 0)
                tables.append({"page": pno, "index": ti, "matrix": matrix,
                               "bbox": bbox, "page_height": float(page.height or 0),
                               "pages": [pno],
                               "row_pages": [pno] * len(matrix),
                               "sources": [{"page": pno, "table": ti,
                                            "rows": len(matrix)}]})

            if not text.strip() and not extracted:
                texts.append({"page": pno, "kind": "ocr_required", "level": 1,
                              "order_no": 0,
                              "title": f"第 {pno} 页无可提取文本（可能为扫描件，需 OCR）",
                              "body": "", "generic": 1})

    # ---- 跨页判定：AUTO / POSSIBLE / INDEPENDENT ----
    def _same_cols(a, b):
        wa = {len(r) for r in a}
        wb = {len(r) for r in b}
        return wa == wb or (max(wa) == max(wb) and max(wa) == len(a[0]))

    def _aligned(pa, pb):
        try:
            return abs(pa["bbox"][0] - pb["bbox"][0]) <= 6 and \
                   abs(pa["bbox"][2] - pb["bbox"][2]) <= 6
        except Exception:  # noqa: BLE001
            return False

    merged: List[Dict[str, Any]] = []
    for cur in tables:
        if merged:
            prev = merged[-1]
            adjacent = cur["page"] == prev["pages"][-1] + 1
            same = _same_cols(prev["matrix"], cur["matrix"])
            header_repeat = same and cur["matrix"][0] == prev["matrix"][0]
            prev_bottom = prev["bbox"][3] if len(prev["bbox"]) == 4 else 0
            near_bottom = bool(prev["page_height"]) and prev_bottom >= prev["page_height"] * 0.80
            if adjacent and same and _aligned(prev, cur) and header_repeat:
                # AUTO：重复表头 + 列结构 + 横向对齐 三者齐全
                rows = cur["matrix"][1:]
                prev["row_pages"].extend([cur["page"]] * len(rows))
                prev["matrix"].extend(rows)
                prev["pages"].append(cur["page"])
                prev["sources"].append({"page": cur["page"], "table": cur["index"],
                                        "rows": len(rows)})
                prev["mode"] = "auto"
                continue
            if adjacent and same and near_bottom and not header_repeat:
                # POSSIBLE：仅"列数相同 + 靠近页底"，不足以自动合并
                prev["possible_next"] = True
                cur["possible_prev"] = prev
                cur["evidence"] = (f"列数 {len(cur['matrix'][0])} 相同、"
                                   f"前表底边位于页面 {prev_bottom / prev['page_height'] * 100:.0f}% 处，"
                                   f"但下一页未重复表头")
        merged.append(cur)

    # ---- 输出 ----
    out: List[Dict[str, Any]] = []
    order = 0
    by_page: Dict[int, List[Dict[str, Any]]] = {}
    for t in texts:
        by_page.setdefault(t["page"], []).append({"type": "text", "payload": t})
    for t in merged:
        by_page.setdefault(t["pages"][0], []).append({"type": "table", "payload": t})

    seen_tables: set = set()
    for pno in sorted(by_page):
        for item in by_page[pno]:
            order += 1
            if item["type"] == "text":
                sec = dict(item["payload"])
                sec["order_no"] = order
                sec.setdefault("kind", "heading")
                sec["meta_json"] = json.dumps({"page": sec.pop("page")}, ensure_ascii=False)
                out.append(sec)
                continue
            t = item["payload"]
            key = json.dumps(t["matrix"], ensure_ascii=False)
            if key in seen_tables:
                continue
            seen_tables.add(key)
            matrix = t["matrix"]
            rows = len(matrix)
            cols = max(len(r) for r in matrix)
            header = matrix[0]
            flat = " ".join(" ".join(r) for r in matrix)
            pages = t["pages"]
            multi = len(pages) > 1
            title = (f"表格 p{pages[0]}-{pages[-1]}（{rows}行×{cols}列，"
                     f"{'自动合并' if t.get('mode') == 'auto' else '跨页'}）"
                     if multi else f"表格 p{pages[0]}-{t['index']}（{rows}行×{cols}列）")
            out.append({
                "kind": "table", "level": 2, "order_no": order,
                "title": title, "body": " | ".join(header),
                "generic": 0 if _SPECIFIC.search(flat) else 1,
                "meta_json": json.dumps({
                    "page": pages[0], "pages": pages, "table_index": t["index"],
                    "rows": rows, "cols": cols, "header": header,
                    "mode": t.get("mode", "independent"),
                    "row_pages": t.get("row_pages") or [pages[0]] * rows,
                    "sources": t.get("sources") or [{"page": pages[0],
                                                     "table": t["index"], "rows": rows}],
                    "possible_next": bool(t.get("possible_next")),
                    "possible_prev": bool(t.get("possible_prev")),
                    "evidence": t.get("evidence") or "",
                    "matrix": matrix,
                }, ensure_ascii=False),
            })
    return out


def sections_for(filename: str, data: bytes, text: str) -> List[Dict[str, Any]]:
    name = (filename or "").lower()
    try:
        if name.endswith(".docx"):
            blocks = _docx_blocks(data)
            if blocks:
                return blocks[:300]
        if name.endswith((".xlsx", ".xlsm")):
            blocks = _xlsx_blocks(data)
            if blocks:
                return blocks[:100]
        if name.endswith(".pdf"):
            blocks = _pdf_blocks(data)
            if blocks:
                return blocks[:300]
    except Exception:  # noqa: BLE001
        pass
    return split_sections(text)[:300]


def create_template(db: Session, tenant_id: int, *, filename: str, data: bytes,
                    user, name: Optional[str] = None, kind: str = "other",
                    scenario: Optional[str] = None,
                    original_project: Optional[str] = None) -> Dict[str, Any]:
    if len(data) > UPLOAD_CAP:
        raise ValueError("单个模板不得超过 25MB")
    sha = _sha(data)
    exists = (db.query(DocTemplate)
              .filter(DocTemplate.tenant_id == tenant_id,
                      DocTemplate.sha256 == sha).first())
    if exists is not None:
        return {"id": exists.id, "existing": True, "sha256": sha}

    try:
        text = extract_text(data, filename)
        status = "parsed"
    except Exception:  # noqa: BLE001
        text, status = "", "failed"

    row = DocTemplate(tenant_id=tenant_id, name=name or os.path.splitext(filename)[0],
                      kind=kind if kind in KINDS else "other",
                      scenario=scenario or "", original_project=original_project or "",
                      filename=filename, sha256=sha, size=len(data),
                      stored_path=_store(tenant_id, sha, filename, data),
                      status=status, confirmed=0,
                      uploaded_by=getattr(user, "username", ""), uploaded_at=_now())
    db.add(row)
    db.flush()

    made = []
    for sec in sections_for(filename, data, text):
        obj = DocTemplateSection(tenant_id=tenant_id, template_id=row.id, **sec)
        db.add(obj)
        made.append((sec, obj))
    db.flush()
    # 疑似续表：落库为待人工确认，不自动合并
    for i in range(len(made) - 1):
        a_meta = json.loads(made[i][0].get("meta_json") or "{}")
        b_meta = json.loads(made[i + 1][0].get("meta_json") or "{}")
        if a_meta.get("kind") == "table" or b_meta.get("kind") == "table":
            if not (a_meta.get("possible_next") and b_meta.get("possible_prev")):
                continue
        if a_meta.get("possible_next") and b_meta.get("possible_prev"):
            db.add(DocTemplateMerge(
                tenant_id=tenant_id, template_id=row.id,
                prev_section_id=made[i][1].id, next_section_id=made[i + 1][1].id,
                prev_page=a_meta.get("page"), next_page=b_meta.get("page"),
                status="pending", mode="possible",
                evidence=b_meta.get("evidence") or ""))
    db.commit()
    return {"id": row.id, "existing": False, "sha256": sha,
            "sections": db.query(DocTemplateSection)
            .filter(DocTemplateSection.template_id == row.id).count()}


def list_templates(db: Session, tenant_id: int, *, kind: Optional[str] = None,
                   q: Optional[str] = None) -> List[Dict[str, Any]]:
    query = db.query(DocTemplate).filter(DocTemplate.tenant_id == tenant_id)
    if kind:
        query = query.filter(DocTemplate.kind == kind)
    if q:
        like = f"%{q}%"
        query = query.filter(DocTemplate.name.like(like))
    rows = query.order_by(DocTemplate.id.desc()).all()
    return [{"id": r.id, "name": r.name, "kind": r.kind, "kind_label": KINDS.get(r.kind, r.kind),
             "scenario": r.scenario, "original_project": r.original_project,
             "sha256": r.sha256, "size": r.size, "status": r.status,
             "confirmed": bool(r.confirmed), "uploaded_at": r.uploaded_at,
             "uploaded_by": r.uploaded_by} for r in rows]


def template_detail(db: Session, tenant_id: int, template_id: int) -> Dict[str, Any]:
    row = (db.query(DocTemplate)
           .filter(DocTemplate.id == template_id,
                   DocTemplate.tenant_id == tenant_id).first())
    if row is None:
        raise LookupError("模板不存在或不属于当前租户")
    secs = (db.query(DocTemplateSection)
            .filter(DocTemplateSection.tenant_id == tenant_id,
                    DocTemplateSection.template_id == row.id)
            .order_by(DocTemplateSection.order_no).all())
    return {
        "id": row.id, "name": row.name, "kind": row.kind,
        "kind_label": KINDS.get(row.kind, row.kind), "scenario": row.scenario,
        "original_project": row.original_project, "sha256": row.sha256,
        "status": row.status, "confirmed": bool(row.confirmed),
        "sections": [{"id": s.id, "level": s.level, "order_no": s.order_no,
                      "title": s.title, "body": s.body,
                      "kind": s.kind or "heading",
                      "meta": _meta_for_ui(s.meta_json),
                      "generic": bool(s.generic)} for s in secs],
    }


_CN = re.compile(r"[\u4e00-\u9fa5]{2,}")


def _tokens(text: str) -> set:
    """中文按 2-gram 切分，避免整句才能匹配。"""
    out = set()
    for run in _CN.findall(text or ""):
        if len(run) <= 2:
            out.add(run)
        else:
            out.update(run[i:i + 2] for i in range(len(run) - 1))
    return out


def match_templates(db: Session, tenant_id: int, project_id: int,
                    score_item_id: int) -> Dict[str, Any]:
    item = (db.query(BizScoreItem)
            .filter(BizScoreItem.id == score_item_id,
                    BizScoreItem.tenant_id == tenant_id).first())
    if item is None:
        raise LookupError("评分项不存在或不属于当前租户")
    req_text = ""
    if item.requirement_id:
        req = (db.query(Requirement)
               .filter(Requirement.id == item.requirement_id,
                       Requirement.tenant_id == tenant_id).first())
        req_text = (req.content if req else "") or ""
    target = _tokens((item.name or "") + req_text)
    if not target:
        return {"matches": [], "note": "评分项缺少关键词，无法匹配"}

    scored = []
    for tpl in (db.query(DocTemplate)
                .filter(DocTemplate.tenant_id == tenant_id).all()):
        secs = (db.query(DocTemplateSection)
                .filter(DocTemplateSection.template_id == tpl.id).all())
        tpl_tokens = _tokens((tpl.name or "") + " " + " ".join(
            (s.title or "") + (s.body or "")[:200] for s in secs))
        if not tpl_tokens:
            continue
        overlap = target & tpl_tokens
        recall = len(overlap) / max(len(target), 1)
        precision = len(overlap) / max(len(tpl_tokens), 1)
        # F1：避免超大文档靠"覆盖一切"排到前面
        f1 = (2 * recall * precision / (recall + precision)) if (recall + precision) else 0
        score = round(f1 * 100, 1)
        if score <= 0:
            continue
        usable = [{"order_no": s.order_no, "title": s.title,
                   "generic": bool(s.generic)} for s in secs if s.generic][:8]
        specific = [{"order_no": s.order_no, "title": s.title} for s in secs if not s.generic][:5]
        scored.append({"template_id": tpl.id, "name": tpl.name,
                       "kind": tpl.kind, "score": score,
                       "matched_keywords": sorted(overlap)[:10],
                       "usable_sections": usable,
                       "specific_sections": specific})
    scored.sort(key=lambda x: -x["score"])
    return {"matches": scored[:5],
            "note": "按关键词重合度排序，仅作参考；是否适用需人工判断。" if scored
                    else "未找到合适模板"}


def build_taskpack(db: Session, tenant_id: int, project_id: int, *,
                   score_item_id: int, template_id: Optional[int] = None) -> Dict[str, Any]:
    project = (db.query(BizProject)
               .filter(BizProject.id == project_id,
                       BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise LookupError("项目不存在或不属于当前租户")
    item = (db.query(BizScoreItem)
            .filter(BizScoreItem.id == score_item_id,
                    BizScoreItem.tenant_id == tenant_id).first())
    if item is None:
        raise LookupError("评分项不存在或不属于当前租户")
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == project_id).first())
    req_text = ""
    if item.requirement_id:
        req = (db.query(Requirement)
               .filter(Requirement.id == item.requirement_id,
                       Requirement.tenant_id == tenant_id).first())
        req_text = (req.content if req else "") or ""

    tpl_block, tpl_specific = "", []
    if template_id:
        detail = template_detail(db, tenant_id, template_id)
        usable = [s for s in detail["sections"] if s["generic"]][:6]
        tpl_specific = [s["title"] for s in detail["sections"] if not s["generic"]][:5]
        tpl_block = "\n".join(
            f"【{s['title']}】\n{(s['body'] or '')[:800]}" for s in usable)

    lines = [
        "===== AI 编写任务包 =====",
        "",
        "一、项目基本信息",
        f"项目名称：{project.name}",
        f"项目编号：{project.code or '待确认'}",
        f"采购单位：{(tender.tenderer if tender and tender.tenderer else '待确认')}",
        f"预算/限价：{(tender.budget if tender and tender.budget else '待确认')}",
        "",
        "二、建设目标与范围",
        (project.description or "待确认：招标文件未提取到明确建设目标，请勿自行编写。"),
        "",
        "三、本次评分项",
        f"评分项：{item.name}",
        f"分值：{float(item.max_score or 0)} 分",
        "",
        "四、招标评分要求原文",
        req_text or "待确认：未提取到该项评分细则。",
        "",
        "五、应争取的评分条件",
        f"- 完整覆盖上述评分要求中列明的每一项条件；",
        f"- 得分目标不超过该项满分 {float(item.max_score or 0)} 分；",
        "- 未在招标原文出现的优劣势不得作为已有事实陈述。",
        "",
        "六、建议编写框架",
        "1. 需求理解与响应范围",
        "2. 总体方案/服务方案",
        "3. 关键措施与实施步骤",
        "4. 资源与保障（人员、工具、流程）",
        "5. 质量控制与风险应对",
        "6. 交付物与验收方式",
        "",
        "七、历史模板可参考内容（仅参考结构与表达，不得照搬事实）",
        tpl_block or "（本次未选择模板）",
        "",
        "八、新旧项目差异（必须替换）",
        "以下内容来自旧项目，属专有信息，不得直接写入本项目：" +
        ("、".join(tpl_specific) if tpl_specific else "（模板未标注专有章节，仍需人工检查项目名称、型号、人员、时限）"),
        "",
        "九、当前已确认的技术参数",
        "仅可使用本项目招标文件中明确给出的参数；缺失参数一律标注「待确认」。",
        "",
        "十、缺失资料与禁止编造事项",
        "- 禁止编造企业资质、证书编号、业绩合同、客户名称；",
        "- 禁止编造产品型号、检测报告数据、服务响应时限；",
        "- 缺失信息请写「待确认」并在交付前由人工补齐。",
        "",
        "十一、期望输出章节结构",
        "按第六节框架输出，每节含小节标题与正文，正文使用中文商务书面语。",
        "",
        "十二、人工审核要求",
        "生成内容仅作为草稿：必须经人工核对招标原文后修改，方可提交审核。",
        "",
        f"（任务包生成时间：{_now()}；模板：{template_id or '未选'}）",
    ]
    return {"text": "\n".join(lines), "score_item": item.name,
            "template_id": template_id}


def import_external(db: Session, tenant_id: int, task_id: int, *,
                    content: str, note: str = "", user=None) -> Dict[str, Any]:
    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.id == task_id,
                    WorkbenchTask.tenant_id == tenant_id).first())
    if task is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    if not (content or "").strip():
        raise ValueError("回传内容为空")
    if task.status == "approved":
        # 已审核版本不覆盖：新内容另存版本，需重新审核
        new_status = "pending_review"
    else:
        new_status = "draft"
    task.content = content
    task.status = new_status
    task.version = int(task.version or 1) + 1
    task.updated_at = _now()
    db.add(WorkbenchTaskVersion(tenant_id=tenant_id, task_id=task.id,
                                version=task.version, content=content,
                                status=new_status,
                                saved_by=getattr(user, "username", ""),
                                saved_at=_now()))
    db.commit()

    gate = {}
    try:
        import quality_analysis as qa

        gate = qa.gate(db, tenant_id, task.id)
    except Exception:  # noqa: BLE001
        gate = {}

    return {"id": task.id, "version": task.version, "status": task.status,
            "note": note, "overwrote_approved": False,
            "quality": gate.get("quality"),
            "needs_rewrite": gate.get("needs_rewrite", False),
            "quality_hint": gate.get("hint", "")}


def create_batch(db: Session, tenant_id: int, files: List[Tuple[str, bytes]],
                 *, user, kind: str = "other", scenario: Optional[str] = None,
                 original_project: Optional[str] = None,
                 reparse: bool = False) -> Dict[str, Any]:
    """批量上传：逐文件独立处理，单个失败不影响其它。"""
    results = []
    for filename, data in files:
        try:
            if len(data) > UPLOAD_CAP:
                results.append({"filename": filename, "ok": False,
                                "error": "超过 25MB 限制"})
                continue
            r = create_template(db, tenant_id, filename=filename, data=data, user=user,
                                kind=kind, scenario=scenario,
                                original_project=original_project)
            if reparse and r.get("existing"):
                # 重复文件要求重新解析：清旧章节后按新解析器重建
                for old in (db.query(DocTemplateSection)
                            .filter(DocTemplateSection.tenant_id == tenant_id,
                                    DocTemplateSection.template_id == r["id"]).all()):
                    db.delete(old)
                db.flush()
                text = detail_text = ""
                try:
                    text = extract_text(data, filename)
                except Exception:  # noqa: BLE001
                    text = ""
                for sec in sections_for(filename, data, text):
                    db.add(DocTemplateSection(tenant_id=tenant_id, template_id=r["id"], **sec))
                db.commit()
            secs = (db.query(DocTemplateSection)
                    .filter(DocTemplateSection.tenant_id == tenant_id,
                            DocTemplateSection.template_id == r["id"]).all())
            kinds: Dict[str, int] = {}
            for x in secs:
                kinds[x.kind or "heading"] = kinds.get(x.kind or "heading", 0) + 1
            results.append({"filename": filename, "ok": True, "id": r["id"],
                            "sha256": r["sha256"], "duplicate": bool(r.get("existing")),
                            "sections": len(secs), "kinds": kinds})
        except Exception as exc:  # noqa: BLE001
            results.append({"filename": filename, "ok": False, "error": str(exc)[:120]})
    ok_count = sum(1 for x in results if x["ok"])
    return {"results": results, "ok": ok_count, "failed": len(results) - ok_count,
            "total": len(results)}


def reuse_analysis(db: Session, tenant_id: int, template_id: int, *,
                   project_id: int, score_item_id: int) -> Dict[str, Any]:
    """新旧项目复用分析：可参考章节、专有内容、缺失响应、建议框架。"""
    detail = template_detail(db, tenant_id, template_id)
    item = (db.query(BizScoreItem)
            .filter(BizScoreItem.id == score_item_id,
                    BizScoreItem.tenant_id == tenant_id).first())
    if item is None:
        raise LookupError("评分项不存在或不属于当前租户")
    project = (db.query(BizProject)
               .filter(BizProject.id == project_id,
                       BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise LookupError("项目不存在或不属于当前租户")

    req_text = ""
    if item.requirement_id:
        req = (db.query(Requirement)
               .filter(Requirement.id == item.requirement_id,
                       Requirement.tenant_id == tenant_id).first())
        req_text = (req.content if req else "") or ""
    target = _tokens((item.name or "") + req_text)

    usable, specific = [], []
    for sec in detail["sections"]:
        body = sec["body"] or ""
        overlap = target & _tokens(body + " " + (sec["title"] or ""))
        entry = {"order_no": sec["order_no"], "title": sec["title"],
                 "kind": sec.get("kind", "heading"), "level": sec["level"],
                 "preview": body[:160], "overlap": len(overlap)}
        if sec["generic"]:
            usable.append(entry)
        else:
            specific.append({**entry, "reason": "含旧项目专有信息（编号/合同/型号/时限等）"})
    usable.sort(key=lambda x: -x["overlap"])

    covered = set()
    for sec in detail["sections"]:
        covered |= target & _tokens((sec["body"] or "") + (sec["title"] or ""))
    gaps = sorted(target - covered)[:15]

    outline = []
    if req_text:
        for line in req_text.splitlines():
            line = line.strip()
            if 4 <= len(line) <= 40 and re.match(r"^[0-9一二三四五六七八九十(（]", line):
                outline.append(line)
    if not outline:
        outline = [f"（模板）{u['title']}" for u in usable[:6]] or ["（需按招标要求补充章节）"]
    outline = outline[:8]

    points = []
    for title in outline[:6]:
        points.append({"chapter": title,
                       "points": ["对照招标原文逐条响应，未提供信息写待确认",
                                  "引用模板仅学结构与表达，不照搬旧项目事实"]})

    confirm = []
    for sec in detail["sections"]:
        text = (sec["body"] or "") + (sec["title"] or "")
        for pat, label in ((r"7\s*[×x]\s*24", "7×24 响应承诺"),
                           (r"\d+\s*小时(?:内)?(?:到场|响应)", "到场/响应时限"),
                           (r"质保\s*\d+|保修\s*\d+", "质保年限"),
                           (r"检测报告|CNAS|CMA", "检测报告引用"),
                           (r"[A-Z]{2,}-?\d{2,}", "设备型号")):
            m = re.search(pat, text)
            if m:
                confirm.append({"where": sec["title"], "label": label,
                                "evidence": m.group(0)})

    return {"template": {"id": detail["id"], "name": detail["name"],
                         "kind": detail["kind_label"], "sha256": detail["sha256"]},
            "project": {"id": project.id, "name": project.name},
            "score_item": {"id": item.id, "name": item.name,
                           "max_score": float(item.max_score or 0),
                           "requirement": req_text},
            "usable_sections": usable[:8],
            "specific_sections": specific[:8],
            "requirement_gaps": gaps,
            "proposed_outline": outline,
            "key_points": points,
            "confirm_items": confirm[:10],
            "note": "以上为参考建议，旧项目专有信息与未确认承诺不得直接写入新方案。"}


def _meta_for_ui(raw: Optional[str]) -> Optional[dict]:
    """DB 存完整矩阵；仅预览截断到 200 行，并明确告知被截断。"""
    if not raw:
        return None
    meta = json.loads(raw)
    mat = meta.get("matrix")
    if isinstance(mat, list) and len(mat) > 200:
        meta = dict(meta)
        meta["preview_matrix"] = mat[:200]
        meta["truncated"] = True
        meta["total_rows"] = len(mat)
        meta.pop("matrix", None)
    else:
        meta.setdefault("truncated", False)
    return meta


def list_continuations(db: Session, tenant_id: int, template_id: int) -> Dict[str, Any]:
    rows = (db.query(DocTemplateMerge)
            .filter(DocTemplateMerge.tenant_id == tenant_id,
                    DocTemplateMerge.template_id == template_id)
            .order_by(DocTemplateMerge.id).all())
    out = []
    for m in rows:
        prev = (db.query(DocTemplateSection)
                .filter(DocTemplateSection.id == m.prev_section_id).first())
        nxt = (db.query(DocTemplateSection)
               .filter(DocTemplateSection.id == m.next_section_id).first())
        if prev is None or nxt is None:
            continue
        pa = json.loads(prev.meta_json or "{}")
        na = json.loads(nxt.meta_json or "{}")
        out.append({
            "id": m.id, "status": m.status, "mode": m.mode,
            "evidence": m.evidence or "",
            "prev": {"section_id": prev.id, "title": prev.title,
                     "page": pa.get("page"), "rows": pa.get("rows"),
                     "cols": pa.get("cols"), "header": pa.get("header"),
                     "preview": (pa.get("matrix") or [])[:3]},
            "next": {"section_id": nxt.id, "title": nxt.title,
                     "page": na.get("page"), "rows": na.get("rows"),
                     "cols": na.get("cols"), "header": na.get("header"),
                     "preview": (na.get("matrix") or [])[:3]},
            "decided_by": m.decided_by, "decided_at": m.decided_at, "note": m.note,
        })
    return {"candidates": out,
            "pending": sum(1 for x in out if x["status"] == "pending")}


def decide_continuation(db: Session, tenant_id: int, merge_id: int, *,
                        action: str, note: str = "", user=None,
                        template_id: int | None = None) -> Dict[str, Any]:
    """人工决定跨页表格合并候选（merge / keep）。

    REPAIR-47A-10：``template_id`` 必须参与定位。此前路由
    ``POST /api/templates/{template_id}/continuations/{merge_id}/decide`` 收下
    ``template_id`` 却完全不使用，服务只按 ``(merge_id, tenant_id)`` 查记录。
    实测 ``POST /api/templates/2/continuations/{属于模板1的 merge}/decide``
    返回 200 并把模板 1 的合并真的执行了 —— 路径声明模板 2。
    同租户内不污染数据（prev/next section 都从该 merge 派生），但契约违约：
    前端按模板页发起请求时会以为自己操作的是另一个模板。
    不一致按"不存在"处理（404），不泄露他模板 merge 的存在性。
    """
    if action not in ("merge", "keep"):
        raise ValueError("action 只能是 merge 或 keep")
    q = db.query(DocTemplateMerge).filter(
        DocTemplateMerge.id == merge_id,
        DocTemplateMerge.tenant_id == tenant_id)
    if template_id is not None:
        q = q.filter(DocTemplateMerge.template_id == template_id)
    m = q.first()
    if m is None:
        raise LookupError("合并候选不存在或不属于当前租户")
    if m.status != "pending":
        raise ValueError(f"该候选已处理（{m.status}）")
    prev = (db.query(DocTemplateSection)
            .filter(DocTemplateSection.id == m.prev_section_id,
                    DocTemplateSection.tenant_id == tenant_id).first())
    nxt = (db.query(DocTemplateSection)
           .filter(DocTemplateSection.id == m.next_section_id,
                   DocTemplateSection.tenant_id == tenant_id).first())
    if prev is None or nxt is None:
        raise LookupError("来源表格已被删除")

    who = getattr(user, "username", "") or "unknown"
    now = _now()
    if action == "merge":
        pa = json.loads(prev.meta_json or "{}")
        na = json.loads(nxt.meta_json or "{}")
        pmat = pa.get("matrix") or []
        nmat = na.get("matrix") or []
        drop_header = bool(pmat and nmat and pmat[0] == nmat[0])
        rows = nmat[1:] if drop_header else nmat
        merged = pmat + rows
        row_pages = (pa.get("row_pages") or [pa.get("page")] * len(pmat)) + \
                    [na.get("page")] * len(rows)
        sources = (pa.get("sources") or []) + [{
            "section_id": nxt.id, "page": na.get("page"),
            "table": na.get("table_index"), "rows": len(rows), "manual": True}]
        pa.update({"matrix": merged, "rows": len(merged),
                   "row_pages": row_pages, "sources": sources,
                   "mode": "manual", "merged_from": [prev.id, nxt.id],
                   "decided_by": who, "decided_at": now,
                   "pages": sorted({pa.get("page"), na.get("page")})})
        prev.meta_json = json.dumps(pa, ensure_ascii=False)
        prev.title = f"表格 p{'-'.join(str(x) for x in pa['pages'])}（{len(merged)}行，人工确认合并）"
        na["superseded_by"] = prev.id
        nxt.meta_json = json.dumps(na, ensure_ascii=False)
        nxt.generic = 1
        nxt.title = f"{nxt.title}（已并入 #{prev.id}）"
        m.status = "merged"
    else:
        na = json.loads(nxt.meta_json or "{}")
        na["kept_separate"] = True
        nxt.meta_json = json.dumps(na, ensure_ascii=False)
        m.status = "kept"

    m.decided_by = who
    m.decided_at = now
    m.note = note
    db.commit()
    return {"id": m.id, "status": m.status, "decided_by": who, "decided_at": now}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")
