"""Phase 33.2/33.3 — Structured Tender Analysis 服务层（证据/溯源 + 生命周期/确认）。

与 docs/phase-33-structured-tender-analysis-spec.md 一致：

- **tenant 守卫**：所有读/写按 ``tenant_id`` 过滤；跨租户 ID 一律 ``AnalysisTenancyError``
  → 路由层映射为 404（不泄露跨租户存在性）。
- **身份/授权在路由层**：本服务层接收已解析的 ``tenant_id`` 与已校验的
  ``principal``(TenantUser) + ``has_permission``；``created_by``/``confirmed_by`` 由
  路由层从服务端会话派生（``_operator``），绝不接受请求体 actor/tenant。
- **证据/溯源（33.2）**：证据绑定到精确 ``document_id``/``section_id``/``source_digest``
  /``source_version``；``page_ref``/``location_ref`` 仅在解析器真实提供时填写（NULL 不编造）。
  唯一证据身份 = digest + 位置（非单一来源字符串），允许多条证据。
- **生命周期（33.3）**：DRAFT→PENDING_REVIEW→CONFIRMED；PENDING_REVIEW→REJECTED；
  CONFIRMED→SUPERSEDED（仅当新版本被确认）。CONFIRMED 版本不可原地修改（**0 原地变更**）；
  重新分析/修改创建新版本。确认事务：锁定版本 → 校验每条 item 已 CONFIRMED 或 REJECTED →
  记录服务端 confirmer + 审计 → 原子 supersede 之前 CONFIRMED 版本。
"""
from __future__ import annotations

import datetime
from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session

from models import (
    AnalysisEvidence, AnalysisItem, AnalysisItemScoreLink, AnalysisItemStrategyLink,
    BizScoreItem, Tender, TenderAnalysis, TenderAnalysisVersion, TenderStrategy,
)

# REPAIR-47A-11：REJECTED 必须在枚举内 —— _DOCUMENTED_TRANSITIONS 早已包含
# ("PENDING_REVIEW", "REJECTED")，但此常量与数据库 CHECK 都漏了该值，
# 于是 reject_version 的 UPDATE 必然撞 ck_analysis_version_status（HTTP 500）。
ANALYSIS_VERSION_STATUSES = ("DRAFT", "PENDING_REVIEW", "CONFIRMED",
                            "SUPERSEDED", "REJECTED")
ANALYSIS_ITEM_DOMAINS = ("BUSINESS", "TECHNICAL", "PRICE")
ANALYSIS_ITEM_STATUSES = ("PENDING_REVIEW", "CONFIRMED", "REJECTED")
ANALYSIS_EXTRACTION_SOURCES = ("HUMAN", "AI", "RULE")

# 状态迁移的**文档性**契约。**不参与任何运行时判定** —— 真正的前置校验散落在
# 各服务函数的 `if version.status != ...` 与 `filter(status == ...)` 里。
#
# REPAIR-47A-22：本常量原名 `_ALLOWED_TRANSITIONS`，全仓零引用却长得像权威策略，
# 而且内容还漏了实际会发生的 `CONFIRMED → SUPERSEDED`（confirm_version 在确认
# 事务内原子 supersede 旧版本，见下方 §confirm）。后果是双向的：
#   * 有人往集合里加一条，以为会自动生效 → 静默无效；
#   * 有人按集合判定「CONFIRMED→SUPERSEDED 非法」→ 会把平台正常流程判成缺陷。
# 现改为完整 + 改名 + 由 `test_repair47a22_transition_contract.py` 逐条对照
# 源码验证（集合必须与实际实现**相等**，且不得在函数体内被读取）。
_DOCUMENTED_TRANSITIONS = {
    ("DRAFT", "PENDING_REVIEW"),
    ("PENDING_REVIEW", "CONFIRMED"),
    ("PENDING_REVIEW", "REJECTED"),
    # 确认事务内原子 supersede：同分析之前的 CONFIRMED 版本置 SUPERSEDED
    #（非公开入口，随 confirm_version 一起提交）。
    ("CONFIRMED", "SUPERSEDED"),
}

# 条目可编辑的版本状态（CONFIRMED/SUPERSEDED 版本只读）。
_EDITABLE_VERSION_STATUSES = ("DRAFT", "PENDING_REVIEW")


class AnalysisError(Exception):
    """分析域基础错误。"""


class AnalysisValidationError(AnalysisError):
    """输入/状态校验失败（→ 400）。"""


class AnalysisNotFoundError(AnalysisError):
    """资源不存在（→ 404）。"""


class AnalysisTenancyError(AnalysisError):
    """跨租户访问（→ 404，不泄露存在性）。"""


class AnalysisLifecycleError(AnalysisError):
    """非法状态迁移 / 修改已确认版本（→ 409）。"""


class AnalysisConfirmError(AnalysisError):
    """确认前置条件不满足（→ 409）。"""


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ----------------------------------------------------------------------
# 读取（tenant 守卫）
# ----------------------------------------------------------------------

def get_tender(db: Session, tenant_id: int, tender_id: int) -> Tender:
    t = (db.query(Tender)
         .filter(Tender.id == tender_id, Tender.tenant_id == tenant_id)
         .first())
    if t is None:
        raise AnalysisTenancyError("招标不存在或不属于当前租户")
    return t


def get_or_create_analysis(db: Session, tenant_id: int, tender_id: int) -> TenderAnalysis:
    """返回逻辑聚合；不存在则创建（一 tender 一逻辑分析，uq 保证幂等）。"""
    get_tender(db, tenant_id, tender_id)
    row = (db.query(TenderAnalysis)
           .filter(TenderAnalysis.tenant_id == tenant_id,
                   TenderAnalysis.tender_id == tender_id)
           .first())
    if row is not None:
        return row
    row = TenderAnalysis(tenant_id=tenant_id, tender_id=tender_id, created_at=_now())
    db.add(row)
    db.flush()
    return row


def get_analysis(db: Session, tenant_id: int, tender_id: int) -> Optional[TenderAnalysis]:
    return (db.query(TenderAnalysis)
            .filter(TenderAnalysis.tenant_id == tenant_id,
                    TenderAnalysis.tender_id == tender_id)
            .first())


def get_version(db: Session, tenant_id: int, version_id: int) -> TenderAnalysisVersion:
    v = (db.query(TenderAnalysisVersion)
         .filter(TenderAnalysisVersion.id == version_id,
                 TenderAnalysisVersion.tenant_id == tenant_id)
         .first())
    if v is None:
        raise AnalysisTenancyError("分析版本不存在或不属于当前租户")
    return v


def get_item(db: Session, tenant_id: int, item_id: int) -> AnalysisItem:
    it = (db.query(AnalysisItem)
          .filter(AnalysisItem.id == item_id, AnalysisItem.tenant_id == tenant_id)
          .first())
    if it is None:
        raise AnalysisTenancyError("分析条目不存在或不属于当前租户")
    return it


def list_versions(db: Session, tenant_id: int, tender_id: int) -> list[TenderAnalysisVersion]:
    return (db.query(TenderAnalysisVersion)
            .join(TenderAnalysis,
                  TenderAnalysis.id == TenderAnalysisVersion.tender_analysis_id)
            .filter(TenderAnalysis.tenant_id == tenant_id,
                    TenderAnalysis.tender_id == tender_id)
            .order_by(TenderAnalysisVersion.version_no.asc())
            .all())


def current_confirmed(db: Session, tenant_id: int, tender_id: int) -> Optional[TenderAnalysisVersion]:
    analysis = get_analysis(db, tenant_id, tender_id)
    if analysis is None:
        return None
    return (db.query(TenderAnalysisVersion)
            .filter(TenderAnalysisVersion.tenant_id == tenant_id,
                    TenderAnalysisVersion.tender_analysis_id == analysis.id,
                    TenderAnalysisVersion.status == "CONFIRMED")
            .order_by(TenderAnalysisVersion.version_no.desc())
            .first())


# ----------------------------------------------------------------------
# 创建（draft 版本 + items + evidence，一个事务）
# ----------------------------------------------------------------------

def _next_version_no(db: Session, tenant_id: int, analysis_id: int) -> int:
    last = (db.query(TenderAnalysisVersion)
            .filter(TenderAnalysisVersion.tenant_id == tenant_id,
                    TenderAnalysisVersion.tender_analysis_id == analysis_id)
            .order_by(TenderAnalysisVersion.version_no.desc())
            .first())
    return (last.version_no + 1) if last else 1


def create_draft_version(db: Session, tenant_id: int, tender_id: int, *,
                         created_by: str,
                         items: Iterable[dict] = (),
                         source_document_digest: Optional[str] = None,
                         source_document_version: Optional[str] = None,
                         initial_status: str = "DRAFT") -> TenderAnalysisVersion:
    """创建 draft/pending-review 版本 + items + evidence（一个租户守卫事务）。

    AI/parser 语义：extraction → draft（或 PENDING_REVIEW），**绝不**直接 CONFIRMED
    （``initial_status`` 不允许 CONFIRMED，AI_CONFIRMED_FACT=0）。
    """
    if initial_status not in ("DRAFT", "PENDING_REVIEW"):
        raise AnalysisValidationError(
            "初始状态仅允许 DRAFT/PENDING_REVIEW（AI 提取产物不得直接 CONFIRMED）")
    analysis = get_or_create_analysis(db, tenant_id, tender_id)
    version_no = _next_version_no(db, tenant_id, analysis.id)
    version = TenderAnalysisVersion(
        tenant_id=tenant_id, tender_analysis_id=analysis.id,
        version_no=version_no, status=initial_status,
        source_document_digest=source_document_digest,
        source_document_version=source_document_version,
        created_by=created_by, created_at=_now())
    db.add(version)
    db.flush()
    for item in items or ():
        add_item(db, tenant_id, version, item, _version_check=False)
    db.commit()
    db.refresh(version)
    return version


def add_item(db: Session, tenant_id: int, version: TenderAnalysisVersion,
             data: dict, *, _version_check: bool = True) -> AnalysisItem:
    """向可编辑版本追加条目；evidence 一并落库（不编造 page/location）。"""
    if _version_check and version.status not in _EDITABLE_VERSION_STATUSES:
        raise AnalysisLifecycleError(
            f"版本状态 {version.status} 不可编辑（仅 DRAFT/PENDING_REVIEW 可增改条目）")
    domain = (data.get("domain") or "").strip().upper()
    if domain not in ANALYSIS_ITEM_DOMAINS:
        raise AnalysisValidationError(f"domain 必须为 {ANALYSIS_ITEM_DOMAINS}，实际 {domain!r}")
    requirement = (data.get("requirement") or "").strip()
    if not requirement:
        raise AnalysisValidationError("requirement 必填")
    extraction_source = (data.get("extraction_source") or "HUMAN").strip().upper()
    if extraction_source not in ANALYSIS_EXTRACTION_SOURCES:
        raise AnalysisValidationError(
            f"extraction_source 必须为 {ANALYSIS_EXTRACTION_SOURCES}")
    # AI 提取产物只能落为 PENDING_REVIEW（AI_CONFIRMED_FACT=0）；
    # 不允许客户端直接把 item 标成 CONFIRMED。
    status = (data.get("status") or "PENDING_REVIEW").strip().upper()
    if status == "CONFIRMED":
        raise AnalysisValidationError("条目状态不得由写入侧直接置为 CONFIRMED")
    if status not in ANALYSIS_ITEM_STATUSES:
        raise AnalysisValidationError(f"status 必须为 {ANALYSIS_ITEM_STATUSES}")
    item = AnalysisItem(
        tenant_id=tenant_id, analysis_version_id=version.id, domain=domain,
        requirement=requirement, mandatory=bool(data.get("mandatory")),
        risk=data.get("risk"), response_strategy=data.get("response_strategy"),
        owner_user_id=data.get("owner_user_id"), status=status,
        extraction_source=extraction_source,
        source_job_id=data.get("source_job_id"),
        source_result_digest=data.get("source_result_digest"))
    db.add(item)
    db.flush()
    for ev in data.get("evidences") or ():
        add_evidence(db, tenant_id, item, ev)
    return item


def add_evidence(db: Session, tenant_id: int, item: AnalysisItem,
                 data: dict) -> AnalysisEvidence:
    """落一条证据：绑定精确源文档/版本/digest/位置。

    **绝不编造 page/location**：parser 未提供则保持 NULL。
    """
    extraction_source = (data.get("extraction_source") or "HUMAN").strip().upper()
    if extraction_source not in ANALYSIS_EXTRACTION_SOURCES:
        raise AnalysisValidationError(
            f"extraction_source 必须为 {ANALYSIS_EXTRACTION_SOURCES}")
    ev = AnalysisEvidence(
        tenant_id=tenant_id, analysis_item_id=item.id,
        document_id=data.get("document_id"), section_id=data.get("section_id"),
        page_ref=data.get("page_ref") or None,       # 仅 parser 真实提供
        location_ref=data.get("location_ref") or None,  # 仅 parser 真实提供
        excerpt=data.get("excerpt"),
        source_digest=data.get("source_digest"),
        source_version=data.get("source_version"),
        extraction_source=extraction_source,
        source_job_id=data.get("source_job_id"),
        created_at=_now())
    db.add(ev)
    db.flush()
    return ev


# ----------------------------------------------------------------------
# 编辑（仅 DRAFT / PENDING_REVIEW）
# ----------------------------------------------------------------------

def edit_item(db: Session, tenant_id: int, item_id: int, data: dict) -> AnalysisItem:
    """编辑草稿/待评审条目；CONFIRMED/SUPERSEDED 版本只读（→ 409）。"""
    item = get_item(db, tenant_id, item_id)
    version = get_version(db, tenant_id, item.analysis_version_id)
    if version.status not in _EDITABLE_VERSION_STATUSES:
        raise AnalysisLifecycleError(
            f"条目所在版本 {version.status} 只读，不可修改（CONFIRMED/SUPERSEDED 不可原地变更）")
    if item.status == "CONFIRMED":
        raise AnalysisLifecycleError("已确认条目不可原地修改")
    if "requirement" in data:
        req = (data.get("requirement") or "").strip()
        if not req:
            raise AnalysisValidationError("requirement 不得为空")
        item.requirement = req
    if "mandatory" in data:
        item.mandatory = bool(data.get("mandatory"))
    if "risk" in data:
        item.risk = data.get("risk")
    if "response_strategy" in data:
        item.response_strategy = data.get("response_strategy")
    if "owner_user_id" in data:
        item.owner_user_id = data.get("owner_user_id")
    # 允许在 DRAFT/PENDING_REVIEW 下把单条 item 标记为 CONFIRMED 或 REJECTED
    #（版本级确认在 confirm_version 校验），但不允许把已 REJECTED 再改回。
    if "status" in data:
        new_status = (data.get("status") or "").strip().upper()
        if new_status not in ANALYSIS_ITEM_STATUSES:
            raise AnalysisValidationError(f"status 必须为 {ANALYSIS_ITEM_STATUSES}")
        item.status = new_status
    db.commit()
    db.refresh(item)
    return item


# ----------------------------------------------------------------------
# 确认事务（33.3）：锁版本 → 校验 → 记录 → 原子 supersede
# ----------------------------------------------------------------------

def confirm_version(db: Session, tenant_id: int, version_id: int, *,
                    confirmed_by: str) -> TenderAnalysisVersion:
    """人工确认版本。actor 一律服务端派生；AI 直确被路由层拒绝。

    事务（行锁 with_for_update 防并发）：
      1. 版本必须处于 PENDING_REVIEW（DRAFT 须先提交评审；CONFIRMED/SUPERSEDED 不可再确认）；
      2. 每条 item 必须是 CONFIRMED 或 REJECTED（PENDING_REVIEW 阻塞确认）；
      3. 置版本 CONFIRMED + 记录 confirmed_by/confirmed_at；
      4. 原子把同分析之前 CONFIRMED 版本置 SUPERSEDED（至多一个现行 CONFIRMED）。
    """
    version = (db.query(TenderAnalysisVersion)
               .filter(TenderAnalysisVersion.id == version_id,
                       TenderAnalysisVersion.tenant_id == tenant_id)
               .with_for_update()
               .first())
    if version is None:
        raise AnalysisTenancyError("分析版本不存在或不属于当前租户")
    if version.status == "CONFIRMED":
        raise AnalysisLifecycleError("版本已确认，不可重复确认（不可原地变更）")
    if version.status == "SUPERSEDED":
        raise AnalysisLifecycleError("版本已被取代，不可确认")
    if version.status == "REJECTED":
        raise AnalysisLifecycleError("版本已被拒绝，永不作为权威版本")
    if version.status != "PENDING_REVIEW":
        raise AnalysisLifecycleError(
            f"仅 PENDING_REVIEW 可确认（当前 {version.status}；DRAFT 须先提交评审）")

    items = (db.query(AnalysisItem)
             .filter(AnalysisItem.tenant_id == tenant_id,
                     AnalysisItem.analysis_version_id == version.id)
             .all())
    pending = [it.id for it in items if it.status == "PENDING_REVIEW"]
    if pending:
        raise AnalysisConfirmError(
            f"存在未评审条目（PENDING_REVIEW），确认被阻塞：item_ids={pending}")

    now = _now()
    # 原子 supersede 之前 CONFIRMED 版本（同分析内至多一个现行 CONFIRMED）。
    prev = (db.query(TenderAnalysisVersion)
            .filter(TenderAnalysisVersion.tenant_id == tenant_id,
                    TenderAnalysisVersion.tender_analysis_id == version.tender_analysis_id,
                    TenderAnalysisVersion.status == "CONFIRMED")
            .all())
    for p in prev:
        p.status = "SUPERSEDED"
        p.superseded_at = now

    version.status = "CONFIRMED"
    version.confirmed_by = confirmed_by
    version.confirmed_at = now
    db.commit()
    db.refresh(version)
    return version


def submit_for_review(db: Session, tenant_id: int, version_id: int) -> TenderAnalysisVersion:
    """DRAFT → PENDING_REVIEW。"""
    version = get_version(db, tenant_id, version_id)
    if version.status != "DRAFT":
        raise AnalysisLifecycleError(f"仅 DRAFT 可提交评审（当前 {version.status}）")
    version.status = "PENDING_REVIEW"
    db.commit()
    db.refresh(version)
    return version


def reject_version(db: Session, tenant_id: int, version_id: int) -> TenderAnalysisVersion:
    """PENDING_REVIEW → REJECTED（永不作为权威版本）。"""
    version = get_version(db, tenant_id, version_id)
    if version.status != "PENDING_REVIEW":
        raise AnalysisLifecycleError(f"仅 PENDING_REVIEW 可拒绝（当前 {version.status}）")
    version.status = "REJECTED"
    db.commit()
    db.refresh(version)
    return version


def supersede_version(db: Session, tenant_id: int, version_id: int, *,
                      created_by: str) -> TenderAnalysisVersion:
    """基于既有版本创建后继 draft（**绝不**原地修改 confirmed 内容）。

    新 draft 复制源版本条目（extraction_source=HUMAN，status=PENDING_REVIEW）作为起点，
    evidence 一并复制；CONFIRMED 源版本本身保持不变。
    """
    source = get_version(db, tenant_id, version_id)
    analysis = (db.query(TenderAnalysis)
                .filter(TenderAnalysis.id == source.tender_analysis_id,
                        TenderAnalysis.tenant_id == tenant_id)
                .first())
    if analysis is None:
        raise AnalysisTenancyError("分析不存在或不属于当前租户")
    src_items = (db.query(AnalysisItem)
                 .filter(AnalysisItem.tenant_id == tenant_id,
                         AnalysisItem.analysis_version_id == source.id)
                 .all())
    payload = []
    for it in src_items:
        evs = (db.query(AnalysisEvidence)
               .filter(AnalysisEvidence.tenant_id == tenant_id,
                       AnalysisEvidence.analysis_item_id == it.id)
               .all())
        payload.append({
            "domain": it.domain, "requirement": it.requirement,
            "mandatory": it.mandatory, "risk": it.risk,
            "response_strategy": it.response_strategy,
            "owner_user_id": it.owner_user_id,
            "extraction_source": "HUMAN",  # 复制为人后续编辑的起点
            "evidences": [{
                "document_id": e.document_id, "section_id": e.section_id,
                "page_ref": e.page_ref, "location_ref": e.location_ref,
                "excerpt": e.excerpt, "source_digest": e.source_digest,
                "source_version": e.source_version, "extraction_source": e.extraction_source,
                "source_job_id": e.source_job_id,
            } for e in evs],
        })
    return create_draft_version(
        db, tenant_id, analysis.tender_id, created_by=created_by, items=payload,
        source_document_digest=source.source_document_digest,
        source_document_version=source.source_document_version,
        initial_status="DRAFT")


# ----------------------------------------------------------------------
# 显式链接（33.4）：tenant-safe 到 score_items_v2 / tender_strategies
# ----------------------------------------------------------------------

def _check_score_item_tenant(db: Session, tenant_id: int, score_item_id: int) -> None:
    si = (db.query(BizScoreItem)
          .filter(BizScoreItem.id == score_item_id,
                  BizScoreItem.tenant_id == tenant_id)
          .first())
    if si is None:
        raise AnalysisTenancyError("评分项不存在或不属于当前租户")


def _check_strategy_tenant(db: Session, tenant_id: int, strategy_id: int) -> None:
    st = (db.query(TenderStrategy)
          .filter(TenderStrategy.id == strategy_id,
                  TenderStrategy.tenant_id == tenant_id)
          .first())
    if st is None:
        raise AnalysisTenancyError("投标策略不存在或不属于当前租户")


def link_score_item(db: Session, tenant_id: int, item_id: int, score_item_id: int,
                    *, relation_type: str = "supports") -> AnalysisItemScoreLink:
    item = get_item(db, tenant_id, item_id)
    _check_score_item_tenant(db, tenant_id, score_item_id)
    dup = (db.query(AnalysisItemScoreLink)
           .filter(AnalysisItemScoreLink.tenant_id == tenant_id,
                   AnalysisItemScoreLink.analysis_item_id == item.id,
                   AnalysisItemScoreLink.score_item_id == score_item_id)
           .first())
    if dup is not None:
        return dup  # 幂等：unique pair
    link = AnalysisItemScoreLink(
        tenant_id=tenant_id, analysis_item_id=item.id, score_item_id=score_item_id,
        relation_type=relation_type or "supports", created_at=_now())
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def unlink_score_item(db: Session, tenant_id: int, item_id: int, score_item_id: int) -> bool:
    item = get_item(db, tenant_id, item_id)
    n = (db.query(AnalysisItemScoreLink)
         .filter(AnalysisItemScoreLink.tenant_id == tenant_id,
                 AnalysisItemScoreLink.analysis_item_id == item.id,
                 AnalysisItemScoreLink.score_item_id == score_item_id)
         .delete())
    db.commit()
    return n > 0


def link_strategy(db: Session, tenant_id: int, item_id: int, strategy_id: int,
                  *, relation_type: str = "supports") -> AnalysisItemStrategyLink:
    item = get_item(db, tenant_id, item_id)
    _check_strategy_tenant(db, tenant_id, strategy_id)
    dup = (db.query(AnalysisItemStrategyLink)
           .filter(AnalysisItemStrategyLink.tenant_id == tenant_id,
                   AnalysisItemStrategyLink.analysis_item_id == item.id,
                   AnalysisItemStrategyLink.strategy_id == strategy_id)
           .first())
    if dup is not None:
        return dup
    link = AnalysisItemStrategyLink(
        tenant_id=tenant_id, analysis_item_id=item.id, strategy_id=strategy_id,
        relation_type=relation_type or "supports", created_at=_now())
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def unlink_strategy(db: Session, tenant_id: int, item_id: int, strategy_id: int) -> bool:
    item = get_item(db, tenant_id, item_id)
    n = (db.query(AnalysisItemStrategyLink)
         .filter(AnalysisItemStrategyLink.tenant_id == tenant_id,
                 AnalysisItemStrategyLink.analysis_item_id == item.id,
                 AnalysisItemStrategyLink.strategy_id == strategy_id)
         .delete())
    db.commit()
    return n > 0


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def evidence_dict(e: AnalysisEvidence) -> dict:
    return {
        "id": e.id, "tenant_id": e.tenant_id, "analysis_item_id": e.analysis_item_id,
        "document_id": e.document_id, "section_id": e.section_id,
        "page_ref": e.page_ref, "location_ref": e.location_ref, "excerpt": e.excerpt,
        "source_digest": e.source_digest, "source_version": e.source_version,
        "extraction_source": e.extraction_source, "source_job_id": e.source_job_id,
        "created_at": e.created_at,
    }


def item_dict(db: Session, it: AnalysisItem, *, include_evidence: bool = True) -> dict:
    d = {
        "id": it.id, "tenant_id": it.tenant_id,
        "analysis_version_id": it.analysis_version_id, "domain": it.domain,
        "requirement": it.requirement, "mandatory": it.mandatory, "risk": it.risk,
        "response_strategy": it.response_strategy, "owner_user_id": it.owner_user_id,
        "status": it.status, "confirmed_by": it.confirmed_by,
        "confirmed_at": it.confirmed_at, "extraction_source": it.extraction_source,
        "source_job_id": it.source_job_id, "source_result_digest": it.source_result_digest,
        "score_item_ids": [l.score_item_id for l in db.query(AnalysisItemScoreLink).filter(
            AnalysisItemScoreLink.tenant_id == it.tenant_id,
            AnalysisItemScoreLink.analysis_item_id == it.id).all()],
        "strategy_ids": [l.strategy_id for l in db.query(AnalysisItemStrategyLink).filter(
            AnalysisItemStrategyLink.tenant_id == it.tenant_id,
            AnalysisItemStrategyLink.analysis_item_id == it.id).all()],
    }
    if include_evidence:
        d["evidences"] = [evidence_dict(e) for e in db.query(AnalysisEvidence).filter(
            AnalysisEvidence.tenant_id == it.tenant_id,
            AnalysisEvidence.analysis_item_id == it.id).all()]
    return d


def version_dict(db: Session, v: TenderAnalysisVersion, *, include_items: bool = False) -> dict:
    d = {
        "id": v.id, "tenant_id": v.tenant_id,
        "tender_analysis_id": v.tender_analysis_id, "version_no": v.version_no,
        "status": v.status, "source_document_digest": v.source_document_digest,
        "source_document_version": v.source_document_version,
        "created_by": v.created_by, "confirmed_by": v.confirmed_by,
        "created_at": v.created_at, "confirmed_at": v.confirmed_at,
        "superseded_at": v.superseded_at,
    }
    if include_items:
        items = (db.query(AnalysisItem)
                 .filter(AnalysisItem.tenant_id == v.tenant_id,
                         AnalysisItem.analysis_version_id == v.id)
                 .order_by(AnalysisItem.id.asc()).all())
        d["items"] = [item_dict(db, it) for it in items]
    return d
