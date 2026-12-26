"""TASK-017 — Solution Workspace 服务层（Solution / Chapter / Section / Requirement Mapping / Content / Version）。

链路（docs/task-roadmap.md）：
    Tender → Requirement → Solution → Chapter → Section
    → Requirement Mapping → AI Draft / Human Edit → Version

核心验收设计：
1. 【Requirement Mapping 真实关联】SolutionRequirementMapping.requirement_id
   真正指向 TASK-014 `Requirement`，不复制出另一套 Requirement。
2. 【边界继承】Solution 继承 tenant_id + tender_id（Tender 关联 BizProject），
   跨租户默认拒绝。
3. 【AI Draft ≠ Human Edit ≠ Final】SolutionContent.content_type 区分
   ai_draft / human_edit / final。
4. 【版本演进】SolutionVersion 记录每次内容变更的快照，version_no 递增，
   不简单覆盖正文；Solution.current_version 追踪当前版本。
5. 【人工修改保护】human_edit 内容不被后续 AI 操作无条件覆盖：
   AI 草稿写入时若 section 已有人工修改版本，则作为新版本追加，
   不覆盖既有 human_edit 快照；final 状态只能由人工确认触发。
6. 【只读引用】Solution 引用 TASK-015 BizScoreItem / TASK-016 TenderStrategy，
   仅作关联，不提供反向修改评分规则/策略的方法。

边界：
- 不实现 TASK-018 完整 Tender Operations Loop / TASK-019 AI Review /
  TASK-020 Score Simulation；不触碰 MCP / WorkBuddy / External AI Execution。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database import serialize
from models import (
    BizScoreItem,
    Requirement,
    Solution,
    SolutionChapter,
    SolutionContent,
    SolutionRequirementMapping,
    SolutionSection,
    SolutionVersion,
    TenderStrategy,
)
from tenant import get_tenant
from tender import get_tender, CrossTenantError
from strategy import get_strategy


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class SolutionError(Exception):
    """方案域基础错误。"""


class SolutionNotFoundError(SolutionError):
    """方案不存在。"""


class RequirementMappingError(SolutionError):
    """需求映射错误。"""


class VersionError(SolutionError):
    """版本操作错误。"""


# ----------------------------------------------------------------------
# Solution
# ----------------------------------------------------------------------

def create_solution(db: Session, tenant_id: int, tender_id: int, name: str,
                    description: str = "", strategy_id: int | None = None) -> Solution:
    name = (name or "").strip()
    if not name:
        raise SolutionError("方案名称不能为空")
    get_tenant(db, tenant_id)
    t = get_tender(db, tender_id)
    if t.tenant_id != tenant_id:
        raise CrossTenantError("招标不属于指定租户，拒绝跨租户绑定")
    if strategy_id is not None:
        s = get_strategy(db, strategy_id)
        if s.tenant_id != tenant_id:
            raise CrossTenantError("策略不属于指定租户，拒绝跨租户绑定")
    sol = Solution(tenant_id=tenant_id, tender_id=tender_id,
                   strategy_id=strategy_id, name=name, description=description)
    db.add(sol)
    db.commit()
    db.refresh(sol)
    return sol


def get_solution(db: Session, solution_id: int) -> Solution:
    s = db.query(Solution).filter(Solution.id == solution_id).first()
    if not s:
        raise SolutionNotFoundError(f"方案不存在: {solution_id}")
    return s


def list_solutions(db: Session, tenant_id: int) -> list[Solution]:
    return (db.query(Solution).filter(Solution.tenant_id == tenant_id)
            .order_by(Solution.id).all())


def _assert_solution_tenant(db, tenant_id: int, solution_id: int) -> Solution:
    s = get_solution(db, solution_id)
    if s.tenant_id != tenant_id:
        raise CrossTenantError("方案不属于指定租户，拒绝跨租户访问")
    return s


def _assert_section_in_solution(db, tenant_id: int, solution_id: int,
                                section_id: int) -> SolutionSection:
    """校验 section 确实属于 solution（经 chapter 归属），fail closed。

    REPAIR-47A-10：``solution_sections`` **没有** ``solution_id`` 列，归属链是
    ``solution_sections.chapter_id → solution_chapters.solution_id``。此前
    ``write_content`` / ``list_section_versions`` / ``map_requirement`` 只校验
    "section 属于本租户"，于是同租户内

        POST /api/solutions/{solA}/sections/{solB 的小节}/content

    实测返回 200 并同时污染三处：
      - 正文写进 **solB 的小节**；
      - ``SolutionVersion`` 记在 **solA** 名下（版本与正文分属不同方案）；
      - ``solA.current_version`` 被无意义递增（实测 0→1），此后按方案查版本
        会看到与正文不对应的编号。
    读侧同理：``GET /api/solutions/{solA}/sections/{solB 的小节}/versions``
    会把 solB 的正文当成 solA 的返回（同租户对象级越界）。

    语义选择：按**资源不存在**处理（404 / ``SolutionNotFoundError``），
    与 ``get_biz_project_api`` 及 ``_assert_solution_tenant`` 一致 ——
    不告诉调用方"该 id 存在但属于别的方案"，避免同租户内枚举他人小节。
    """
    sec = (db.query(SolutionSection)
           .filter(SolutionSection.id == section_id).first())
    if sec is None or sec.tenant_id != tenant_id:
        raise SolutionNotFoundError(f"小节不存在: {section_id}")
    ch = (db.query(SolutionChapter)
          .filter(SolutionChapter.id == sec.chapter_id).first())
    if ch is None or ch.tenant_id != tenant_id or ch.solution_id != solution_id:
        raise SolutionNotFoundError(f"小节不存在: {section_id}")
    return sec


# ----------------------------------------------------------------------
# Chapter / Section
# ----------------------------------------------------------------------

def add_chapter(db: Session, tenant_id: int, solution_id: int, title: str,
                order_index: int = 0) -> SolutionChapter:
    _assert_solution_tenant(db, tenant_id, solution_id)
    title = (title or "").strip()
    if not title:
        raise SolutionError("章节标题不能为空")
    c = SolutionChapter(tenant_id=tenant_id, solution_id=solution_id,
                        title=title, order_index=order_index)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def add_section(db: Session, tenant_id: int, chapter_id: int, title: str,
                order_index: int = 0) -> SolutionSection:
    ch = db.query(SolutionChapter).filter(SolutionChapter.id == chapter_id).first()
    if not ch:
        raise SolutionError("章节不存在")
    if ch.tenant_id != tenant_id:
        raise CrossTenantError("章节不属于指定租户，拒绝跨租户访问")
    title = (title or "").strip()
    if not title:
        raise SolutionError("小节标题不能为空")
    s = SolutionSection(tenant_id=tenant_id, chapter_id=chapter_id,
                        title=title, order_index=order_index)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


# ----------------------------------------------------------------------
# Requirement Mapping（真实关联 TASK-014 Requirement）
# ----------------------------------------------------------------------

def map_requirement(db: Session, tenant_id: int, solution_id: int,
                    section_id: int, requirement_id: int,
                    score_item_id: int | None = None) -> SolutionRequirementMapping:
    """把方案小节映射到 TASK-014 的真实 Requirement（requirement_id FK）。"""
    _assert_solution_tenant(db, tenant_id, solution_id)
    # REPAIR-47A-10：映射的 section 必须属于本方案，否则会出现
    # "方案A 的需求映射指向方案B 的小节"（同租户错位）。
    _assert_section_in_solution(db, tenant_id, solution_id, section_id)
    # 真实关联 TASK-014 Requirement（不复制）
    req = db.query(Requirement).filter(Requirement.id == requirement_id).first()
    if not req:
        raise RequirementMappingError(f"招标要求不存在: {requirement_id}")
    if req.tenant_id != tenant_id:
        raise CrossTenantError("招标要求不属于指定租户，拒绝跨租户绑定")
    # 校验 requirement 属于同一 tender（solution 的 tender）
    sol = get_solution(db, solution_id)
    if req.tender_id != sol.tender_id:
        raise RequirementMappingError(
            f"招标要求(#{req.id})不属于本方案所属招标(#{sol.tender_id})")
    if score_item_id is not None:
        it = db.query(BizScoreItem).filter(BizScoreItem.id == score_item_id).first()
        if not it or it.tenant_id != tenant_id:
            raise CrossTenantError("评分项不存在或不属于指定租户")
    m = SolutionRequirementMapping(tenant_id=tenant_id, solution_id=solution_id,
                                   section_id=section_id, requirement_id=requirement_id,
                                   score_item_id=score_item_id)
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def list_mappings(db: Session, tenant_id: int, solution_id: int) -> list[SolutionRequirementMapping]:
    _assert_solution_tenant(db, tenant_id, solution_id)
    return (db.query(SolutionRequirementMapping)
            .filter(SolutionRequirementMapping.tenant_id == tenant_id,
                    SolutionRequirementMapping.solution_id == solution_id)
            .order_by(SolutionRequirementMapping.id).all())


# ----------------------------------------------------------------------
# 版本化内容（AI Draft / Human Edit / Final）
# ----------------------------------------------------------------------

CONTENT_TYPES = ("ai_draft", "human_edit", "final")


def _next_version_no(db: Session, solution_id: int) -> int:
    sol = get_solution(db, solution_id)
    nxt = (sol.current_version or 0) + 1
    sol.current_version = nxt
    return nxt


def write_content(db: Session, tenant_id: int, solution_id: int, section_id: int,
                  content: str, content_type: str,
                  source: str = "ai", note: str = "", *, commit: bool = True) -> dict:
    """写入版本化正文，返回 {content, version_no, warning}。

    【版本演进】每次写入生成新 SolutionVersion + SolutionContent 快照，
    version_no 递增，不覆盖既有版本。

    【人工修改保护】若 section 已存在 human_edit 内容，而本次为 AI 草稿，
    则作为新版本追加并返回 warning（不覆盖人工修改快照）。

    【AI Draft ≠ Final】final 只能由人工确认触发（source="human" 且显式指定）；
    AI 写入不允许直接产生 final。
    """
    _assert_solution_tenant(db, tenant_id, solution_id)
    # REPAIR-47A-10：必须确认 section 属于本方案。缺这一步时
    # POST /api/solutions/{solA}/sections/{solB 的小节}/content 会 200：
    # 正文落进 solB 的小节、SolutionVersion 记在 solA 名下、
    # solA.current_version 被无意义递增（实测 0→1）。
    _assert_section_in_solution(db, tenant_id, solution_id, section_id)
    if content_type not in CONTENT_TYPES:
        raise VersionError(f"非法内容类型: {content_type}")

    warning = ""
    # final 只能人工确认
    if content_type == "final" and source != "human":
        raise VersionError("final 版本只能由人工确认产生，AI 不能直接标记最终版")
    # 人工修改保护：AI 草稿遇到已有 human_edit
    has_human_edit = (db.query(SolutionContent)
                      .filter(SolutionContent.section_id == section_id,
                              SolutionContent.content_type == "human_edit")
                      .first())
    if content_type == "ai_draft" and has_human_edit:
        warning = ("检测到该小节已有人工修改版本，AI 草稿作为新版本追加，"
                   "不覆盖人工修改。")

    vno = _next_version_no(db, solution_id)
    sc = SolutionContent(tenant_id=tenant_id, section_id=section_id,
                         content_type=content_type, content=content,
                         version_no=vno, source=source)
    db.add(sc)
    sv = SolutionVersion(tenant_id=tenant_id, solution_id=solution_id,
                         version_no=vno, content_type=content_type,
                         note=note or f"{content_type} v{vno}")
    db.add(sv)
    if commit:
        db.commit()
    else:
        db.flush()

    return {"content_id": sc.id, "version_no": vno,
            "content_type": content_type, "warning": warning}


def list_section_versions(db: Session, tenant_id: int, solution_id: int,
                          section_id: int) -> list[SolutionContent]:
    _assert_solution_tenant(db, tenant_id, solution_id)
    # REPAIR-47A-10：读侧同样必须绑定归属。缺这一步时
    # GET /api/solutions/{solA}/sections/{solB 的小节}/versions 会把
    # solB 的正文当成 solA 的返回（实测 200 + 内容原样泄露）。
    _assert_section_in_solution(db, tenant_id, solution_id, section_id)
    return (db.query(SolutionContent)
            .filter(SolutionContent.section_id == section_id)
            .order_by(SolutionContent.version_no).all())


def list_solution_versions(db: Session, tenant_id: int, solution_id: int) -> list[SolutionVersion]:
    _assert_solution_tenant(db, tenant_id, solution_id)
    return (db.query(SolutionVersion)
            .filter(SolutionVersion.solution_id == solution_id)
            .order_by(SolutionVersion.version_no).all())


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _solution_dict(s: Solution) -> dict:
    return serialize(s)


def _content_dict(c: SolutionContent) -> dict:
    return serialize(c)
