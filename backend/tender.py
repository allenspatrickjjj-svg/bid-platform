"""TASK-014 — Tender / Document Domain 服务层。

职责（docs/task-roadmap.md）：
- Tender（招标）、TenderDocument（招标文件）、TenderSection（章节）、Requirement（要求）。
- 全部按 tenant_id 隔离，跨租户默认拒绝。
- Tender 关联 TASK-013 的 BizProject（可选）。

边界：
- 本 TASK 只建招标业务域基础；
- 不实现 Scoring（TASK-015）/Strategy（TASK-016）等。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database import serialize
from models import (
    Requirement,
    Tender,
    TenderDocument,
    TenderSection,
)
from tenant import get_tenant
from enterprise import (
    CrossTenantError,
    get_biz_project,
)


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class TenderError(Exception):
    """招标域基础错误。"""


class TenderNotFoundError(TenderError):
    """招标不存在。"""


class TenderDocumentNotFoundError(TenderError):
    """招标文档不存在。"""


# ----------------------------------------------------------------------
# Tender
# ----------------------------------------------------------------------

def create_tender(db: Session, tenant_id: int, title: str,
                  biz_project_id: int | None = None,
                  code: str = "", tenderer: str = "", agency: str = "",
                  budget: float | None = None,
                  bid_deadline: str = "", open_time: str = "") -> Tender:
    title = (title or "").strip()
    if not title:
        raise TenderError("招标名称不能为空")
    get_tenant(db, tenant_id)
    if biz_project_id is not None:
        p = get_biz_project(db, biz_project_id)
        if p.tenant_id != tenant_id:
            raise CrossTenantError("项目不属于指定租户，拒绝跨租户绑定")
    t = Tender(tenant_id=tenant_id, title=title, biz_project_id=biz_project_id,
               code=code or "", tenderer=tenderer, agency=agency,
               budget=budget, bid_deadline=bid_deadline, open_time=open_time)
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def get_tender(db: Session, tender_id: int) -> Tender:
    t = db.query(Tender).filter(Tender.id == tender_id).first()
    if not t:
        raise TenderNotFoundError(f"招标不存在: {tender_id}")
    return t


def list_tenders(db: Session, tenant_id: int) -> list[Tender]:
    return (db.query(Tender).filter(Tender.tenant_id == tenant_id)
            .order_by(Tender.id).all())


def _assert_tender_tenant(db, tenant_id: int, tender_id: int) -> Tender:
    t = get_tender(db, tender_id)
    if t.tenant_id != tenant_id:
        raise CrossTenantError("招标不属于指定租户，拒绝跨租户访问")
    return t


# ----------------------------------------------------------------------
# TenderDocument
# ----------------------------------------------------------------------

def add_tender_document(db: Session, tenant_id: int, tender_id: int,
                        title: str, file_type: str = "pdf",
                        content: str = "") -> TenderDocument:
    _assert_tender_tenant(db, tenant_id, tender_id)
    title = (title or "").strip()
    if not title:
        raise TenderError("文档标题不能为空")
    d = TenderDocument(tenant_id=tenant_id, tender_id=tender_id,
                       title=title, file_type=file_type, content=content)
    db.add(d)
    db.commit()
    db.refresh(d)
    return d


def list_tender_documents(db: Session, tenant_id: int, tender_id: int) -> list[TenderDocument]:
    _assert_tender_tenant(db, tenant_id, tender_id)
    return (db.query(TenderDocument)
            .filter(TenderDocument.tenant_id == tenant_id,
                    TenderDocument.tender_id == tender_id)
            .order_by(TenderDocument.id).all())


# ----------------------------------------------------------------------
# TenderSection & Requirement
# ----------------------------------------------------------------------

def add_tender_section(db: Session, tenant_id: int, tender_id: int,
                       title: str, order_index: int = 0,
                       document_id: int | None = None,
                       content: str = "") -> TenderSection:
    _assert_tender_tenant(db, tenant_id, tender_id)
    title = (title or "").strip()
    if not title:
        raise TenderError("章节标题不能为空")
    s = TenderSection(tenant_id=tenant_id, tender_id=tender_id, title=title,
                      order_index=order_index, document_id=document_id,
                      content=content)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def add_requirement(db: Session, tenant_id: int, tender_id: int,
                    name: str, category: str = "technical",
                    section_id: int | None = None,
                    requirement_type: str = "must",
                    content: str = "", source_ref: str = "") -> Requirement:
    _assert_tender_tenant(db, tenant_id, tender_id)
    name = (name or "").strip()
    if not name:
        raise TenderError("要求名称不能为空")
    r = Requirement(tenant_id=tenant_id, tender_id=tender_id, name=name,
                    category=category, section_id=section_id,
                    requirement_type=requirement_type, content=content,
                    source_ref=source_ref)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def list_requirements(db: Session, tenant_id: int, tender_id: int) -> list[Requirement]:
    _assert_tender_tenant(db, tenant_id, tender_id)
    return (db.query(Requirement)
            .filter(Requirement.tenant_id == tenant_id,
                    Requirement.tender_id == tender_id)
            .order_by(Requirement.id).all())


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _tender_dict(t: Tender) -> dict:
    return serialize(t)


def _doc_dict(d: TenderDocument) -> dict:
    return serialize(d)


def _section_dict(s: TenderSection) -> dict:
    return serialize(s)


def _requirement_dict(r: Requirement) -> dict:
    return serialize(r)
