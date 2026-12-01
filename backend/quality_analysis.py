"""评分点逐条覆盖分析（AI_AUTHORING_QUALITY_01 · 第 1 项）。

纯规则、可复核：
* 把招标评分细则拆成「条款」，逐条与我方方案正文比对；
* 用中文 2-gram + 数字/单位 做重合度，分 已覆盖 / 部分覆盖 / 未覆盖 / 待确认；
* 不推断、不补写，只报告"哪条没写到"。

阈值可调（环境变量 QUALITY_COVER / QUALITY_PARTIAL），默认 0.60 / 0.30。
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Set

from sqlalchemy.orm import Session

from models import BizProject, BizScoreItem, Requirement, WorkbenchChapter, WorkbenchTask

COVER = float(os.environ.get("QUALITY_COVER", "0.60"))
PARTIAL = float(os.environ.get("QUALITY_PARTIAL", "0.30"))

STOP = set("的 了 和 与 及 或 应 需 必须 提供 满足 要求 相关 内容 进行 具备 具有 以及 并 且 等 中 上 下 为 是 有 无 可 能 按 照 对 于 该 其 此 一 二 三 四 五".split())
CJK = re.compile(r"[\u4e00-\u9fa5]+")
NUM = re.compile(r"\d+(?:\.\d+)?")
RATE = re.compile(r"\d+\s*[×xX]\s*\d+")
SCORE_NUM = re.compile(r"[（(]?\s*\d+(?:\.\d+)?\s*分\s*[）)]?")
LEAD_NUM = re.compile(r"^\s*\d{1,2}\s*[.、)）]\s*")
CLAUSE_SPLIT = re.compile(r"[。；;\n]+|(?<=[）)])\s*(?=\d{1,2}[.、])|(?=\d{1,2}[.、])")


def tokens(text: str) -> Set[str]:
    out: Set[str] = set()
    body = LEAD_NUM.sub("", (text or "").strip())
    out.update(r.replace(" ", "") for r in RATE.findall(body))
    body = SCORE_NUM.sub(" ", body)          # 分值数字不参与"内容一致性"判断
    for run in CJK.findall(body):
        if len(run) <= 2:
            if run not in STOP:
                out.add(run)
        else:
            for i in range(len(run) - 1):
                gram = run[i:i + 2]
                if gram not in STOP:
                    out.add(gram)
    out.update(NUM.findall(body))
    return out


def split_clauses(text: str, limit: int = 40) -> List[str]:
    """把评分细则拆成可核对的条款，去重并限长。"""
    raw = re.sub(r"\s+", " ", (text or "")).strip()
    if not raw:
        return []
    parts = CLAUSE_SPLIT.split(raw)
    out: List[str] = []
    seen: Set[str] = set()
    for p in parts:
        s = p.strip(" 　:：-—、")
        if len(s) < 6:
            continue
        if len(s) > 120:
            s = s[:120]
        key = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(s)
        if len(out) >= limit:
            break
    return out


def _snippet(text: str, terms: Set[str]) -> str:
    for t in terms:
        idx = text.find(t)
        if idx >= 0:
            start = max(0, idx - 20)
            return text[start:start + 60].replace("\n", " ")
    return ""


def analyze_text(requirement: str, proposal: str, limit: int = 40) -> Dict[str, Any]:
    """单评分点：条款级覆盖。"""
    clauses = split_clauses(requirement, limit)
    prop_tokens = tokens(proposal)
    prop_text = (proposal or "")
    rows = []
    counts = {"covered": 0, "partial": 0, "missing": 0, "pending": 0}
    for c in clauses:
        ct = tokens(c)
        if not ct:
            continue
        hit = ct & prop_tokens
        ratio = len(hit) / len(ct)
        clause_body = SCORE_NUM.sub(" ", LEAD_NUM.sub("", c))
        has_digit = bool(NUM.search(clause_body))
        digit_hit = bool(set(NUM.findall(clause_body)) &
                         set(NUM.findall(SCORE_NUM.sub(" ", prop_text))))
        if "待确认" in prop_text and ratio < COVER:
            status = "pending"
        elif ratio >= COVER and (not has_digit or digit_hit):
            status = "covered"
        elif ratio >= PARTIAL:
            status = "partial"
        else:
            status = "missing"
        counts[status] += 1
        rows.append({
            "clause": c,
            "status": status,
            "ratio": round(ratio, 3),
            "matched": sorted(hit)[:8],
            "missing_terms": sorted(ct - prop_tokens)[:8],
            "evidence": _snippet(prop_text, hit if hit else set()),
            "digit_mismatch": has_digit and not digit_hit,
        })
    total = max(len(rows), 1)
    return {
        "clauses": rows,
        "summary": counts,
        "coverage_ratio": round((counts["covered"] + counts["partial"] * 0.5) / total, 3),
        "thresholds": {"covered": COVER, "partial": PARTIAL},
        "clause_count": len(rows),
    }


def _proposal_for_item(db: Session, tenant_id: int, project_id: int,
                       item_id: int) -> str:
    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.tenant_id == tenant_id,
                    WorkbenchTask.biz_project_id == project_id,
                    WorkbenchTask.score_item_id == item_id).first())
    if task is not None and (task.content or "").strip():
        return task.content or ""
    ch = (db.query(WorkbenchChapter)
          .filter(WorkbenchChapter.tenant_id == tenant_id,
                  WorkbenchChapter.biz_project_id == project_id,
                  WorkbenchChapter.name.in_(
                      db.query(BizScoreItem.name)
                      .filter(BizScoreItem.id == item_id))).first())
    return (ch.focus or "") if ch is not None else ""


def analyze_item(db: Session, tenant_id: int, project_id: int,
                 item_id: int) -> Dict[str, Any]:
    item = (db.query(BizScoreItem)
            .filter(BizScoreItem.id == item_id,
                    BizScoreItem.tenant_id == tenant_id).first())
    if item is None:
        raise LookupError("评分项不存在或不属于当前租户")
    req_text = ""
    if item.requirement_id:
        req = (db.query(Requirement)
               .filter(Requirement.id == item.requirement_id,
                       Requirement.tenant_id == tenant_id).first())
        req_text = (req.content if req else "") or ""
    proposal = _proposal_for_item(db, tenant_id, project_id, item_id)
    result = analyze_text(req_text, proposal)
    result.update({"item": {"id": item.id, "name": item.name,
                            "max_score": float(item.max_score or 0)},
                   "has_proposal": bool(proposal.strip())})
    return result


def analyze_project(db: Session, tenant_id: int, project_id: int) -> Dict[str, Any]:
    project = (db.query(BizProject)
               .filter(BizProject.id == project_id,
                       BizProject.tenant_id == tenant_id).first())
    if project is None:
        raise LookupError("项目不存在或不属于当前租户")
    tasks = (db.query(WorkbenchTask)
             .filter(WorkbenchTask.tenant_id == tenant_id,
                     WorkbenchTask.biz_project_id == project_id,
                     WorkbenchTask.score_item_id.isnot(None)).all())
    items = []
    for t in tasks:
        if not (t.content or "").strip():
            items.append({"item_id": t.score_item_id, "title": t.title,
                          "status": "empty", "coverage_ratio": 0,
                          "summary": {"covered": 0, "partial": 0, "missing": 0,
                                      "pending": 0}, "clauses": []})
            continue
        r = analyze_item(db, tenant_id, project_id, t.score_item_id)
        items.append({"item_id": t.score_item_id,
                      "title": r["item"]["name"],
                      "max_score": r["item"]["max_score"],
                      "status": "analyzed",
                      "coverage_ratio": r["coverage_ratio"],
                      "summary": r["summary"],
                      "clauses": [c for c in r["clauses"] if c["status"] != "covered"][:10]})
    items.sort(key=lambda x: x["coverage_ratio"])
    return {"project": {"id": project.id, "name": project.name},
            "items": items,
            "note": "按条款重合度计算，低分项优先补写；未覆盖项不代表招标方否决。"}


def missing_brief(result: Dict[str, Any]) -> str:
    """把未覆盖条款整理成可直接复制的补写清单。"""
    lines = [f"评分点：{result['item']['name']}（{result['item']['max_score']} 分）",
             f"覆盖率：{result['coverage_ratio'] * 100:.1f}%（"
             f"已覆盖 {result['summary']['covered']} / 部分 {result['summary']['partial']} / "
             f"未覆盖 {result['summary']['missing']}）", ""]
    for c in result["clauses"]:
        if c["status"] == "covered":
            continue
        lines.append(f"[{c['status']}] {c['clause']}")
        if c["missing_terms"]:
            lines.append(f"    缺关键词：{'、'.join(c['missing_terms'][:6])}")
    return "\n".join(lines)
