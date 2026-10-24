"""Phase 32 — canonical 读收敛（唯一事实源 = canonical + 显式桥投影）。

规则（见 SPEC §3）：
- 只有**已建立显式桥**的 legacy 行才会被投影进 canonical 视图；
- **UNRESOLVED 行不投影**（不猜测、不用 ID 相等凑数）；
- 投影是 **read-time join**，不写任何数据（NO dual-write, NO bulk rewrite）；
- 全部按会话租户过滤（fail closed）。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from canonical_bridge import list_links
from models import (
    BidDocument, BidResult, BizProject, CanonicalEntityLink, Project, SubmissionEvidence, Tender,
)


def _link_board(db: Session, tenant_id: int, legacy_type: str, canonical_type: str):
    """返回 {(legacy_id, canonical_id): link}（只含有效桥）。"""
    links = list_links(db, tenant_id, legacy_type=legacy_type,
                       canonical_type=canonical_type)
    return {(lk.legacy_id, lk.canonical_id): lk for lk in links}


def _link_meta(link: CanonicalEntityLink) -> dict:
    return {
        "link_source": link.link_source,
        "link_source_ref": link.link_source_ref,
    }


# ----------------------------------------------------------------------
# 项目壳：canonical BizProject + legacy Project 投影
# ----------------------------------------------------------------------

def project_view(db: Session, tenant_id: int) -> list[dict]:
    """把「canonical BizProject」与「已桥接的 legacy Project」合并为统一读视图。

    同一 canonical BizProject 可能同时拥有 canonical 本体行与 legacy 投影行，
    此时合并为一条（``sources`` 列出数据来源），保证 canonical 视图不重复计数。
    """
    links = _link_board(db, tenant_id, "project", "biz_project")
    rows: dict[int, dict] = {}

    for link in links.values():
        project = (db.query(Project)
                   .filter(Project.id == link.legacy_id,
                           Project.tenant_id == tenant_id)
                   .first())
        if project is None:
            continue  # 桥两侧已有一侧越界/消失：跳过（fail closed，不猜测）
        row = rows.setdefault(link.canonical_id, {
            "biz_project_id": link.canonical_id,
            "sources": [],
            "legacy_project_id": project.id,
            "name": project.name,
            "code": project.project_code,
            "status": project.status,
            "stage": project.stage,
            "deadline": project.deadline,
            "resolution": "resolved",
            **_link_meta(link),
        })
        if "legacy" not in row["sources"]:
            row["sources"].append("legacy")

    for bp in (db.query(BizProject)
               .filter(BizProject.tenant_id == tenant_id)
               .order_by(BizProject.id).all()):
        row = rows.get(bp.id)
        if row is None:
            row = rows[bp.id] = {
                "biz_project_id": bp.id,
                "sources": [],
                "legacy_project_id": None,
                "name": bp.name,
                "code": bp.code,
                "status": bp.status,
                "stage": None,
                "deadline": None,
                "resolution": "canonical_only",
                "link_source": None,
                "link_source_ref": None,
            }
        if "canonical" not in row["sources"]:
            row["sources"].append("canonical")
        # canonical 本体行优先（canonical = single future write authority）
        row["name"] = bp.name
        row["code"] = bp.code
        row["status"] = bp.status
        if row["sources"] == ["canonical"]:
            row["project_id"] = bp.id
    for row in rows.values():
        row["tender_count"] = (
            db.query(Tender)
            .filter(Tender.tenant_id == tenant_id,
                    Tender.biz_project_id == row["biz_project_id"])
            .count()
        )
    return sorted(rows.values(), key=lambda item: item["biz_project_id"])


# ----------------------------------------------------------------------
# 招标：canonical Tender + legacy BidDocument 投影
# ----------------------------------------------------------------------

def tender_view(db: Session, tenant_id: int) -> list[dict]:
    links = _link_board(db, tenant_id, "bid_document", "tender")
    projected: dict[int, list[dict]] = {}
    for link in links.values():
        doc = (db.query(BidDocument)
               .filter(BidDocument.id == link.legacy_id,
                       BidDocument.tenant_id == tenant_id)
               .first())
        if doc is None:
            continue
        projected.setdefault(link.canonical_id, []).append({
            "bid_document_id": doc.id,
            "filename": doc.filename,
            "status": doc.status,
            **_link_meta(link),
        })

    rows = []
    for tender in (db.query(Tender)
                   .filter(Tender.tenant_id == tenant_id)
                   .order_by(Tender.id).all()):
        docs = projected.get(tender.id, [])
        rows.append({
            "tender_id": tender.id,
            "biz_project_id": tender.biz_project_id,
            "code": tender.code,
            "title": tender.title,
            "status": tender.status,
            "resolution": "resolved" if docs else "canonical_only",
            "projected_documents": docs,
        })
    return rows


# ----------------------------------------------------------------------
# 结果：canonical SubmissionEvidence + legacy BidResult 投影
# ----------------------------------------------------------------------

def result_view(db: Session, tenant_id: int) -> list[dict]:
    links = _link_board(db, tenant_id, "bid_result", "submission_evidence")
    rows = []
    for evidence in (db.query(SubmissionEvidence)
                     .filter(SubmissionEvidence.tenant_id == tenant_id)
                     .order_by(SubmissionEvidence.id).all()):
        legacy_rows = [
            _serialize_bid_result(db, tenant_id, legacy_id, link)
            for (legacy_id, canonical_id), link in links.items()
            if canonical_id == evidence.id
        ]
        legacy_rows = [row for row in legacy_rows if row is not None]
        rows.append({
            "evidence_id": evidence.id,
            # canonical 权威：project_id 引用 BizProject.id（非 legacy projects.id）
            "project_id": evidence.project_id,
            "biz_project_id": evidence.project_id,
            "result": evidence.result,
            "rank": evidence.rank,
            "bid_amount": evidence.bid_amount,
            # Phase 40 结果单一口径：金额/采购单位/依据/登记人一并暴露，
            # 使统计无需再回查 legacy 表（避免第二份口径）。
            "award_amount": evidence.award_amount,
            "procuring_unit": evidence.procuring_unit,
            "agency_unit": evidence.agency_unit,
            "reference": evidence.reference,
            "recorded_by": evidence.recorded_by,
            "resolution": "resolved" if legacy_rows else "canonical_only",
            "projected_results": legacy_rows,
        })
    return rows


def _serialize_bid_result(db: Session, tenant_id: int, legacy_id: int, link):
    result = (db.query(BidResult)
              .filter(BidResult.id == legacy_id,
                      BidResult.tenant_id == tenant_id)
              .first())
    if result is None:
        return None
    return {
        "bid_result_id": result.id,
        "result": result.result,
        "rank": result.rank,
        "bid_amount": result.bid_amount,
        **_link_meta(link),
    }


# ----------------------------------------------------------------------
# 收敛度盘点（EXPLICIT / DERIVED / MANUAL / UNRESOLVED，GUESSED 恒为 0）
# ----------------------------------------------------------------------

def _unresolved_count(db: Session, tenant_id: int, legacy_type: str,
                      canonical_type: str, model) -> int:
    total = db.query(model).filter(model.tenant_id == tenant_id).count()
    linked = len({lk.legacy_id for lk in list_links(
        db, tenant_id, legacy_type=legacy_type, canonical_type=canonical_type)})
    return max(total - linked, 0)


def convergence_summary(db: Session, tenant_id: int) -> dict:
    """按 link_source 盘点桥现状 + UNRESOLVED 规模（GUESSED 由 CK 保证恒为 0）。"""
    links = (db.query(CanonicalEntityLink)
             .filter(CanonicalEntityLink.tenant_id == tenant_id,
                     CanonicalEntityLink.voided_at.is_(None))
             .all())
    sources = {"proven": 0, "derived": 0, "manual": 0, "guessed": 0}
    for link in links:
        sources[link.link_source] = sources.get(link.link_source, 0) + 1
    unresolved = {
        "project_to_biz_project": _unresolved_count(
            db, tenant_id, "project", "biz_project", Project),
        "bid_document_to_tender": _unresolved_count(
            db, tenant_id, "bid_document", "tender", BidDocument),
        "bid_result_to_submission_evidence": _unresolved_count(
            db, tenant_id, "bid_result", "submission_evidence", BidResult),
    }
    return {
        "tenant_id": tenant_id,
        "explicit_links": len(links),
        "proven_links": sources["proven"],
        "derived_links": sources["derived"],
        "manual_links": sources["manual"],
        "guessed_links": sources["guessed"],
        "voided_links": (db.query(CanonicalEntityLink)
                         .filter(CanonicalEntityLink.tenant_id == tenant_id,
                                 CanonicalEntityLink.voided_at.is_not(None))
                         .count()),
        "unresolved": unresolved,
        "note": "UNRESOLVED 行保持未映射：不猜测、不按 ID 相等推断、不自动迁移",
    }
