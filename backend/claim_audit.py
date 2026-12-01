"""方案事实与承诺核验（AI_AUTHORING_QUALITY_01 · 第 2 项）。

只做「找出来 + 逐条留状态」，不判断真假：
* 识别对外承诺（7×24、到场时限、质保年限、免费服务、交付期、本地化）
* 识别需证据的事实（检测报告、认证、业绩、型号、人员）
* 每条给出类别、原文片段、风险等级；用户逐条标 已核实 / 待核实 / 已删除
* 状态落库，重复识别命中同一条不重复建记录
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from models import ClaimAudit, WorkbenchTask

RULES = [
    ("响应承诺", "high", re.compile(r"7\s*[×xX]\s*24|全天候|全年无休")),
    ("时限承诺", "high", re.compile(r"\d+\s*(?:小时|分钟|工作日)\s*(?:内)?\s*(?:到场|响应|上门|修复|解决|到货|交货)")),
    ("质保承诺", "high", re.compile(r"(?:质保|保修)\s*(?:\d+|三|五|两|一)\s*年|终身(?:免费)?(?:维护|保修|质保)")),
    ("免费服务", "high", re.compile(r"免费(?:提供|更换|升级|维护|培训|巡检)")),
    ("交付期承诺", "high", re.compile(r"\d+\s*个?\s*工作日\s*(?:内)?\s*(?:完成|交付|实施|上线)")),
    ("本地化承诺", "medium", re.compile(r"本地(?:备件库|服务网点|驻场|化服务)")),
    ("检测/报告", "medium", re.compile(r"CNAS|CMA|检测报告|第三方检测|型式试验")),
    ("认证资质", "medium", re.compile(r"ISO\s*\d{4,5}|3C\s*认证|CMMI|等保\s*\d?\s*级|信息安全等级")),
    ("业绩", "medium", re.compile(r"(?:同类|类似)\s*项目\s*\d+\s*个|合同金额|中标金额|业绩")),
    ("产品型号", "medium", re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,}[-\s]?[A-Z]?\d{2,}(?![A-Za-z0-9])")),
    ("人员配置", "medium", re.compile(r"\d+\s*名\s*(?:工程师|技术人员|项目经理)|持证上岗")),
]

SENT_SPLIT = re.compile(r"[。；;\n]")


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in SENT_SPLIT.split(text or "") if s.strip()]


def extract_claims(text: str) -> List[Dict[str, Any]]:
    """从方案正文抽取承诺与事实条目。"""
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for sent in _sentences(text):
        for category, level, pat in RULES:
            m = pat.search(sent)
            if not m:
                continue
            snippet = sent if len(sent) <= 120 else sent[:120]
            key = hashlib.sha256(f"{category}|{snippet}".encode()).hexdigest()[:16]
            if key in seen:
                continue
            seen.add(key)
            out.append({"claim_hash": key, "category": category,
                        "level": level, "matched": m.group(0),
                        "text": snippet})
    out.sort(key=lambda x: (x["level"] != "high", x["category"]))
    return out


def analyze_task(db: Session, tenant_id: int, task_id: int) -> Dict[str, Any]:
    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.id == task_id,
                    WorkbenchTask.tenant_id == tenant_id).first())
    if task is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    claims = extract_claims(task.content or "")
    rows = {r.claim_hash: r for r in
            (db.query(ClaimAudit)
             .filter(ClaimAudit.tenant_id == tenant_id,
                     ClaimAudit.task_id == task_id).all())}
    for c in claims:
        r = rows.get(c["claim_hash"])
        c["status"] = r.status if r else "pending"
        c["note"] = r.note if r else ""
        c["decided_by"] = r.decided_by if r else ""
        c["decided_at"] = r.decided_at if r else ""
    counts = {"pending": 0, "verified": 0, "removed": 0}
    for c in claims:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    return {"task_id": task_id, "title": task.title,
            "task_status": task.status,
            "claims": claims, "summary": counts,
            "high_risk": sum(1 for c in claims if c["level"] == "high"),
            "note": "高风险的对外承诺（响应/质保/免费）必须人工核实后再对外表述。"}


def set_status(db: Session, tenant_id: int, task_id: int, *,
               claim_hash: str, status: str, note: str = "", user=None,
               claim_text: str = "", category: str = "") -> Dict[str, Any]:
    if status not in ("pending", "verified", "removed"):
        raise ValueError("status 只能是 pending/verified/removed")
    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.id == task_id,
                    WorkbenchTask.tenant_id == tenant_id).first())
    if task is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    row = (db.query(ClaimAudit)
           .filter(ClaimAudit.tenant_id == tenant_id,
                   ClaimAudit.task_id == task_id,
                   ClaimAudit.claim_hash == claim_hash).first())
    if row is None:
        row = ClaimAudit(tenant_id=tenant_id, project_id=task.biz_project_id or 0,
                         task_id=task_id, claim_hash=claim_hash,
                         claim_text=claim_text, category=category)
        db.add(row)
    row.status = status
    row.note = note
    row.decided_by = getattr(user, "username", "") or ""
    from datetime import datetime
    row.decided_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    db.commit()
    return {"claim_hash": claim_hash, "status": row.status,
            "decided_by": row.decided_by, "decided_at": row.decided_at}


def brief(result: Dict[str, Any]) -> str:
    lines = [f"核验清单：{result['title']}",
             f"待核实 {result['summary']['pending']} / 已核实 {result['summary']['verified']} / "
             f"已删除 {result['summary']['removed']}（高风险 {result['high_risk']} 条）", ""]
    for c in result["claims"]:
        if c.get("status") == "verified":
            continue
        lines.append(f"[{c['level']}][{c['category']}] {c['text']}")
    return "\n".join(lines)
