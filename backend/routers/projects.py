from fastapi import APIRouter, Depends, HTTPException
from typing import Optional

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from database import get_db
from auth import require_password_current
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from canonical_project import resolve_biz_project_for_user
from canonical_view import project_view
import rbac as rbac_service

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("")
def list_projects(session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """列出当前授权租户下的项目（canonical 权威投影，V1.0-42 收敛）。

    安全模型（对齐 legacy tenant auth + canonical 语义）：
    - 授权租户由 ``require_legacy_tenant`` 服务端解析（X-Tenant-ID 仅为选择项，
      且必须经 ``LegacyUserMembership`` 成员关系校验，绝不允许客户端自由声明）。
    - 数据取自 ``canonical_view.project_view``：canonical BizProject + **已显式
      桥接**的 legacy Project 投影；未桥接的 legacy 行不投影（不猜测、不按 ID
      相等凑数，Phase 32 SPEC §3）。
    - canonical 没有对应概念的 legacy 字段（tenderer / risk_level / completion
      等）显式留空，**绝不伪造值**；legacy 页消费形态映射（status 词汇表转换）。

    权威收敛（§6）：项目唯一业务权威 = BizProject / biz_projects；本端点是
    legacy 页（/projects 及 /cost /schemes /sourcing 等项目下拉）的读收敛面。
    """
    rows = project_view(db, session_tenant)
    return [_legacy_page_row(r) for r in rows]


# canonical BizProject.status → legacy 页状态词汇表（仅展示映射，不落库）。
_LEGACY_STATUS_LABEL = {"active": "进行中", "archived": "已暂停", "closed": "已暂停"}


def _legacy_page_row(r: dict) -> dict:
    """canonical 项目视图行 → legacy 页消费形态（缺概念字段留空，不伪造）。"""
    return {
        "id": r["biz_project_id"],
        "name": r["name"],
        "project_code": r.get("code") or "",
        "tenderer": "",
        "agency": "",
        "owner": "",
        "budget": None,
        "bid_ceiling": None,
        "risk_level": None,
        "deadline": r.get("deadline"),
        "open_time": "",
        "stage": r.get("stage") or "",
        "status": _LEGACY_STATUS_LABEL.get(r.get("status"), "进行中"),
        "completion": None,
        "estimated_score": 0.0,
        "days_left": None,
        "scale": "",
        "description": "",
        "source": "canonical:biz_projects",
        "tender_count": r.get("tender_count", 0),
    }


@router.get("/{project_id}/dashboard")
def project_dashboard(project_id: int,
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    """项目作战看板（读视图）。完整授权链（PROJECT LOOKUP ORDER, 见安全审计）：

    已认证 User
    → 定位目标 **canonical BizProject**（资源存在性不泄露；绝不查 legacy Project）
    → 取资源的权威 tenant_id（**绝不**信任客户端 tenant 选择）
    → 校验 User 确实是该租户成员（fail closed）
    → 身份桥解析 TenantUser/principal
    → RBAC project.read
    → 返回看板

    跨租户 / 未绑定 / 无权限一律 404/403，不暴露资源存在性。

    权威收敛（§6）：项目唯一业务权威 = BizProject / biz_projects。legacy 集合
    （scores / products / tasks / inquiries / schemes / cost / result）尚未迁移到
    canonical 项目，返回空集合 + canonical_note，绝不伪造行。
    """
    p = resolve_biz_project_for_user(db, user, project_id)

    # 权威租户取自资源本身（非客户端声明）。
    tenant_id = p.tenant_id
    # 校验当前用户确为该资源租户的成员（fail closed，不泄露跨租户存在性）。
    resolve_tenant_for_user(db, user.id, tenant_id)
    # 身份桥解析主体（仅证明身份对应关系，不等于授权）。
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体")
    # RBAC 最小权限校验。
    if not rbac_service.has_permission(db, tenant_id, principal.id, "project.read"):
        raise HTTPException(status_code=403, detail="缺少 project.read 权限")

    # canonical 权威收敛（§6）：项目身份取自 BizProject。legacy 集合（scores /
    # products / tasks / inquiries / schemes / cost / result）尚未随 canonical
    # 项目迁移，此处返回**空集合并显式标注**，绝不伪造行、绝不 resurrect legacy
    # Project 作为业务权威。
    # 仅经显式桥（canonical_entity_links）连接 legacy 项目；无桥 = 空集合。
    # 绝不按 ID 相等或名称推断，绝不跨租户。
    from models import CanonicalEntityLink, Product, ProductSpec, ScoreItem

    legacy_ids = [
        link.legacy_id
        for link in db.query(CanonicalEntityLink).filter(
            CanonicalEntityLink.tenant_id == p.tenant_id,
            CanonicalEntityLink.legacy_type == "project",
            CanonicalEntityLink.canonical_type == "biz_project",
            CanonicalEntityLink.canonical_id == p.id,
            CanonicalEntityLink.voided_at.is_(None),
        ).all()
    ]
    scores = []
    if legacy_ids:
        rows = (db.query(ScoreItem)
                .filter(ScoreItem.tenant_id == p.tenant_id,
                        ScoreItem.project_id.in_(legacy_ids))
                .order_by(ScoreItem.id)
                .all())
        scores = [{
            "id": s.id, "project_id": s.project_id, "category": s.category,
            "name": s.name, "requirement": s.requirement,
            "max_score": s.max_score, "target_score": s.target_score,
            "current_score": s.current_score, "strategy": s.strategy,
            "status": s.status, "version": int(s.version or 0),
        } for s in rows]

    # 产品投影：仅经显式映射的 legacy 项目下的产品（与上 scores 同一口径）。
    # 未映射 = 空集合，绝不按 ID 相等或名称猜；租户恒取自资源本身。
    products = []
    if legacy_ids:
        rows_p = (db.query(Product)
                  .filter(Product.tenant_id == p.tenant_id,
                          Product.project_id.in_(legacy_ids))
                  .order_by(Product.id).all())
        spec_rows = {}
        if rows_p:
            for spec in (db.query(ProductSpec)
                         .filter(ProductSpec.tenant_id == p.tenant_id,
                                 ProductSpec.product_id.in_([x.id for x in rows_p]))
                         .order_by(ProductSpec.id).all()):
                spec_rows.setdefault(spec.product_id, []).append({
                    "id": spec.id, "spec_type": spec.spec_type,
                    "spec_name": spec.spec_name,
                    "requirement_value": spec.requirement_value,
                    "our_value": spec.our_value,
                    "match_status": spec.match_status,
                })
        products = [{
            "id": row.id, "project_id": row.project_id, "name": row.name,
            "category": row.category, "brand": row.brand, "model": row.model,
            "manufacturer": row.manufacturer, "quantity": row.quantity,
            "cost_price": row.cost_price, "bid_price": row.bid_price,
            "sourcing_status": row.sourcing_status,
            "compared_count": int(row.compared_count or 0),
            "specs": spec_rows.get(row.id, []),
        } for row in rows_p]

    return {
        "project": {
            "id": p.id,
            "tenant_id": p.tenant_id,
            "code": p.code,
            "name": p.name,
            "description": p.description,
            "status": p.status,
            "created_at": p.created_at,
            "source": "canonical:biz_projects",
        },
        "scores": scores,
        "products": products,
        "tasks": [],
        "inquiries": [],
        "schemes": [],
        "cost": None,
        "result": None,
        "canonical_note": (
            "项目基础信息来自平台权威项目库；各项业务明细（评分/产品/任务等）"
            "正在向新数据体系迁移，迁移完成前此处显示为空，绝不虚构数据。"
            "项目的整体作战视图请前往「作战指挥台」查看。"
        ),
    }

class ParseBasicInfoRequest(BaseModel):
    """待解析的自由文本（招标文件/公告中的零散信息）。"""

    text: str = Field(..., description="粘贴的原文文本")


@router.post("/parse-basic-info")
def parse_basic_info(payload: ParseBasicInfoRequest) -> dict:
    """从粘贴文本中抽取项目基础信息（确定性解析，不推测、不臆造）。

    用于「粘贴一段招标公告 → 自动回填项目表单」的场景：
    平台只抽取文本中**真实出现**的内容，并附原文证据供人工核对；
    抽不到的字段如实列入 missing，由人工补充。
    纯规则实现，不调用任何 AI，结果稳定可复现、离线可用。
    """
    from project_basic_parser import parse_project_basic_info

    result = parse_project_basic_info(payload.text or "")
    if not result.get("ok"):
        # 解析不出内容属输入问题，如实返回 200 + 空结果，由前端提示用户补充
        return result
    return result

# ---------------------------------------------------------------------------
# 开标结果登记（竞争单位分析的数据源）
# ---------------------------------------------------------------------------


class OpeningRecordIn(BaseModel):
    competitor_name: str = Field(..., description="投标单位名称")
    quote_amount: Optional[float] = Field(None, description="投标报价（万元）")
    ranking: Optional[int] = Field(None, description="开标名次（1 为第一）")
    is_self: bool = Field(False, description="是否本单位")
    remark: str = Field("", description="备注")
    tender_id: Optional[int] = Field(None, description="关联招标（可选）")


def _opening_rows(db, tenant_id, project_id, tender_id=None):
    from models import BidOpeningRecord

    q = db.query(BidOpeningRecord).filter(
        BidOpeningRecord.tenant_id == tenant_id,
        BidOpeningRecord.project_id == project_id)
    if tender_id:
        q = q.filter(BidOpeningRecord.tender_id == tender_id)
    return q.order_by(BidOpeningRecord.ranking.is_(None),
                      BidOpeningRecord.ranking,
                      BidOpeningRecord.id).all()


def _opening_stats(rows):
    """真实统计：无报价数据时不产出任何数字。"""
    quotes = [r.quote_amount for r in rows if r.quote_amount is not None]
    self_row = next((r for r in rows if r.is_self), None)
    return {
        "count": len(rows),
        "quote_count": len(quotes),
        "min_quote": min(quotes) if quotes else None,
        "max_quote": max(quotes) if quotes else None,
        "avg_quote": round(sum(quotes) / len(quotes), 4) if quotes else None,
        "self_ranking": self_row.ranking if self_row else None,
        "self_quote": self_row.quote_amount if self_row else None,
    }


def _quote_range(quotes):
    """报价区间汇总；无报价时全 None（不产出占位数字）。"""
    if not quotes:
        return {"min": None, "max": None, "avg": None}
    return {"min": min(quotes), "max": max(quotes),
            "avg": round(sum(quotes) / len(quotes), 4)}


def _opening_analysis(rows):
    """竞争单位分析（跨项目聚合，租户内）。

    只统计人工登记的真实开标结果；未登记的数据一律留空，绝不推测：
    - 我方战绩：参战项目数、中标次数、名次分布、报价区间；
    - 竞争对手画像：同场次数、报价区间、中标次数、名次区间、最近出现、与我方同场数。
    """
    self_rows = [r for r in rows if r.is_self]
    rival_rows = [r for r in rows if not r.is_self]

    # 我方战绩（按项目聚合：同一项目只计一次参战）
    self_projects = {r.project_id for r in self_rows}
    self_rankings = [r.ranking for r in self_rows if r.ranking is not None]
    ranking_distribution: dict = {}
    for rk in self_rankings:
        ranking_distribution[str(rk)] = ranking_distribution.get(str(rk), 0) + 1
    self_block = {
        "participations": len(self_projects),
        "wins": sum(1 for r in self_rows if r.ranking == 1),
        "ranking_distribution": ranking_distribution,
        "quote_range": _quote_range([r.quote_amount for r in self_rows
                                     if r.quote_amount is not None]),
    }

    # 竞争对手画像（按单位名分组；同名即同一对手，不合并近似名）
    groups: dict = {}
    for r in rival_rows:
        name = (r.competitor_name or "").strip()
        if not name:
            continue
        groups.setdefault(name, []).append(r)

    competitors = []
    for name, grp in groups.items():
        quotes = [r.quote_amount for r in grp if r.quote_amount is not None]
        rankings = [r.ranking for r in grp if r.ranking is not None]
        last_seen = max((r.recorded_at or "")[:10] for r in grp) or None
        competitors.append({
            "name": name,
            "participations": len({r.project_id for r in grp}),
            "quote_count": len(quotes),
            "min_quote": min(quotes) if quotes else None,
            "max_quote": max(quotes) if quotes else None,
            "avg_quote": round(sum(quotes) / len(quotes), 4) if quotes else None,
            "wins": sum(1 for r in grp if r.ranking == 1),
            "best_ranking": min(rankings) if rankings else None,
            "worst_ranking": max(rankings) if rankings else None,
            "avg_ranking": round(sum(rankings) / len(rankings), 2) if rankings else None,
            "last_seen": last_seen,
            "co_bid_count": sum(1 for r in grp if r.project_id in self_projects),
        })
    competitors.sort(key=lambda c: (-c["participations"], c["name"]))

    return {
        "has_data": len(rows) > 0,
        "record_count": len(rows),
        "self": self_block,
        "competitors": competitors,
    }


@router.get("/opening-records/analysis")
def opening_records_analysis(
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
) -> dict:
    """竞争单位分析（跨项目，租户隔离）。

    路由说明：本静态路径注册在 `/{project_id}/opening-records` 之前
    （防御性；且 {project_id} 为 int 转换器，正则 [0-9]+ 本身不会
    匹配 "opening-records"，两条路径不会互相吞并）。
    """
    from models import BidOpeningRecord

    rows = (db.query(BidOpeningRecord)
            .filter(BidOpeningRecord.tenant_id == tenant_id)
            .order_by(BidOpeningRecord.project_id, BidOpeningRecord.id)
            .all())
    return _opening_analysis(rows)


@router.get("/{project_id}/opening-records")
def list_opening_records(
    project_id: int,
    tender_id: Optional[int] = None,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
) -> dict:
    """列出项目开标结果（含真实统计）。"""
    from database import serialize

    rows = _opening_rows(db, tenant_id, project_id, tender_id)
    return {"records": [serialize(r) for r in rows],
            "stats": _opening_stats(rows)}


@router.post("/{project_id}/opening-records")
def create_opening_record(
    project_id: int,
    payload: OpeningRecordIn,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
) -> dict:
    """登记一条开标结果（人工录入，不推测）。"""
    from database import serialize
    from models import BidOpeningRecord

    name = (payload.competitor_name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="投标单位名称不能为空")

    row = BidOpeningRecord(
        tenant_id=tenant_id,
        project_id=project_id,
        tender_id=payload.tender_id,
        competitor_name=name,
        quote_amount=payload.quote_amount,
        ranking=payload.ranking,
        is_self=bool(payload.is_self),
        remark=(payload.remark or "").strip() or None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    # Phase 42：开标结果属业务写（竞争分析数据源）→ 审计留痕
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type="bid_opening_record",
                action="create", entity_id=row.id,
                principal=principal_of(db, tenant_id, user),
                project_id=project_id,
                detail=f"competitor={row.competitor_name} self={row.is_self}")
    rows = _opening_rows(db, tenant_id, project_id, payload.tender_id)
    return {"record": serialize(row), "stats": _opening_stats(rows)}


@router.delete("/{project_id}/opening-records/{record_id}")
def delete_opening_record(
    project_id: int,
    record_id: int,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
) -> dict:
    """删除一条开标结果（租户隔离强制）。

    BP-SEC-F2-08：删除开标结果属业务写操作，成员身份不足以删除，
    必须持有正式权限点 ``bid.result``（复用 ``_require_project_permission`` 三档语义）。
    """
    from models import BidOpeningRecord
    from routers.bidops import _require_project_permission

    _require_project_permission(db, user, tenant_id, "bid.result")

    row = db.query(BidOpeningRecord).filter(
        BidOpeningRecord.id == record_id,
        BidOpeningRecord.tenant_id == tenant_id,
        BidOpeningRecord.project_id == project_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="记录不存在或不属于当前租户")
    db.delete(row)
    db.commit()
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type="bid_opening_record",
                action="delete", entity_id=record_id,
                principal=principal_of(db, tenant_id, user),
                project_id=project_id)
    return {"success": True, "record_id": record_id}

class ParseFromDocumentRequest(BaseModel):
    document_id: int = Field(..., description="招标文件文档 id")
    tender_id: Optional[int] = Field(None, description="所属招标（可选，用于校验归属）")


@router.post("/parse-from-document")
def parse_from_document(
    payload: ParseFromDocumentRequest,
    db: Session = Depends(get_db),
    tenant_id: int = Depends(require_legacy_tenant),
) -> dict:
    """从已上传的招标文件原文解析项目基础信息（整份文档，无需手工整理）。

    平台保存了招标文件提取文本，本端点直接在其上运行确定性解析器，
    因此可处理**乱序、跨行、带编号前缀**的真实文档排版，
    用户不必先把信息整理成「键：值」一行一条。

    只读取文档内容，不修改任何文档；抽不到的字段如实列入 missing。
    """
    from models import TenderDocument, TenderSection
    from project_basic_parser import parse_project_basic_info

    doc = db.query(TenderDocument).filter(
        TenderDocument.id == payload.document_id,
        TenderDocument.tenant_id == tenant_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在或不属于当前租户")
    if payload.tender_id and doc.tender_id != payload.tender_id:
        raise HTTPException(status_code=400, detail="文档不属于指定招标")

    # 原文：文档提取文本优先；为空时拼接章节文本
    text = (doc.content or "").strip()
    if not text:
        secs = (db.query(TenderSection)
                .filter(TenderSection.document_id == doc.id,
                        TenderSection.tenant_id == tenant_id)
                .order_by(TenderSection.id).all())
        text = "\n".join((sc.content or "") for sc in secs).strip()
    if not text:
        return {"ok": False, "fields": {}, "evidence": {},
                "missing": [], "document_title": doc.title,
                "text_length": 0,
                "message": "该文档尚未提取到文本内容，无法解析（请先完成文档解析/上传原文）"}

    result = parse_project_basic_info(text)
    result["document_id"] = doc.id
    result["document_title"] = doc.title
    result["tender_id"] = doc.tender_id
    result["text_length"] = len(text)
    return result
