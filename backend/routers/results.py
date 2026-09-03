"""项目结果中心：中标/未中标检索统计。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project, BidResult

router = APIRouter(prefix="/api/results", tags=["results"])


@router.get("")
def results(db: Session = Depends(get_db)):
    projects = db.query(Project).all()
    won = db.query(BidResult).filter(BidResult.result == "中标").all()
    lost = db.query(BidResult).filter(BidResult.result == "未中标").all()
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
