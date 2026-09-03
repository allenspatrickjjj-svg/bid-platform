"""数据统计与 AI 决策中心：投标趋势、中标率、采购单位/品牌统计、未中标原因。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db
from models import Project, BidResult, Product

router = APIRouter(prefix="/api/stats", tags=["stats"])


@router.get("")
def stats(db: Session = Depends(get_db)):
    projects = db.query(Project).all()
    results = db.query(BidResult).all()
    won = [r for r in results if r.result == "中标"]
    lost = [r for r in results if r.result == "未中标"]

    # 月度投标/中标趋势
    month_map = {}
    for p in projects:
        m = (p.deadline or "")[:7]
        month_map.setdefault(m, {"bids": 0, "wins": 0})
        month_map[m]["bids"] += 1
    for r in won + lost:
        m = (r.project.deadline or "")[:7] if r.project else ""
        if r.result == "中标":
            month_map.setdefault(m, {"bids": 0, "wins": 0})
            month_map[m]["wins"] += 1
    trend = [{"month": m, "bids": v["bids"], "wins": v["wins"]} for m, v in sorted(month_map.items()) if m]

    # 采购单位中标金额 Top
    unit_map = {}
    for r in won:
        unit_map[r.purchase_unit] = unit_map.get(r.purchase_unit, 0) + (r.bid_amount or 0)
    top_units = sorted([{"unit": k, "amount": round(v, 2)} for k, v in unit_map.items()],
                       key=lambda x: -x["amount"])

    # 品牌使用统计（所有项目的产品）
    brand_map = {}
    for pr in db.query(Product).all():
        if pr.brand:
            brand_map[pr.brand] = brand_map.get(pr.brand, 0) + 1
    brands = sorted([{"brand": k, "count": v} for k, v in brand_map.items()], key=lambda x: -x["count"])

    # 未中标原因
    lost_reasons = [{"name": r.project.name if r.project else "—", "reason": r.reason} for r in lost]

    return {
        "win_rate": round(len(won) / max(1, len(won) + len(lost)) * 100, 1),
        "won_amount": round(sum(r.bid_amount or 0 for r in won), 2),
        "won_count": len(won),
        "lost_count": len(lost),
        "trend": trend,
        "top_units": top_units,
        "brands": brands,
        "lost_reasons": lost_reasons,
    }
