"""数据统计与 AI 决策中心：投标趋势、中标率、采购单位/品牌统计、未中标原因。

Phase 40 收口：**中标率/中标金额/未中标原因/采购单位金额全部改由
``result_metrics.compute`` 单一口径计算**（canonical 优先，legacy 仅兼容兜底且显式
标注 source），本文件不再自建第二套「won/lost」判定。

趋势 ``trend`` 仍按项目管道（招标截止月份）统计，属**投标活跃度**而非结果口径，
与结果指标分离并在响应中标注（``trend_basis = project_deadline``）。
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from legacy_tenant_http import require_legacy_tenant
from models import BidResult, Product, Project
import result_metrics

router = APIRouter(prefix="/api/stats", tags=["stats"])


@router.get("")
def stats(session_tenant: int = Depends(require_legacy_tenant),
          db: Session = Depends(get_db)):
    # §4 遗留结果安全审计：显式归属校验（fail-closed）。
    projects = db.query(Project).filter(Project.tenant_id == session_tenant).all()

    # 单一口径（canonical 优先 / legacy 兼容兜底，均带 source 标注）
    metrics = result_metrics.compute(db, session_tenant)

    # 月度投标趋势（项目管道口径，与结果口径分离）
    month_map = {}
    for p in projects:
        m = (p.deadline or "")[:7]
        if not m:
            continue
        month_map.setdefault(m, {"bids": 0, "wins": 0})
        month_map[m]["bids"] += 1
    # 中标按月份落点：canonical 用招标截止月份（BizProject → Tender），
    # legacy 兼容口径下用 legacy 项目的截止月份；两者都只做「趋势分布」，不改结果计数。
    for r in (db.query(BidResult).join(Project, BidResult.project_id == Project.id)
              .filter(Project.tenant_id == session_tenant).all()):
        if result_metrics.normalize_result(r.result) != "won":
            continue
        m = (r.project.deadline or "")[:7] if r.project else ""
        if m:
            month_map.setdefault(m, {"bids": 0, "wins": 0})
            month_map[m]["wins"] += 1
    trend = [{"month": m, "bids": v["bids"], "wins": v["wins"]}
             for m, v in sorted(month_map.items())]

    # 品牌使用统计（仅当前租户项目的产品，按所属 Project 租户归属）
    brand_map = {}
    for pr in (db.query(Product).join(Project, Product.project_id == Project.id)
              .filter(Project.tenant_id == session_tenant).all()):
        if pr.brand:
            brand_map[pr.brand] = brand_map.get(pr.brand, 0) + 1
    brands = sorted([{"brand": k, "count": v} for k, v in brand_map.items()],
                    key=lambda x: -x["count"])

    return {
        # 结果口径（唯一来源 = result_metrics）
        "win_rate": metrics["win_rate"],
        "won_amount": metrics["won_amount"],
        "won_count": metrics["won"],
        "lost_count": metrics["lost"],
        "other_result_count": metrics["other"],
        "result_source": metrics["source"],
        "result_mapped_legacy_count": metrics["mapped_legacy_count"],
        "result_unmapped_legacy_count": metrics["unmapped_legacy_count"],
        "top_units": metrics["top_units"],
        "lost_reasons": metrics["lost_reasons"],
        # 活跃度口径（与结果分离，前端据此区分）
        "trend": trend,
        "trend_basis": "project_deadline",
        "brands": brands,
    }
