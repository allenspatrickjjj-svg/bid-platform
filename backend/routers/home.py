"""首页总指挥台：KPI、项目列表、风险雷达、AI 建议、统计、最近使用。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project, BidResult

router = APIRouter(prefix="/api/home", tags=["home"])


@router.get("")
def home_dashboard(db: Session = Depends(get_db)):
    projects = db.query(Project).all()

    active = [p for p in projects if p.status == "进行中"]
    won = db.query(BidResult).filter(BidResult.result == "中标").all()
    lost = db.query(BidResult).filter(BidResult.result == "未中标").all()

    kpis = {
        "active_count": len(active),
        "due_7d": sum(1 for p in active if p.days_left and p.days_left <= 7),
        "tasks_open": 27,           # 可后续接入真实任务统计
        "risk_count": sum(1 for p in active if p.risk_level in ("高", "中")),
        "month_bids": 9,
        "won_amount": round(sum(r.bid_amount or 0 for r in won), 2),
        "win_rate": round(len(won) / max(1, len(won) + len(lost)) * 100, 1),
    }

    project_list = []
    for p in sorted(active, key=lambda x: x.days_left or 999):
        project_list.append({
            "id": p.id, "name": p.name, "tenderer": p.tenderer,
            "deadline": p.deadline.split(" ")[0][5:], "stage": p.stage,
            "completion": p.completion, "score": p.estimated_score,
            "risk": p.risk_level, "owner": p.owner,
        })

    risks = [
        {"name": "某高校校园网络升级改造项目", "desc": "产品选型未完成 · 2 个指标不满足", "days": 12, "level": "高"},
        {"name": "某区应急指挥中心信息化项目", "desc": "文件编制滞后 2 天", "days": 9, "level": "高"},
        {"name": "某市智慧城市政务云平台", "desc": "报价审核待领导确认", "days": 17, "level": "中"},
        {"name": "某医院数据中心机房建设项目", "desc": "澄清文件待回复", "days": 22, "level": "中"},
    ]

    suggestions = [
        {"level": "red", "title": "紧急 · 高校网络项目", "desc": "发现 2 项技术指标不满足招标要求，建议立即启动替代产品寻源。", "action": "立即处理"},
        {"level": "warn", "title": "评分优化 · 应急指挥项目", "desc": "技术部分「自主可控」评分点响应不足，预计可提升 2.5 分。", "action": "查看策略"},
        {"level": "info", "title": "模板推荐 · 政务云项目", "desc": "检测到相似历史项目，可复用其技术方案模板重写。", "action": "套用模板"},
    ]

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

    recent = [
        {"icon": "📄", "name": "某市政务云 · 技术方案", "time": "2小时前"},
        {"icon": "🔍", "name": "48口交换机 · 指标核对", "time": "昨天"},
        {"icon": "✉️", "name": "人民医院 · 问询函", "time": "昨天"},
        {"icon": "🧾", "name": "应急指挥 · 成本报价表", "time": "3天前"},
        {"icon": "🏁", "name": "银行灾备 · 中标归档", "time": "上周"},
    ]

    return {"kpis": kpis, "projects": project_list, "risks": risks,
            "suggestions": suggestions, "stats": stats, "recent": recent}
