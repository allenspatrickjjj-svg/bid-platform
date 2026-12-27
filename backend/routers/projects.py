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
    # ADR-2026-12-05-B：V2 评分体系为权威。legacy ScoreItem 无任何写入点
    # （全仓仅测试引用、表内 0 行），继续读它等于恒定返回空集。
    # 服务端在此做 V2→旧响应形状的适配，旧前端无需改动。
    from models import BizScoreItem, ScoreCard, Tender
    scores_source = "score_cards_v2"
    tender_ids = [row[0] for row in (
        db.query(Tender.id)
        .filter(Tender.tenant_id == p.tenant_id, Tender.biz_project_id == p.id)
        .all())]
    scores = []
    if tender_ids:
        card_rows = (db.query(ScoreCard)
                     .filter(ScoreCard.tenant_id == p.tenant_id,
                             ScoreCard.tender_id.in_(tender_ids))
                     .order_by(ScoreCard.id).all())
        card_map = {c.id: c for c in card_rows}
        if card_rows:
            item_rows = (db.query(BizScoreItem)
                         .filter(BizScoreItem.tenant_id == p.tenant_id,
                                 BizScoreItem.score_card_id.in_(list(card_map)))
                         .order_by(BizScoreItem.id).all())
            scores = [{
                "id": it.id,
                "project_id": p.id,
                "tender_id": card_map[it.score_card_id].tender_id,
                "score_card_id": it.score_card_id,
                "score_card_name": card_map[it.score_card_id].name,
                "category": it.category,
                "name": it.name,
                # V2 以 requirement_id 关联需求表，未内联文本 → 显式 None 而不是编造
                "requirement": None,
                "max_score": it.max_score,
                "target_score": it.target_score,
                "current_score": it.current_score,
                "weight": it.weight,
                "strategy": None,
                "status": it.status,
                "version": 0,
                "source": "score_cards_v2",
            } for it in item_rows]
    if not scores:
        # 兼容期回退：仅在 V2 完全无数据时读 legacy（ADR 明确禁止双写）
        scores_source = "score_items_legacy" if legacy_ids else "empty"
        if legacy_ids:
            rows = (db.query(ScoreItem)
                    .filter(ScoreItem.tenant_id == p.tenant_id,
                            ScoreItem.project_id.in_(legacy_ids))
                    .order_by(ScoreItem.id).all())
            scores = [{
                "id": s.id, "project_id": s.project_id, "category": s.category,
                "name": s.name, "requirement": s.requirement,
                "max_score": s.max_score, "target_score": s.target_score,
                "current_score": s.current_score, "strategy": s.strategy,
                "status": s.status, "version": int(s.version or 0),
                "source": "score_items_legacy",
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

    # REPAIR-25：统一指标（服务端计算 + 口径透明；无法计算的显式 null + 原因）
    from models import WorkbenchTask
    tasks_total = tasks_done = 0
    if tender_ids:
        tq = (db.query(WorkbenchTask)
              .filter(WorkbenchTask.tenant_id == p.tenant_id,
                      WorkbenchTask.biz_project_id == p.id))
        tasks_total = tq.count()
        tasks_done = tq.filter(WorkbenchTask.status == "done").count()
    completion = round(tasks_done / tasks_total * 100, 1) if tasks_total else None
    expected_total = None
    if scores:
        vals = [float(s["target_score"]) for s in scores
                if s.get("target_score") is not None]
        expected_total = round(sum(vals), 2) if vals else None
    # REPAIR-25A：风险信号盘点（只报可计算的事实，不给未定义阈值的等级）
    from models import AnalysisItem, RetrospectiveFinding, TenderAnalysis, TenderAnalysisVersion
    signals = []
    def _sig(key, label, value, source, note=""):
        signals.append({"key": key, "label": label, "value": value,
                        "source": source, "note": note})
    # 1 截止时间（bid_deadline 是文本，仅统计"有值/无值"，不解析日期）
    with_deadline = sum(1 for t in (db.query(Tender).filter(
        Tender.tenant_id == p.tenant_id, Tender.biz_project_id == p.id).all())
        if (t.bid_deadline or "").strip())
    total_tenders = len(tender_ids)
    _sig("deadline_coverage", "有截止时间的招标", f"{with_deadline}/{total_tenders}",
         "tenders.bid_deadline", "该列为文本，暂无法计算逾期天数")
    # 2 待评审分析条目
    pending_items = 0
    if tender_ids:
        pending_items = (db.query(AnalysisItem)
                         .join(TenderAnalysisVersion,
                               TenderAnalysisVersion.id == AnalysisItem.analysis_version_id)
                         .join(TenderAnalysis, TenderAnalysis.id == TenderAnalysisVersion.tender_analysis_id)
                         .filter(AnalysisItem.tenant_id == p.tenant_id,
                                 TenderAnalysis.tender_id.in_(tender_ids),
                                 AnalysisItem.status == "PENDING_REVIEW").count())
    _sig("pending_analysis_items", "待评审分析条目", pending_items, "analysis_items")
    # 3 评分缺口
    gap = 0
    target_missing = 0
    if scores:
        target_missing = sum(1 for s in scores if s.get("target_score") is None)
        gap = sum(1 for s in scores
                  if s.get("current_score") is not None and s.get("target_score") is not None
                  and float(s["current_score"]) < float(s["target_score"]))
    _sig("score_target_missing", "缺目标分的评分项", target_missing, "score_items_v2")
    _sig("score_below_target", "当前分低于目标分的评分项", gap, "score_items_v2")
    # 4 未完成工作任务
    _sig("open_tasks", "未完成工作任务", tasks_total - tasks_done, "wb_tasks",
         "无到期日字段，无法判定逾期")
    # 5 历史失败经验
    from models import Retrospective
    failures = (db.query(Retrospective)
                .filter(Retrospective.tenant_id == p.tenant_id,
                        Retrospective.biz_project_id == p.id,
                        Retrospective.outcome.in_(("lost", "invalid", "abandoned")))
                .count())
    _sig("historical_failures", "本项目历史未中标/废标复盘", failures, "retrospectives")
    # 6 复盘风险条目（本项目复盘的 risk 条目）
    retro_ids = [r[0] for r in (db.query(Retrospective.id)
                                .filter(Retrospective.tenant_id == p.tenant_id,
                                        Retrospective.biz_project_id == p.id).all())]
    risk_findings = 0
    if retro_ids:
        risk_findings = (db.query(RetrospectiveFinding)
                         .filter(RetrospectiveFinding.tenant_id == p.tenant_id,
                                 RetrospectiveFinding.retrospective_id.in_(retro_ids),
                                 RetrospectiveFinding.kind == "risk").count())
    _sig("retro_risk_findings", "复盘风险条目", risk_findings, "retrospective_findings")
    # 7 资料完整性 / 报价异常：无可计算规则
    _sig("document_completeness", "资料完整性", None, None, "缺少必需资料清单模型")
    _sig("quote_anomaly", "报价异常", None, None, "缺少成本/报价偏离阈值定义")

    metrics = {
        "completion": {
            "value": completion,
            "formula": "done_wb_tasks / total_wb_tasks * 100",
            "source": "wb_tasks",
            "scope": "project",
            "null_reason": None if completion is not None else "项目尚无工作台任务",
        },
        "expected_score": {
            "value": expected_total,
            "formula": "sum(score_items_v2.target_score)",
            "source": "score_cards_v2",
            "scope": "project(tenders→score_cards)",
            "null_reason": None if expected_total is not None else "无评分卡或无目标分",
        },
        "risk_level": {
            "value": None,
            "formula": None,
            "source": None,
            "scope": "project",
            "null_reason": "等级阈值未定义（见 ADR-G）；原始信号见 risk_signals",
        },
        "time_window": {
            "value": "all_time",
            "formula": None,
            "source": None,
            "scope": "project",
            "null_reason": "接口未提供时间参数；历史数据无可靠发生时间",
        },
    }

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
        "scores_source": scores_source,
        "metrics": metrics,
        "risk_signals": signals,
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


class AuditProjectMappingError(RuntimeError):
    """审计项目归属无法安全解析（歧义 / 跨租户 / 目标缺失）—— 失败关闭。

    REPAIR-47A-30B：宁可让请求失败，也不把审计记到错误的项目上。
    """


def _audit_project_ref(db, tenant_id: int, legacy_project_id: int):
    """把 legacy 项目 id 解析为 ``audit_logs.project_id`` 可安全写入的 canonical id。

    为什么需要这一步：``audit_logs.project_id`` 的外键指向 **canonical**
    ``biz_projects.id``，而 ``/api/projects/{project_id}`` 的 id 属 **legacy**
    ``projects.id``。两者是不同平面，同号 ≠ 同一实体（实测本地库：
    ``biz_projects`` 的 1/2 属 tenant 1，legacy ``projects`` 的 1~6 属 tenant 3）。
    **绝不能用主键相等推断归属**，只认 ``canonical_entity_links`` 的显式桥接。

    返回 ``(canonical_id | None, legacy_ref)``：

    - 存在**唯一有效**的 ``project → biz_project`` 桥接，且目标行同租户存在 →
      返回 canonical id；
    - 无桥接 → 返回 ``None``，由调用方把 ``legacy_project_id`` 写进 ``detail``
      （安全降级：不猜映射、不越租户、不写坏外键）；
    - 桥接指向不存在的行 / 跨租户 / 同一 legacy 多条有效同类链 → **失败关闭**。
    """
    from canonical_bridge import list_links

    legacy_ref = f"legacy_project_id={legacy_project_id}"
    links = [lk for lk in list_links(db, tenant_id, legacy_type="project",
                                     legacy_id=legacy_project_id)
             if lk.canonical_type == "biz_project"]
    if not links:
        return None, legacy_ref
    if len(links) > 1:
        # uq_canonical_link_scope 使其在正常数据下不可达；真出现即数据不一致。
        raise AuditProjectMappingError(
            f"项目映射歧义：tenant={tenant_id} legacy_project_id={legacy_project_id} "
            f"存在 {len(links)} 条有效 biz_project 桥接")

    canonical_id = links[0].canonical_id
    if not isinstance(canonical_id, int) or canonical_id <= 0:
        raise AuditProjectMappingError(
            f"项目映射值非法：tenant={tenant_id} "
            f"legacy_project_id={legacy_project_id} canonical_id={canonical_id!r}")

    from models import BizProject
    target = db.query(BizProject).filter(BizProject.id == canonical_id).first()
    if target is None:
        raise AuditProjectMappingError(
            f"映射目标不存在：tenant={tenant_id} biz_project={canonical_id}")
    if target.tenant_id != tenant_id:
        raise AuditProjectMappingError(
            f"映射跨租户：biz_project={canonical_id} 属 tenant={target.tenant_id}，"
            f"当前 tenant={tenant_id}")
    return canonical_id, legacy_ref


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

    # REPAIR-47A-30B：先把审计项目归属解析成 canonical id（失败关闭），
    # 再做任何写入 —— 解析失败时连 flush 都不会发生。
    audit_project_id, legacy_ref = _audit_project_ref(db, tenant_id, project_id)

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
    # REPAIR-47A-30B（方案 A）：审计与业务必须落在**同一次**提交。
    # `flush()` 只为取得数据库生成的 id（发 INSERT、不结束事务）；
    # `audit_write(..., commit=False)` 让审计加入当前事务（helpers 内部 `db.flush()`）；
    # 末尾一次 `db.commit()` 提交两者。
    # 显式 `commit=False` 是刻意为之：`audit_write` 默认 `commit=True`
    # （audit_ops.py:42 → observability.py:189/196-198），那会自己提交，
    # 把提交边界推回审计之前 —— 正是本任务要消除的形态。
    db.flush()
    # Phase 42：开标结果属业务写（竞争分析数据源）→ 审计留痕
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type="bid_opening_record",
                action="create", entity_id=row.id,
                principal=principal_of(db, tenant_id, user),
                # 无 canonical 桥接时为 None（安全降级），legacy id 落在 detail 首位，
                # 避免 detail 被 record_audit 截断到 500 字符时丢掉归属信息。
                project_id=audit_project_id,
                detail=f"{legacy_ref} competitor={row.competitor_name} "
                       f"self={row.is_self}",
                commit=False)
    db.commit()
    db.refresh(row)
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

    # REPAIR-47A-30B：404 语义优先保持不变，之后才解析审计归属（失败关闭）。
    audit_project_id, legacy_ref = _audit_project_ref(db, tenant_id, project_id)

    db.delete(row)
    # REPAIR-47A-30B（方案 A）：删除与审计同一次提交（理由见 create 内注释）。
    # delete 的审计 entity_id 来自路径参数，无需 flush 取 id；
    # `audit_write(..., commit=False)` 内部的 `db.flush()` 会顺带发出 DELETE。
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type="bid_opening_record",
                action="delete", entity_id=record_id,
                principal=principal_of(db, tenant_id, user),
                project_id=audit_project_id,
                detail=legacy_ref,
                commit=False)
    db.commit()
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
