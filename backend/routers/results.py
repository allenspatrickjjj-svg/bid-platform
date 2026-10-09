"""项目结果中心：中标/未中标检索统计。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project, BidResult
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/results", tags=["results"])


@router.get("")
def results(session_tenant: int = Depends(require_legacy_tenant),
           db: Session = Depends(get_db)):
    # §4 遗留结果安全审计：显式归属校验（fail-closed）。
    # 会话级 ORM 自动作用域钩子(do_orm_execute)已兜底跨租户 SELECT，此处再显式断言租户，
    # 避免隐式依赖；BidResult 经 Project 归属（legacy 行 tenant_id 可能为 NULL，以父项目为准）。
    projects = db.query(Project).filter(Project.tenant_id == session_tenant).all()
    won = (db.query(BidResult)
           .join(Project, BidResult.project_id == Project.id)
           .filter(BidResult.result == "中标", Project.tenant_id == session_tenant).all())
    lost = (db.query(BidResult)
            .join(Project, BidResult.project_id == Project.id)
            .filter(BidResult.result == "未中标", Project.tenant_id == session_tenant).all())
    total_won = round(sum(r.bid_amount or 0 for r in won), 2)

    items = []
    for p in projects:
        items.append({
            "id": p.id, "name": p.name, "tenderer": p.tenderer, "agency": p.agency,
            "budget": p.budget, "deadline": p.deadline, "status": p.status,
            "result": serialize(p.result) if p.result else None,
        })

    summary = {
        "total": len(projects),
        "in_progress": sum(1 for p in projects if p.status == "进行中"),
        "won": len(won),
        "lost": len(lost),
        "won_amount": total_won,
        "win_rate": round(len(won) / max(1, len(won) + len(lost)) * 100, 1),
    }
    return {"summary": summary, "items": items}
