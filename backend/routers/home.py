"""首页总指挥台：KPI、项目列表、风险雷达、AI 建议、统计、最近使用。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project, BidResult, BidTask
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/home", tags=["home"])


@router.get("")
def home_dashboard(session_tenant: int = Depends(require_legacy_tenant),
                  db: Session = Depends(get_db)):
    # §4 遗留结果安全审计：显式归属校验（fail-closed）。
    # 会话级 ORM 自动作用域钩子已兜底跨租户 SELECT，此处再显式断言租户，避免隐式依赖。
    projects = db.query(Project).filter(Project.tenant_id == session_tenant).all()

    active = [p for p in projects if p.status == "进行中"]
    won = (db.query(BidResult).join(Project, BidResult.project_id == Project.id)
           .filter(BidResult.result == "中标", Project.tenant_id == session_tenant).all())
    lost = (db.query(BidResult).join(Project, BidResult.project_id == Project.id)
            .filter(BidResult.result == "未中标", Project.tenant_id == session_tenant).all())

    kpis = {
        "active_count": len(active),
        "due_7d": sum(1 for p in active if p.days_left and p.days_left <= 7),
        "tasks_open": (db.query(BidTask).join(Project, BidTask.project_id == Project.id)
                       .filter(BidTask.status != "已完成", Project.tenant_id == session_tenant).count()),
        "risk_count": sum(1 for p in active if p.risk_level in ("高", "中")),
        "month_bids": len(projects),
        "won_amount": round(sum(r.bid_amount or 0 for r in won), 2),
        "win_rate": round(len(won) / max(1, len(won) + len(lost)) * 100, 1),
    }

    project_list = []
    for p in sorted(active, key=lambda x: x.days_left or 999):
        project_list.append({
            "id": p.id, "name": p.name, "tenderer": p.tenderer,
            # deadline 可能为 None/空（新建项目未填），防御性截断，避免 500。
            "deadline": (p.deadline or "")[:10][5:], "stage": p.stage,
            "completion": p.completion, "score": p.estimated_score,
            "risk": p.risk_level, "owner": p.owner,
        })

    risks = [{"name": p.name, "desc": "请核查当前项目风险", "days": p.days_left,
              "level": p.risk_level} for p in projects if p.risk_level in ("高", "中")]
    suggestions = [{"level": "warn", "title": "风险核查 · " + p.name,
                    "desc": "请结合当前项目资料确认风险与应对措施。", "action": "查看项目"}
                   for p in projects if p.risk_level == "高"]

    # 月度投标/中标趋势（按投标截止月份统计）
    month_map = {}
    for p in projects:
        m = p.deadline[:7] if p.deadline else "未知"
        month_map.setdefault(m, [0, 0])[0] += 1
    for r in won + lost:
        if r.project and r.project.deadline:
            m = r.project.deadline[:7]
            if r.result == "中标":
                month_map.setdefault(m, [0, 0])[1] += 1
    stats = [{"month": m, "bids": v[0], "wins": v[1]} for m, v in sorted(month_map.items())]

    recent = []  # No tenant-scoped activity history yet; never return global demo names.

    return {"kpis": kpis, "projects": project_list, "risks": risks,
            "suggestions": suggestions, "stats": stats, "recent": recent}
