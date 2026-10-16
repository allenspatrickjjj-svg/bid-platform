"""项目结果中心：中标/未中标检索统计（canonical 读收敛）。

TASK-V1.3.0-LOCAL-DELIVERY-WAVE-1-002 — Result Authority Chain Closure。

权威收敛（§2/§3）：
- 项目唯一业务权威 = canonical ``BizProject`` / ``biz_projects``；
- 结果唯一事实源 = canonical ``SubmissionEvidence``（V11 写入），
  legacy ``BidResult`` 仅经显式桥投影，不做 ID 相等猜测、不双写、不批量重写、
  不创建 legacy Project；
- 原实现 join legacy ``Project``（``projects`` 表为空时结果中心恒空，
  即 N-BID-RESULT-EMPTY），本任务将其收敛为 canonical 读；
- 显示属性（tenderer/agency/budget/in_progress）从 canonical ``Tender``
  （``Tender.biz_project_id``）派生，不回读 legacy ``Project``；
- 会话租户 fail-closed：``require_legacy_tenant`` 经服务端会话成员关系推导租户
  （``resolve_tenant_for_user``，X-Tenant-ID 仅作选择项、伪造→404），
  canonical 模型（BizProject/SubmissionEvidence/Tender）非 ``LegacyTenantOwned``，
  do_orm_execute 钩子**不**作用于它们 → 租户隔离由下方**显式**
  ``tenant_id == session_tenant`` 过滤承担（唯一权威，无隐式兜底）。
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db
from models import BizProject, SubmissionEvidence, Tender
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api/results", tags=["results"])

_IN_PROGRESS = ("active", "进行中")


@router.get("")
def results(session_tenant: int = Depends(require_legacy_tenant),
            db: Session = Depends(get_db)):
    # canonical 权威：项目来自 BizProject，结果来自 SubmissionEvidence（V11 写入）。
    # 租户隔离唯一权威 = 下方显式 tenant_id == session_tenant 过滤
    #（canonical 模型非 LegacyTenantOwned，do_orm_execute 钩不适用，无隐式兜底）。
    projects = (db.query(BizProject)
                .filter(BizProject.tenant_id == session_tenant)
                .order_by(BizProject.id).all())

    evidences = (db.query(SubmissionEvidence)
                 .filter(SubmissionEvidence.tenant_id == session_tenant,
                         SubmissionEvidence.evidence_type == "result")
                 .order_by(SubmissionEvidence.id).all())

    # canonical Tender 显示属性（招标单位/代理机构/预算），按 biz_project_id 归并。
    tenders = (db.query(Tender)
               .filter(Tender.tenant_id == session_tenant,
                       Tender.biz_project_id.isnot(None))
               .order_by(Tender.id).all())
    tender_by_project: dict[int, Tender] = {}
    for t in tenders:
        # 同一项目多个 Tender 时取最新（id 最大）。
        tender_by_project[t.biz_project_id] = t

    # 按 canonical project_id 聚合最新结果（同一项目可能多条 result evidence）。
    latest_by_project: dict[int, SubmissionEvidence] = {}
    for ev in evidences:
        latest_by_project[ev.project_id] = ev

    won = [ev for ev in evidences if ev.result in ("won", "中标")]
    lost = [ev for ev in evidences if ev.result in ("lost", "未中标")]
    total_won = round(sum(ev.award_amount or ev.bid_amount or 0 for ev in won), 2)

    items = []
    for bp in projects:
        ev = latest_by_project.get(bp.id)
        t = tender_by_project.get(bp.id)
        items.append({
            "id": bp.id,
            "biz_project_id": bp.id,
            "name": bp.name,
            "code": bp.code,
            "status": bp.status,
            # 显示属性来自 canonical Tender（非 legacy Project）
            "tenderer": t.tenderer if t else None,
            "agency": t.agency if t else None,
            "budget": t.budget if t else None,
            "result": ({
                "evidence_id": ev.id,
                "result": ev.result,
                "rank": ev.rank,
                "bid_amount": ev.bid_amount,
                "award_amount": ev.award_amount,
                # 前端 result.purchase_unit 契约 ← canonical procuring_unit
                "purchase_unit": ev.procuring_unit,
                "agency": ev.agency_unit,
                "procuring_unit": ev.procuring_unit,
                "agency_unit": ev.agency_unit,
                "reference": ev.reference,
                "recorded_by": ev.recorded_by,
                "recorded_at": ev.recorded_at,
            } if ev else None),
        })

    summary = {
        "total": len(projects),
        "in_progress": sum(1 for p in projects if p.status in _IN_PROGRESS),
        "won": len(won),
        "lost": len(lost),
        "won_amount": total_won,
        "win_rate": round(len(won) / max(1, len(won) + len(lost)) * 100, 1),
    }
    return {"summary": summary, "items": items}
