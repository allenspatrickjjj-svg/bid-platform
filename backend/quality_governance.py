"""质量预警与整改闭环（AI_QUALITY_DASHBOARD_02）。

复用 quality_snapshots / quality_overrides / 九维评分，不重造评分引擎。
预警来源 = 每个任务「最新一次」快照的维度与问题清单；整改状态单独落库，
按 alert_key（任务+维度+问题文本哈希）与后续评分关联，因此同一问题改了之后
会从「未解决」变为「已解决」，而历史快照一条不动。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import quality_analysis as qa
from models import (BizProject, QualityOverride, QualitySnapshot,
                    RemediationTask, WorkbenchTask)

CATEGORY_BY_DIM = {
    "评分要求覆盖": "技术风险",
    "技术参数响应完整性": "技术风险",
    "商务服务承诺完整性": "商务风险",
    "证据与原文一致性": "真实性风险",
    "未经证实的承诺": "真实性风险",
    "旧项目专有残留": "真实性风险",
    "章节结构合理性": "内容质量",
    "方案内容针对性": "内容质量",
    "空泛与重复内容": "内容质量",
}

LEVEL_BY_DIM = {
    "评分要求覆盖": "high",
    "技术参数响应完整性": "high",
    "未经证实的承诺": "high",
    "旧项目专有残留": "high",
}


def _key(task_id: int, dim: str, text: str) -> str:
    return hashlib.sha256(f"{task_id}|{dim}|{text[:80]}".encode()).hexdigest()[:20]


def _latest(db: Session, tenant_id: int, task_ids: List[int]) -> Dict[int, QualitySnapshot]:
    if not task_ids:
        return {}
    rows = (db.query(QualitySnapshot)
            .filter(QualitySnapshot.tenant_id == tenant_id,
                    QualitySnapshot.task_id.in_(task_ids))
            .order_by(QualitySnapshot.id).all())
    latest: Dict[int, QualitySnapshot] = {}
    for r in rows:
        latest[r.task_id] = r
    return latest


def build_alerts(db: Session, tenant_id: int, *, project_id: Optional[int] = None,
                 category: Optional[str] = None, grade: Optional[str] = None,
                 status: Optional[str] = None) -> Dict[str, Any]:
    """汇总当前预警：每个任务最新快照的维度扣分与问题。"""
    q = db.query(WorkbenchTask).filter(WorkbenchTask.tenant_id == tenant_id)
    if project_id:
        q = q.filter(WorkbenchTask.biz_project_id == project_id)
    tasks = q.all()
    latest = _latest(db, tenant_id, [t.id for t in tasks])
    rems = {(r.task_id, r.alert_key): r for r in
            (db.query(RemediationTask)
             .filter(RemediationTask.tenant_id == tenant_id).all())}
    projects = {p.id: p.name for p in
                (db.query(BizProject)
                 .filter(BizProject.tenant_id == tenant_id).all())}

    alerts: List[Dict[str, Any]] = []
    for t in tasks:
        snap = latest.get(t.id)
        if snap is None:
            alerts.append({
                "alert_key": _key(t.id, "正文", "未评分"),
                "task_id": t.id, "project_id": t.biz_project_id,
                "project": projects.get(t.biz_project_id or 0, ""),
                "task": t.title, "category": "质量等级", "level": "medium",
                "title": "尚未评分", "detail": "该任务还没有质量评分记录",
                "suggestion": "先执行一次质量评分", "score": None, "grade": None,
                "task_version": t.version, "scored_at": "",
                "status": (rems.get((t.id, _key(t.id, "正文", "未评分"))).status
                           if rems.get((t.id, _key(t.id, "正文", "未评分"))) else "pending"),
                "remediation_id": (rems[(t.id, _key(t.id, "正文", "未评分"))].id
                                   if (t.id, _key(t.id, "正文", "未评分")) in rems else None),
            })
            continue

        dims = json.loads(snap.dimensions_json or "[]")
        issues = json.loads(snap.issues_json or "[]")

        # A. 质量等级预警
        if snap.score < qa.MIN_SCORE or snap.grade in ("待完善", "不合格"):
            k = _key(t.id, "质量等级", f"{snap.grade}")
            rem = rems.get((t.id, k))
            alerts.append({
                "alert_key": k, "task_id": t.id, "project_id": t.biz_project_id,
                "project": projects.get(t.biz_project_id or 0, ""),
                "task": t.title, "category": "质量等级",
                "level": "high" if snap.score < qa.MIN_SCORE else "medium",
                "title": f"质量分 {snap.score}（{snap.grade}）",
                "detail": f"低于阈值 {qa.MIN_SCORE}" if snap.score < qa.MIN_SCORE else "待完善",
                "suggestion": "按问题清单逐条补写后重新评分",
                "score": snap.score, "grade": snap.grade,
                "task_version": snap.task_version, "scored_at": snap.created_at,
                "status": rem.status if rem else "pending",
                "remediation_id": rem.id if rem else None,
            })

        # B/C/D. 维度与问题预警
        for d in dims:
            ratio = (d["score"] / d["max"]) if d.get("max") else 1.0
            if ratio >= 0.6:
                continue
            cat = CATEGORY_BY_DIM.get(d["name"], "内容质量")
            k = _key(t.id, d["name"], d.get("reason", ""))
            rem = rems.get((t.id, k))
            alerts.append({
                "alert_key": k, "task_id": t.id, "project_id": t.biz_project_id,
                "project": projects.get(t.biz_project_id or 0, ""),
                "task": t.title, "category": cat,
                "level": LEVEL_BY_DIM.get(d["name"], "medium"),
                "title": f"{d['name']} {d['score']}/{d['max']}",
                "detail": d.get("reason", ""),
                "suggestion": d.get("suggestion", ""),
                "score": snap.score, "grade": snap.grade,
                "task_version": snap.task_version, "scored_at": snap.created_at,
                "status": rem.status if rem else "pending",
                "remediation_id": rem.id if rem else None,
            })
        for i in issues:
            cat = CATEGORY_BY_DIM.get(i.get("dim", ""), "内容质量")
            k = _key(t.id, i.get("dim", ""), i.get("text", ""))
            rem = rems.get((t.id, k))
            alerts.append({
                "alert_key": k, "task_id": t.id, "project_id": t.biz_project_id,
                "project": projects.get(t.biz_project_id or 0, ""),
                "task": t.title, "category": cat,
                "level": "high" if i.get("kind") in ("确认不符合",) else "medium",
                "title": i.get("kind") or "问题",
                "detail": i.get("text", ""),
                "suggestion": i.get("suggestion", ""),
                "score": snap.score, "grade": snap.grade,
                "task_version": snap.task_version, "scored_at": snap.created_at,
                "status": rem.status if rem else "pending",
                "remediation_id": rem.id if rem else None,
            })

    # 去重（同 key 取最严重）
    uniq: Dict[str, Dict[str, Any]] = {}
    order = {"high": 0, "medium": 1, "low": 2}
    for a in alerts:
        cur = uniq.get(a["alert_key"])
        if cur is None or order.get(a["level"], 9) < order.get(cur["level"], 9):
            uniq[a["alert_key"]] = a
    rows = list(uniq.values())
    if category:
        rows = [r for r in rows if r["category"] == category]
    if grade:
        rows = [r for r in rows if r.get("grade") == grade]
    if status:
        rows = [r for r in rows if r["status"] == status]
    rows.sort(key=lambda r: (order.get(r["level"], 9), r["category"], r["task"]))

    counts: Dict[str, int] = {}
    for r in list(uniq.values()):
        counts[r["category"]] = counts.get(r["category"], 0) + 1
    status_counts: Dict[str, int] = {}
    for r in list(uniq.values()):
        status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
    return {"alerts": rows, "total": len(rows),
            "by_category": counts, "by_status": status_counts,
            "threshold": qa.MIN_SCORE,
            "note": "预警来自每个任务最新一次评分；缺少证据只标「证据缺失」，不判定事实不符。"}


def upsert_remediation(db: Session, tenant_id: int, *, task_id: int,
                       alert_key: str, title: str = "", detail: str = "",
                       suggestion: str = "", category: str = "",
                       level: str = "medium", status: str = "pending",
                       note: str = "", assignee: str = "", user=None) -> Dict[str, Any]:
    if status not in ("pending", "in_progress", "done"):
        raise ValueError("status 只能是 pending/in_progress/done")
    task = (db.query(WorkbenchTask)
            .filter(WorkbenchTask.id == task_id,
                    WorkbenchTask.tenant_id == tenant_id).first())
    if task is None:
        raise LookupError("编写任务不存在或不属于当前租户")
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    row = (db.query(RemediationTask)
           .filter(RemediationTask.tenant_id == tenant_id,
                   RemediationTask.task_id == task_id,
                   RemediationTask.alert_key == alert_key).first())
    if row is None:
        row = RemediationTask(tenant_id=tenant_id, project_id=task.biz_project_id or 0,
                              task_id=task_id, alert_key=alert_key,
                              category=category, level=level, title=title,
                              detail=detail, suggestion=suggestion,
                              status=status, note=note, assignee=assignee,
                              created_by=getattr(user, "username", "") or "",
                              created_at=now, updated_at=now)
        db.add(row)
    else:
        row.status = status
        if note:
            row.note = note
        if assignee:
            row.assignee = assignee
        row.updated_at = now
    db.commit()
    return {"id": row.id, "task_id": task_id, "alert_key": alert_key,
            "status": row.status, "note": row.note, "assignee": row.assignee,
            "updated_at": row.updated_at}


def compare(db: Session, tenant_id: int, task_id: int, *,
            from_id: Optional[int] = None, to_id: Optional[int] = None) -> Dict[str, Any]:
    """整改前后对比：取两个快照比较维度与问题变化。"""
    rows = (db.query(QualitySnapshot)
            .filter(QualitySnapshot.tenant_id == tenant_id,
                    QualitySnapshot.task_id == task_id)
            .order_by(QualitySnapshot.id).all())
    if not rows:
        return {"task_id": task_id, "from": None, "to": None,
                "note": "该任务还没有评分快照"}
    to_s = next((r for r in rows if r.id == to_id), rows[-1])
    older = [r for r in rows if r.id < to_s.id]
    from_s = next((r for r in older if r.id == from_id), older[-1] if older else to_s)

    def dims(s):
        return {d["name"]: d["score"] for d in json.loads(s.dimensions_json or "[]")}

    def issues(s):
        return {i.get("text", ""): i for i in json.loads(s.issues_json or "[]")}

    d_from, d_to = dims(from_s), dims(to_s)
    i_from, i_to = issues(from_s), issues(to_s)
    resolved = [t for t in i_from if t not in i_to]
    added = [t for t in i_to if t not in i_from]
    remain = [t for t in i_to if t in i_from]

    diff = [{"name": k, "from": d_from.get(k), "to": d_to.get(k),
             "delta": round((d_to.get(k) or 0) - (d_from.get(k) or 0), 1)}
            for k in sorted(set(d_from) | set(d_to))]
    return {"task_id": task_id,
            "from": {"id": from_s.id, "score": from_s.score, "grade": from_s.grade,
                     "task_version": from_s.task_version,
                     "created_at": from_s.created_at,
                     "content_hash": from_s.content_hash},
            "to": {"id": to_s.id, "score": to_s.score, "grade": to_s.grade,
                   "task_version": to_s.task_version,
                   "created_at": to_s.created_at,
                   "content_hash": to_s.content_hash},
            "score_delta": round(to_s.score - from_s.score, 1),
            "dimensions": diff,
            "issues": {"added": added[:10], "resolved": resolved[:10],
                       "remaining": remain[:10],
                       "counts": {"added": len(added), "resolved": len(resolved),
                                  "remaining": len(remain)}},
            "note": "对比基于两次评分的快照；正文版本与哈希见上下两侧。"}


def remediation_list(db: Session, tenant_id: int, *, status: Optional[str] = None,
                     project_id: Optional[int] = None) -> Dict[str, Any]:
    q = db.query(RemediationTask).filter(RemediationTask.tenant_id == tenant_id)
    if status:
        q = q.filter(RemediationTask.status == status)
    if project_id:
        q = q.filter(RemediationTask.project_id == project_id)
    rows = q.order_by(RemediationTask.id.desc()).all()
    return {"items": [{"id": r.id, "task_id": r.task_id, "project_id": r.project_id,
                       "alert_key": r.alert_key, "category": r.category,
                       "level": r.level, "title": r.title, "detail": r.detail,
                       "suggestion": r.suggestion, "status": r.status,
                       "note": r.note, "assignee": r.assignee,
                       "updated_at": r.updated_at} for r in rows],
            "counts": {s: sum(1 for r in rows if r.status == s)
                       for s in ("pending", "in_progress", "done")}}
