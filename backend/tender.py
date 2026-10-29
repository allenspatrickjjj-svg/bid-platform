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

import datetime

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


class RequirementNotFoundError(TenderNotFoundError):
    """招标要求不存在（或不属于当前租户）。"""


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


# Phase 59：废标自查项人工核对状态枚举（仅 disqualification 行可写）。
CHECK_STATUSES = ("unchecked", "satisfied", "unsatisfied")
CHECK_STATUS_LABELS = {
    "unchecked": "未核",
    "satisfied": "满足",
    "unsatisfied": "不满足",
}


def set_requirement_check(db: Session, tenant_id: int, tender_id: int,
                          requirement_id: int, check_status: str,
                          *, checked_by: str | None) -> Requirement:
    """人工设置某条废标/否决自查项的核对状态（Phase 59）。

    红线：
    - 仅 ``category == 'disqualification'`` 的自查项可核对；普通资格/技术/商务
      要求一律拒绝（不借本通道改普通要求）。
    - 核对状态只能人工设置：``checked_by`` 由调用方（路由）从服务端身份主体派生，
      ``checked_at`` 在本函数服务端生成；不接受客户端传入核对人/时间。
    - 行锁（with_for_update）保证「校验 + 写入」原子；严格按 (id, tenant, tender)
      定位，跨租户/他招标 → 不存在（404），不暴露存在性。
    - 置回 ``unchecked`` 时清空核对人与时间；满足/不满足均落核对人与时间，
      但**绝不**据此触发任何废标/否决判定。
    """
    _assert_tender_tenant(db, tenant_id, tender_id)
    status = (check_status or "").strip()
    if status not in CHECK_STATUSES:
        raise TenderError(f"非法核对状态: {check_status}")
    r = (db.query(Requirement)
         .filter(Requirement.id == requirement_id,
                 Requirement.tenant_id == tenant_id,
                 Requirement.tender_id == tender_id)
         .with_for_update()
         .first())
    if r is None:
        raise RequirementNotFoundError(f"招标要求不存在: {requirement_id}")
    if r.category != "disqualification":
        raise TenderError("仅废标/否决条款自查项可设置核对状态")

    r.check_status = status
    if status == "unchecked":
        r.checked_by = None
        r.checked_at = None
    else:
        r.checked_by = (checked_by or "").strip() or None
        r.checked_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    db.commit()
    db.refresh(r)
    return r


# Phase 60：废标自查项「招标级」核对汇总（只读聚合，零迁移/零写操作）。
# 仅统计 category='disqualification' 行；汇总状态仅作人工核对提示，
# 绝不据此自动判定废标/否决。无自查项的招标不列入结果。

# Phase 62 — 投标截止倒计时 × 自查核对的临期风险投影（只读，additive 扩展
# Phase 60 overview）。截止时间取 ``Tender.bid_deadline``（字符串列），
# 归一口径与 ``routers/home.py::_deadline_date`` 一致（前 10 字符
# "%Y-%m-%d"，解析失败 fail closed 为 None）。压力档仅作人工把关提示，
# 不触发任何提醒/推送/废标判定。

def _deadline_date(value):
    """把 ``Tender.bid_deadline`` 归一为 ``date``；无法解析时 None（fail closed）。

    ``bid_deadline`` 是字符串列（如 ``'2026-12-20 09:30'``），兼容
    datetime/date 对象与字符串；空白/非法文本一律视为「无截止」。
    """
    if value is None:
        return None
    if hasattr(value, "date"):
        return value.date()
    s = str(value).strip()
    if not s:
        return None
    try:
        return datetime.datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _deadline_pressure(days_left):
    """日历日差 → 临期压力档（Phase 62）。

    ``overdue`` 已过截止 / ``critical`` 0–3 天 / ``soon`` 4–7 天 /
    ``normal`` 8 天以上 / ``none`` 无截止或不可解析。
    """
    if days_left is None:
        return "none"
    if days_left < 0:
        return "overdue"
    if days_left <= 3:
        return "critical"
    if days_left <= 7:
        return "soon"
    return "normal"


def abolition_check_overview(db: Session, tenant_id: int, *,
                             now: datetime.datetime | None = None) -> dict:
    """按招标汇总废标/否决自查项的人工核对状态（Phase 60，只读）。

    Phase 62 additive：每招标附投标截止倒计时投影（``bid_deadline`` /
    ``days_left`` / ``pressure``），把「临期 × 待核对」风险显式化；
    存量字段与 totals 结构不变（Phase 60 前端/测试零破坏）。

    返回结构::

        {
          "tenders": [
            {"tender_id": int, "tender_title": str,
             "total": int, "satisfied": int, "unsatisfied": int,
             "unchecked": int, "last_checked_at": str | None,
             "bid_deadline": str | None, "days_left": int | None,
             "pressure": "overdue"|"critical"|"soon"|"normal"|"none"},
            ...
          ],
          "totals": {"tenders": int, "total": int, "satisfied": int,
                     "unsatisfied": int, "unchecked": int},
        }

    红线：
    - 只读：不写库、不改任何核对状态、不触发任何废标/否决判定；
      汇总仅服务于「投标前逐条核对完毕」的人工把关提示。
    - 仅 ``category == 'disqualification'`` 计入；普通资格/技术/商务
      要求（即使挂在同招标下）不进入统计。
    - 严格按 tenant_id 隔离，跨租户不可见。
    - 无自查项的招标不出现（不制造「零项=已清」的假象）。
    - ``last_checked_at`` 取该招标非空 ``checked_at`` 的最大值
      （服务端生成的 "%Y-%m-%d %H:%M" 定长格式，字典序即时序）。
    - Phase 62 倒计时同样只读：``days_left`` 为日历日差
      （截止日 − 今天；负数=已过），``pressure`` 为时间压力档；
      不联动 Phase 38 提醒/推送（自查待核数动态变化，exactly-once
      语义不匹配，推送类提醒继续搁置）。
    """
    now = now or datetime.datetime.now()
    rows = (db.query(Requirement)
            .filter(Requirement.tenant_id == tenant_id,
                    Requirement.category == "disqualification")
            .order_by(Requirement.tender_id, Requirement.id)
            .all())

    per_tender: dict[int, dict] = {}
    for r in rows:
        agg = per_tender.get(r.tender_id)
        if agg is None:
            agg = {"tender_id": r.tender_id,
                   "total": 0, "satisfied": 0, "unsatisfied": 0,
                   "unchecked": 0, "_last_checked_at": None}
            per_tender[r.tender_id] = agg
        agg["total"] += 1
        status = r.check_status or "unchecked"
        if status == "satisfied":
            agg["satisfied"] += 1
        elif status == "unsatisfied":
            agg["unsatisfied"] += 1
        else:
            agg["unchecked"] += 1
        checked_at = (r.checked_at or "").strip()
        if checked_at and (agg["_last_checked_at"] is None
                           or checked_at > agg["_last_checked_at"]):
            agg["_last_checked_at"] = checked_at

    tenders = []
    for tender_id in sorted(per_tender):
        agg = per_tender[tender_id]
        t = db.query(Tender).filter(Tender.id == tender_id).first()
        raw_deadline = ((str(t.bid_deadline).strip() or None)
                        if t is not None and t.bid_deadline else None)
        d = _deadline_date(raw_deadline)
        days_left = (d - now.date()).days if d is not None else None
        tenders.append({
            "tender_id": tender_id,
            "tender_title": t.title if t is not None else "",
            "total": agg["total"],
            "satisfied": agg["satisfied"],
            "unsatisfied": agg["unsatisfied"],
            "unchecked": agg["unchecked"],
            "last_checked_at": agg["_last_checked_at"],
            # Phase 62 additive：截止倒计时投影（只读）
            "bid_deadline": raw_deadline,
            "days_left": days_left,
            "pressure": _deadline_pressure(days_left),
        })

    totals = {
        "tenders": len(tenders),
        "total": sum(t["total"] for t in tenders),
        "satisfied": sum(t["satisfied"] for t in tenders),
        "unsatisfied": sum(t["unsatisfied"] for t in tenders),
        "unchecked": sum(t["unchecked"] for t in tenders),
    }
    return {"tenders": tenders, "totals": totals}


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
