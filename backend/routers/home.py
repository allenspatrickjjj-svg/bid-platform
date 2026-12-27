"""首页总指挥台：KPI、项目列表、风险雷达、AI 建议、统计、最近使用。

权威收敛（2026-10-21）：此前读 legacy ``Project`` / ``BidResult`` / ``BidTask``，
而 canonical 交付库中这些表为空 → 首页 KPI 恒为 0、项目列表恒空。
现收敛到 canonical 权威：
    BizProject（项目）→ Tender（招标，biz_project_id）→ SubmissionEvidence（结果）
legacy 专属字段（stage / completion / estimated_score / risk_level / owner）在
canonical 无对应语义 → 置空并在响应里用 ``canonical_note`` 说明，**绝不伪造**。
"""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db
from models import BizProject, SubmissionEvidence, Tender
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/home", tags=["home"])

# canonical 中表示「已中标」的结果取值（BidResult 遗留中文值仍兼容）
_WON = {"won", "中标"}
_LOST = {"lost", "未中标"}


def _deadline_date(value):
    """把 ``Tender.bid_deadline`` 归一为 ``date``；无法解析时返回 None（fail closed）。

    注意：``bid_deadline`` 在 canonical 模型里是**字符串**列（如
    ``'2026-12-20 09:30:00'``），直接与 ``date`` 比较会抛 TypeError（生产 500）。
    这里同时兼容 datetime/date 与字符串，解析失败即视为「无截止日期」。
    """
    if value is None:
        return None
    if hasattr(value, "date"):
        return value.date()
    s = str(value).strip()
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


@router.get("")
def home_dashboard(session_tenant: int = Depends(require_legacy_tenant),
                  db: Session = Depends(get_db)):
    projects = db.query(BizProject).filter(BizProject.tenant_id == session_tenant).all()
    pids = [p.id for p in projects]

    # 项目 → 招标（canonical 链路）
    tenders = (db.query(Tender).filter(Tender.tenant_id == session_tenant,
                                       Tender.biz_project_id.in_(pids)).all()
               if pids else [])
    tender_by_project = {}
    for t in tenders:
        tender_by_project.setdefault(t.biz_project_id, t)

    active = [p for p in projects if p.status in ("active", "进行中")]
    # 结果权威 = canonical SubmissionEvidence（按项目归属）
    evidences = (db.query(SubmissionEvidence)
                 .filter(SubmissionEvidence.tenant_id == session_tenant)
                 .all())
    won = [e for e in evidences if (e.result or "") in _WON]
    lost = [e for e in evidences if (e.result or "") in _LOST]

    today = date.today()
    horizon = today + timedelta(days=7)
    due_7d = 0
    for t in tenders:
        d = _deadline_date(getattr(t, "bid_deadline", None))
        if d is None:
            continue
        if today <= d <= horizon:
            due_7d += 1

    # 工作台任务（canonical 项目维度）：未完成任务数
    from models import WorkbenchTask
    active_ids = [p.id for p in active]
    tasks_open = 0
    if active_ids:
        tasks_open = (db.query(WorkbenchTask)
                      .filter(WorkbenchTask.tenant_id == session_tenant,
                              WorkbenchTask.biz_project_id.in_(active_ids),
                              WorkbenchTask.status != "done")
                      .count())

    kpis = {
        "active_count": len(active),
        "due_7d": due_7d,
        # REPAIR-25：任务权威已统一到工作台 wb_tasks（canonical 项目维度）。
        # 旧的 legacy BidTask 无写入点，继续读它会恒为 0，造成"首页说 0、
        # 工作台有任务"的口径分裂。
        "tasks_open": tasks_open,
        # 风险等级模型仍缺失（复盘 risk 条目 ≠ 项目风险等级）→ 诚实为 0
        "risk_count": 0,
        # 注意：该值是「租户内招标总数」，不是"本月新增"；保留字段名以兼容前端，
        # 口径由 metrics_meta 说明，后续改名需前端同步。
        "month_bids": len(tenders),
        "won_amount": round(sum((e.award_amount or e.bid_amount or 0) for e in won), 2),
        "win_rate": round(len(won) / max(1, len(won) + len(lost)) * 100, 1),
    }
    # 口径透明：三台（首页/指挥台/驾驶舱）指标来源统一登记，前端可直接展示
    metrics_meta = {
        "active_count": {"source": "biz_projects(status=active)", "scope": "tenant"},
        "due_7d": {"source": "tenders.bid_deadline", "scope": "tenant"},
        "tasks_open": {"source": "wb_tasks(status!=done)", "scope": "tenant+active projects"},
        "month_bids": {"source": "tenders", "scope": "tenant", "note": "总数而非本月新增"},
        "win_rate": {"source": "submission_evidence(won/lost)", "scope": "tenant"},
    }

    project_list = []
    for p in sorted(active, key=lambda x: x.id):
        t = tender_by_project.get(p.id)
        deadline = ""
        if t is not None and getattr(t, "bid_deadline", None):
            deadline = str(t.bid_deadline)[:10]
        project_list.append({
            "id": p.id, "name": p.name,
            "tenderer": (t.tenderer if t is not None else "") or "",
            "deadline": deadline,
            # 以下 legacy 专属字段 canonical 无对应语义 → 置空（UI 显示为空，不伪造）
            "stage": "", "completion": None, "score": None,
            "risk": None, "owner": "",
        })

    # canonical 无风险等级模型 → 风险雷达与 AI 建议为空列表（不伪造风险项）
    risks = []
    suggestions = []

    # 月度投标/中标趋势：招标按截止月；结果按证据记录月
    month_map = {}
    for t in tenders:
        d = getattr(t, "bid_deadline", None)
        m = str(d)[:7] if d else "未知"
        month_map.setdefault(m, [0, 0])[0] += 1
    for e in evidences:
        rec = getattr(e, "recorded_at", None)
        m = str(rec)[:7] if rec else "未知"
        bucket = month_map.setdefault(m, [0, 0])
        if (e.result or "") in _WON:
            bucket[1] += 1
    stats = [{"month": m, "bids": v[0], "wins": v[1]} for m, v in sorted(month_map.items())]

    recent = []  # 暂无租户级活动历史；绝不返回全局演示数据

    return {
        "kpis": kpis,
        "metrics_meta": metrics_meta, "projects": project_list, "risks": risks,
        "suggestions": suggestions, "stats": stats, "recent": recent,
        "canonical_note": (
            "项目/招标/结果取自 canonical（BizProject / Tender / SubmissionEvidence）；"
            "stage / 完成度 / 预计得分 / 风险等级 / 负责人 为 legacy 专属字段，"
            "canonical 尚无对应语义，故留空而非伪造。"
        ),
    }
