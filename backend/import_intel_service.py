"""招标资料智能导入服务（PROJECT_INTELLIGENCE_01）。

设计约束（对应全局部署要求 NAS_PC_DEPLOYMENT）：
* 文件落盘目录取自 ``BID_DATA_ROOT``（容器内挂持久卷，imports/<tenant>/），不在代码里写死路径。
* 不把文件内容塞进数据库大字段以外的位置；``raw_text`` 截断保存用于检索与复核。
* 提交阶段单事务：任一步失败整体回滚，不产生半成品项目。
* 幂等：会话提交后再次提交直接返回既有项目，不重复建。
* 不做任何"按名称相似自动关联 legacy 项目"的动作；映射显式创建并记录来源。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from config import get_settings
from docparse import extract_text
from models import (BizProject, BizScoreItem, CanonicalEntityLink, ImportField,
                    ImportSession, ImportSource, Project, Requirement, ScoreCard,
                    Tender, TenderDocument)
from project_basic_parser import parse_project_basic_info

MAX_TEXT = 200_000
UPLOAD_CAP = 25 * 1024 * 1024

BASIC_FIELDS = [
    ("project_name", "项目名称"),
    ("project_code", "项目编号"),
    ("tenderer", "采购单位"),
    ("agency", "招标代理机构"),
    ("budget", "预算金额"),
    ("bid_ceiling", "最高限价"),
    ("deadline", "投标截止时间"),
]

TEXT_FIELDS = [
    ("background", "建设背景"),
    ("objective", "建设目标"),
    ("scope", "建设范围"),
    ("technical_requirements", "技术要求"),
    ("equipment_list", "设备清单"),
    ("service_content", "服务内容"),
    ("delivery_requirements", "交付要求"),
    ("price_formula", "价格评分公式原文"),
]

CATEGORY_KEYWORDS = {
    "price": ("价格", "报价", "投标报价"),
    "commercial": ("商务", "资质", "业绩", "售后", "服务", "财务", "信誉",
                    "项目组织", "进度", "培训", "人力资源", "人员", "职称"),
    "technical": ("技术", "方案", "指标", "功能", "实施", "三化", "六性",
                   "自主可控", "试验", "检验", "质量", "保证", "编写"),
}


def artifact_root() -> str:
    """业务文件根：导入原件落在 <root>/imports/<tenant>/。

    与制品目录 BID_ARTIFACT_ROOT 分离（见 config.bid_data_root 注释）。
    解析统一走 `config.get_settings()`（OS env > backend/.env > 字段默认），
    与 template_library 保持同一条权威解析链。
    """
    return get_settings().bid_data_root


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _docx_tables(data: bytes) -> Tuple[str, int]:
    """把 docx 表格拍成 ``[表] 单元格 | 单元格`` 行。

    docparse 只取段落，评分表在表格里会整块丢失；这里补结构化行，
    让评分项抽取能拿到「名称 | 分值 | 规则」的真实列关系。
    """
    try:
        import io

        import docx as _docx

        doc = _docx.Document(io.BytesIO(data))
    except Exception:  # noqa: BLE001
        return "", 0
    lines: List[str] = []
    for ti, table in enumerate(doc.tables, start=1):
        rows = [[c.text.strip().replace("\n", " ") for c in r.cells] for r in table.rows]
        if not rows:
            continue
        header = " ".join(rows[0])
        is_score = any(w in header for w in ("分值", "评分", "评审"))
        tag = "评分表" if is_score else "表"
        for ri, cells in enumerate(rows, start=1):
            if any(cells):
                lines.append(f"[{tag}{ti}:{ri}] " + " | ".join(cells))
    return "\n".join(lines), len(doc.tables)


def _kind(filename: str) -> str:
    name = (filename or "").lower()
    for ext in ("docx", "xlsx", "pdf", "txt"):
        if name.endswith("." + ext):
            return ext
    return "text"


def _store_file(tenant_id: int, session_id: int, sha: str, filename: str,
                data: bytes) -> str:
    """写持久目录，返回相对路径；失败不阻断解析（记录为空）。"""
    try:
        rel = os.path.join("imports", str(tenant_id), str(session_id),
                           f"{sha[:16]}_{os.path.basename(filename)}")
        path = os.path.join(artifact_root(), rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            with open(path, "wb") as fh:
                fh.write(data)
        return rel
    except OSError:
        return ""


# ---------------------------------------------------------------- 会话

def create_session(db: Session, tenant_id: int, user) -> ImportSession:
    row = ImportSession(tenant_id=tenant_id, status="draft",
                        created_by=getattr(user, "username", "") or "unknown",
                        created_at=_now())
    db.add(row)
    db.commit()
    return row


def _own_session(db: Session, tenant_id: int, session_id: int) -> ImportSession:
    row = (db.query(ImportSession)
           .filter(ImportSession.id == session_id,
                   ImportSession.tenant_id == tenant_id).first())
    if row is None:
        raise LookupError("导入会话不存在或不属于当前租户")
    if row.status == "committed":
        raise ValueError("会话已提交，不能再修改来源")
    return row


def add_source(db: Session, tenant_id: int, session_id: int, *,
               filename: str, data: Optional[bytes] = None,
               text: Optional[str] = None) -> ImportSource:
    session = _own_session(db, tenant_id, session_id)
    payload = data or (text or "").encode("utf-8")
    if len(payload) > UPLOAD_CAP:
        raise ValueError("单个文件不得超过 25MB")
    sha = _sha(payload)

    existing = (db.query(ImportSource)
                .filter(ImportSource.session_id == session.id,
                        ImportSource.sha256 == sha).first())
    if existing is not None:
        return existing

    score_tables: List[Dict[str, Any]] = []
    if text is not None and data is None:
        raw = text
        kind = "text"
        stored = ""
    else:
        raw = extract_text(payload, filename)
        kind = _kind(filename)
        if kind == "docx":
            table_text, table_count = _docx_tables(payload)
            score_tables = _docx_score_tables(payload)
            if table_text:
                raw = raw + "\n" + table_text
        stored = _store_file(tenant_id, session.id, sha, filename, payload)

    stats = {
        "chars": len(raw),
        "lines": len([ln for ln in raw.splitlines() if ln.strip()]),
        "star_marks": raw.count("★"),
        "triangle_marks": raw.count("▲"),
        "tables": 0,
        "score_tables": score_tables,
    }
    row = ImportSource(tenant_id=tenant_id, session_id=session.id,
                       filename=filename or "粘贴文本", kind=kind, sha256=sha,
                       size=len(payload), text_len=len(raw), stored_path=stored,
                       raw_text=raw[:MAX_TEXT],
                       stats_json=json.dumps(stats, ensure_ascii=False),
                       created_at=_now())
    db.add(row)
    db.commit()
    return row


# ---------------------------------------------------------------- 抽取

_SCORE_LINE = re.compile(
    r"(?P<name>[\u4e00-\u9fa5A-Za-z0-9（）()“”\"·\-/、\s]{2,40}?)\s*[（(]?\s*"
    r"(?P<pts>\d{1,3}(?:\.\d{1,2})?)\s*分")


def _classify(name: str) -> str:
    for cat, words in CATEGORY_KEYWORDS.items():
        if any(w in name for w in words):
            return cat
    return "technical"


def _extract_scores_from_text(text: str) -> List[Dict[str, Any]]:
    out = []
    for idx, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if len(line) < 4 or len(line) > 120:
            continue
        if any(w in line for w in ("扣", "每有", "不得", "扣除")):
            continue
        if not any(w in line for w in ("评分", "评审", "得分", "分值")):
            continue
        m = _SCORE_LINE.search(line)
        if not m:
            continue
        name = re.sub(r"^[0-9]+[.、)）]\s*", "", m.group("name")).strip(" ：:、-")
        pts = float(m.group("pts"))
        if not (0.5 <= pts <= 30) or not (2 <= len(name) <= 20):
            continue
        if re.search(r"\d", name) or name in ("得分", "分值", "满分", "合计", "总分"):
            continue
        if len(re.findall(r"[\u4e00-\u9fa5]", name)) < 2:
            continue
        out.append({"name": name, "points": pts, "category": _classify(name),
                    "rule": line[:400], "locator": f"line:{idx}", "confidence": 0.55})
    return out


# ---------------------------------------------------------------- 评分表精抽
def _docx_score_tables(data: bytes) -> List[Dict[str, Any]]:
    """从 docx 里提取「评分表」的表头与数据行（列语义化）。

    真实招标的评分表列固定为：序号 | 评审项目 | 评审内容及规则 | 需提供资料 | 标准分值。
    只认表头含「分值」且含「评审项目/评分项目」的表；全空表（应答表模板）跳过。
    """
    try:
        import io

        import docx as _docx

        doc = _docx.Document(io.BytesIO(data))
    except Exception:  # noqa: BLE001
        return []

    out: List[Dict[str, Any]] = []
    for ti, table in enumerate(doc.tables, start=1):
        rows = [[c.text.strip().replace("\n", " ") for c in r.cells] for r in table.rows]
        if len(rows) < 2:
            continue
        header = rows[0]
        joined = " ".join(header)
        if "分值" not in joined or not any("评审项目" in h or "评分项目" in h for h in header):
            continue
        score_col = next((i for i, h in enumerate(header) if "分值" in h), None)
        name_col = next((i for i, h in enumerate(header)
                         if "评审项目" in h or "评分项目" in h), None)
        rule_col = next((i for i, h in enumerate(header)
                         if "规则" in h or "标准" in h and "分值" not in h), None)
        doc_col = next((i for i, h in enumerate(header) if "资料" in h), None)
        if score_col is None or name_col is None:
            continue
        data_rows = []
        total = None
        for ri, row in enumerate(rows[1:], start=2):
            if not any(row):
                continue
            name = row[name_col].strip() if name_col < len(row) else ""
            raw_score = row[score_col].strip() if score_col < len(row) else ""
            m = re.fullmatch(r"\d{1,3}(?:\.\d{1,2})?", raw_score)
            if not m:
                if any(w in " ".join(row) for w in ("合计", "小计", "总分")):
                    continue
                continue
            pts = float(raw_score)
            if any(w in name for w in ("合计", "小计", "总分")):
                total = pts
                continue
            if not name or len(name) > 40:
                continue
            data_rows.append({
                "row": ri,
                "name": name,
                "points": pts,
                "rule": (row[rule_col] if rule_col is not None and rule_col < len(row) else "")[:600],
                "materials": (row[doc_col] if doc_col is not None and doc_col < len(row) else "")[:200],
                "locator": f"表{ti}!r{ri}",
            })
        if not data_rows:
            continue
        out.append({"table": ti, "total": total, "rows": data_rows})
    return out


def _pick_category(rows: List[Dict[str, Any]]) -> Tuple[str, bool]:
    """按整张表的多数倾向定类别；平票则按关键词，仍不明确则标记待确认。"""
    # 价格表最易辨认：只要出现「报价/价格」即判 price（价格表通常只有 2 行）
    if any(("报价" in r["name"]) or ("价格" in r["name"]) for r in rows):
        return "price", True
    votes: Dict[str, int] = {}
    for r in rows:
        votes[_classify(r["name"])] = votes.get(_classify(r["name"]), 0) + 1
    if not votes:
        return "technical", False
    top = max(votes.items(), key=lambda kv: kv[1])
    tied = [k for k, v in votes.items() if v == top[1]]
    if len(tied) == 1:
        return top[0], True
    # 平票：用合计金额粗判（60/15/25 是最常见的百分制分布）
    return top[0], False


def _extract_scores_precise(tables: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for t in tables:
        cat, certain = _pick_category(t["rows"])
        for r in t["rows"]:
            items.append({
                "name": r["name"], "points": r["points"], "category": cat,
                "rule": r["rule"], "materials": r["materials"],
                "locator": r["locator"], "confidence": 0.9 if certain else 0.5,
                "status": "ok" if certain else "pending",
                "table": t["table"], "table_total": t["total"],
            })
    return items


def _extract_scores_from_xlsx(raw_text: str) -> List[Dict[str, Any]]:
    """xlsx：按表头定位分值列，逐行取值；不含分值的行不当评分项。"""
    out: List[Dict[str, Any]] = []
    score_idx: Optional[int] = None
    name_idx: Optional[int] = None
    header_seen = False
    for line in raw_text.splitlines():
        cells = [c.strip() for c in line.split("|")]
        if not any(cells):
            continue
        joined = " ".join(cells)
        if "分值" in joined and (any("评审项目" in c or "评分项目" in c for c in cells)):
            score_idx = next(i for i, c in enumerate(cells) if "分值" in c)
            name_idx = next((i for i, c in enumerate(cells)
                             if "评审项目" in c or "评分项目" in c), 1)
            header_seen = True
            continue
        if not header_seen or score_idx is None:
            continue
        if max(score_idx, name_idx or 0) >= len(cells):
            continue
        raw_score = cells[score_idx]
        if not re.fullmatch(r"\d{1,3}(?:\.\d{1,2})?", raw_score):
            continue
        name = cells[name_idx or 1]
        if not name or any(w in name for w in ("合计", "小计", "总分")):
            continue
        out.append({"name": name[:30], "points": float(raw_score),
                    "category": _classify(name), "rule": line[:400],
                    "materials": "", "locator": "xlsx:row",
                    "confidence": 0.8, "status": "ok"})
    return out


def _dedupe_scores(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: Dict[Tuple[str, float], Dict[str, Any]] = {}
    for it in items:
        key = (it["name"].replace(" ", ""), it["points"])
        if key not in seen:
            seen[key] = it
    return list(seen.values())


def _extract_equipment(raw_text: str) -> List[Dict[str, Any]]:
    rows = []
    for idx, line in enumerate(raw_text.splitlines(), start=1):
        line = re.sub(r"^\[[^\]]+\]\s*", "", line)
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 3:
            continue
        if not re.fullmatch(r"\d{1,3}", cells[0] or ""):
            continue
        qty = next((c for c in cells[1:4] if re.fullmatch(r"\d{1,5}", c)), None)
        if not qty:
            continue
        name = next((c for c in cells[1:4] if c and c != qty and not c.isdigit()), "")
        if not name:
            continue
        rows.append({"no": int(cells[0]), "name": name[:60], "quantity": qty,
                     "unit": "", "params": " | ".join(cells)[:400],
                     "locator": f"row:{idx}"})
    return rows


def parse_session(db: Session, tenant_id: int, session_id: int) -> Dict[str, Any]:
    session = _own_session(db, tenant_id, session_id)
    sources = (db.query(ImportSource)
               .filter(ImportSource.session_id == session.id)
               .order_by(ImportSource.id).all())
    if not sources:
        raise ValueError("会话中还没有任何来源，无法解析")

    combined = "\n".join(s.raw_text or "" for s in sources)

    # 租户 scoped 会话禁止 Core bulk 写：逐对象删除（护栏会拦 query().delete()）
    for stale in (db.query(ImportField)
                  .filter(ImportField.session_id == session.id,
                          ImportField.tenant_id == tenant_id).all()):
        db.delete(stale)
    db.flush()

    fields: List[ImportField] = []

    def put(field: str, value: str, source_id: Optional[int], locator: str,
            confidence: float, status: str = "auto") -> None:
        fields.append(ImportField(
            tenant_id=tenant_id, session_id=session.id, field=field,
            value=value, source_id=source_id, locator=locator,
            confidence=confidence, status=status, updated_at=_now()))

    # 1) 基本信息：逐来源各跑一次，用于识别冲突
    per_source: Dict[str, List[Tuple[int, str]]] = {k: [] for k, _ in BASIC_FIELDS}
    KEYMAP = {"name": "project_name", "project_code": "project_code",
              "tenderer": "tenderer", "agency": "agency", "budget": "budget",
              "bid_ceiling": "bid_ceiling", "deadline": "deadline"}
    for src in sources:
        res = parse_project_basic_info(src.raw_text or "") or {}
        info = res.get("fields") or {}
        for pkey, out_key in KEYMAP.items():
            val = info.get(pkey)
            if val in (None, "", 0):
                continue
            text_val = f"{val} 万元" if pkey in ("budget", "bid_ceiling") else str(val).strip()
            per_source[out_key].append((src.id, text_val))
    for key, _label in BASIC_FIELDS:
        vals = per_source[key]
        if not vals:
            put(key, "", None, "", 0.0, "missing")
            continue
        distinct = {v for _, v in vals}
        if len(distinct) > 1:
            for sid, val in vals:
                put(key, val, sid, "多来源", 0.5, "conflict")
        else:
            sid, val = vals[0]
            put(key, val, sid, "parser", 0.8)

    # 2) 评分项
    scores: List[Dict[str, Any]] = []
    table_checks: List[Dict[str, Any]] = []
    for src in sources:
        stats = json.loads(src.stats_json or "{}")
        tables = stats.get("score_tables") or []
        if tables:
            items = _extract_scores_precise(tables)
            for t in tables:
                got = round(sum(r["points"] for r in t["rows"]), 2)
                table_checks.append({
                    "source_id": src.id, "table": t["table"],
                    "declared_total": t["total"], "sum": got,
                    "ok": t["total"] is None or abs(got - float(t["total"])) < 1e-6,
                })
            scores.extend(items)
        if src.kind == "xlsx":
            scores.extend(_extract_scores_from_xlsx(src.raw_text or ""))
    scores = _dedupe_scores(scores)
    if scores:
        payload = json.dumps(scores, ensure_ascii=False)
        put("score_items", payload, None, "多来源汇总", 0.7)
        put("score_checks", json.dumps(table_checks, ensure_ascii=False),
            None, "合计校验", 0.9)
    else:
        put("score_items", "", None, "", 0.0, "missing")

    # 3) 设备/技术要求
    equip: List[Dict[str, Any]] = []
    for src in sources:
        if src.kind == "xlsx":
            equip.extend(_extract_equipment(src.raw_text or ""))
    if equip:
        put("equipment_items", json.dumps(equip, ensure_ascii=False), None,
            "xlsx 行解析", 0.6)
    else:
        put("equipment_items", "", None, "", 0.0, "missing")

    # 4) 长文本类字段（整份汇总，供人工编辑）
    put("combined_text", combined[:MAX_TEXT], sources[0].id, "全部来源合并", 0.9)
    for key, _label in TEXT_FIELDS:
        put(key, "", None, "", 0.0, "missing")

    db.add_all(fields)
    session.status = "parsed"
    db.commit()
    return preview(db, tenant_id, session.id)


# ---------------------------------------------------------------- 预览

def preview(db: Session, tenant_id: int, session_id: int) -> Dict[str, Any]:
    # 已提交的会话仍要能读（工作台回看），只有「加来源/重新解析」才禁止
    session = (db.query(ImportSession)
               .filter(ImportSession.id == session_id,
                       ImportSession.tenant_id == tenant_id).first())
    if session is None:
        raise LookupError("导入会话不存在或不属于当前租户")
    sources = (db.query(ImportSource)
               .filter(ImportSource.session_id == session.id)
               .order_by(ImportSource.id).all())
    fields = (db.query(ImportField)
              .filter(ImportField.session_id == session.id)
              .order_by(ImportField.field, ImportField.id).all())
    by_field: Dict[str, List[Dict[str, Any]]] = {}
    for f in fields:
        by_field.setdefault(f.field, []).append({
            "id": f.id, "value": f.value, "source_id": f.source_id,
            "locator": f.locator, "confidence": f.confidence, "status": f.status,
        })
    scores = json.loads(by_field.get("score_items", [{}])[0].get("value") or "[]")
    checks = json.loads(by_field.get("score_checks", [{}])[0].get("value") or "[]")
    equip = json.loads(by_field.get("equipment_items", [{}])[0].get("value") or "[]")
    totals: Dict[str, float] = {}
    for it in scores:
        totals[it["category"]] = round(totals.get(it["category"], 0) + it["points"], 2)
    return {
        "session": {"id": session.id, "status": session.status,
                    "committed_project_id": session.committed_project_id},
        "sources": [{"id": s.id, "filename": s.filename, "kind": s.kind,
                     "sha256": s.sha256, "size": s.size, "text_len": s.text_len,
                     "stored_path": s.stored_path,
                     "stats": json.loads(s.stats_json or "{}")} for s in sources],
        "fields": by_field,
        "score_items": scores,
        "score_totals": totals,
        "equipment": equip,
        "score_checks": checks,
        "pending_scores": [s_ for s_ in scores if s_.get("status") == "pending"],
        "conflicts": [k for k, v in by_field.items()
                      if any(x["status"] == "conflict" for x in v)],
        "missing": [k for k, v in by_field.items()
                    if all(x["status"] == "missing" for x in v)],
    }


def patch_field(db: Session, tenant_id: int, field_id: int, *,
                value: Optional[str] = None, status: str = "manual") -> Dict[str, Any]:
    row = (db.query(ImportField)
           .filter(ImportField.id == field_id,
                   ImportField.tenant_id == tenant_id).first())
    if row is None:
        raise LookupError("字段不存在或不属于当前租户")
    if value is not None:
        row.value = value
    if status not in ("auto", "manual", "conflict", "missing"):
        raise ValueError("非法状态")
    row.status = status
    row.updated_at = _now()
    # 人工确认某字段后，同会话同字段的其它冲突项收敛为已确认
    if status == "manual":
        siblings = (db.query(ImportField)
                    .filter(ImportField.session_id == row.session_id,
                            ImportField.field == row.field,
                            ImportField.id != row.id).all())
        for sib in siblings:
            sib.status = "manual"
    db.commit()
    return {"id": row.id, "field": row.field, "value": row.value, "status": row.status}


# ---------------------------------------------------------------- 提交

CATEGORY_LABEL = {"technical": "技术评分", "commercial": "商务评分", "price": "价格评分"}


def commit_session(db: Session, tenant_id: int, session_id: int, *,
                   overrides: Optional[Dict[str, str]] = None,
                   user=None) -> Dict[str, Any]:
    session = (db.query(ImportSession)
               .filter(ImportSession.id == session_id,
                       ImportSession.tenant_id == tenant_id).first())
    if session is None:
        raise LookupError("导入会话不存在或不属于当前租户")

    if session.status == "committed" and session.committed_project_id:
        return {"project_id": session.committed_project_id, "idempotent": True}

    data = preview(db, tenant_id, session_id)
    conflicts = data["conflicts"]
    values: Dict[str, str] = {}
    for field, rows in data["fields"].items():
        manual = [r for r in rows if r["status"] == "manual"]
        chosen = manual[0] if manual else rows[0]
        values[field] = chosen["value"] or ""
    if overrides:
        values.update({k: v for k, v in overrides.items() if v is not None})

    remaining = []
    for field in conflicts:
        rows = data["fields"][field]
        if not any(r["status"] == "manual" for r in rows) and not (overrides or {}).get(field):
            remaining.append(field)
    if remaining:
        raise ValueError(f"存在未解决的来源冲突：{', '.join(remaining)}")

    name = (values.get("project_name") or "").strip()
    if not name:
        raise ValueError("项目名称缺失，无法创建项目")
    code = (values.get("project_code") or "").strip()

    try:
        legacy = Project(tenant_id=tenant_id, name=name,
                         tenderer=values.get("tenderer") or "",
                         description=(values.get("combined_text") or "")[:2000])
        db.add(legacy)
        db.flush()

        biz = BizProject(tenant_id=tenant_id, name=name, code=code or None,
                         description=(values.get("background") or "")[:2000])
        db.add(biz)
        db.flush()

        db.add(CanonicalEntityLink(
            tenant_id=tenant_id, legacy_type="project", legacy_id=legacy.id,
            canonical_type="biz_project", canonical_id=biz.id,
            link_source="manual",
            evidence=f"import_session:{session.id}; sha={data['sources'][0]['sha256'][:16]}",
            created_by=session.created_by, created_at=_now()))

        tender = Tender(tenant_id=tenant_id, biz_project_id=biz.id, code=code or None,
                        title=name, tenderer=values.get("tenderer") or None,
                        agency=values.get("agency") or None,
                        budget=_num(values.get("budget")))
        db.add(tender)
        db.flush()

        for src in data["sources"]:
            db.add(TenderDocument(
                tenant_id=tenant_id, tender_id=tender.id,
                title=src["filename"], file_type=src["kind"], status="parsed",
                content=(src.get("stored_path") or "")[:2000], uploaded_at=_now()))

        scores = data["score_items"]
        by_cat: Dict[str, List[Dict[str, Any]]] = {}
        for it in scores:
            by_cat.setdefault(it["category"], []).append(it)
        card_ids: Dict[str, int] = {}
        for cat, items in by_cat.items():
            total = round(sum(i["points"] for i in items), 2)
            card = ScoreCard(tenant_id=tenant_id, tender_id=tender.id,
                             name=f"{CATEGORY_LABEL.get(cat, cat)}（导入）",
                             description="由招标资料导入自动生成，需人工复核",
                             total_score=total, status="draft", created_at=_now())
            db.add(card)
            db.flush()
            card_ids[cat] = card.id
            for it in items:
                # 评分细则落 Requirement，评分项通过 requirement_id 引用（保留原文可追溯）
                req = Requirement(
                    tenant_id=tenant_id, tender_id=tender.id, category=cat,
                    name=it["name"][:200],
                    content=(it.get("rule") or "")[:2000],
                    requirement_type="must")
                db.add(req)
                db.flush()
                db.add(BizScoreItem(
                    tenant_id=tenant_id, score_card_id=card.id,
                    requirement_id=req.id, category=cat,
                    name=it["name"][:200],
                    weight=float(it["points"]) / 100.0,
                    max_score=float(it["points"])))

        for eq in data["equipment"]:
            db.add(Requirement(
                tenant_id=tenant_id, tender_id=tender.id,
                category="technical", name=eq["name"][:200],
                content=(eq.get("params") or "")[:2000],
                requirement_type="must"))

        session.status = "committed"
        session.committed_project_id = biz.id
        session.committed_at = _now()
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {"project_id": biz.id, "legacy_project_id": legacy.id,
            "tender_id": tender.id, "score_cards": card_ids,
            "score_items": len(scores), "equipment": len(data["equipment"]),
            "idempotent": False}


def _num(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    m = re.search(r"[\d,]+(?:\.\d+)?", str(raw).replace("，", ","))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None
