"""Phase 55 — 招标文件解析结果「一键分发自动填充」编排服务。

定位（效率工具，不是新解析器）：
- 解析能力复用既有底座（``routers/biddoc`` 的 LLM/规则解析、``project_basic_parser``
  的确定性抽取）。本服务只做**分发编排**：把一次解析的结构化结果，按业务区段灌入
  canonical 表单，消除「解析停在屏幕上、逐页手工录入」。
- 七个可分发区段（由调用方显式勾选，代表人工一次确认）：
    * ``basic``        —— canonical 项目（BizProject）+ 招标（Tender）元数据；
    * ``score``        —— 评分卡（ScoreCard）+ 评分项（BizScoreItem）；
    * ``abolishments`` —— 废标/否决条款落为投标自查清单（Requirement，category=disqualification）；
    * ``tasks``        —— canonical 投标任务（CanonicalBidTask）；
    * ``inquiries``    —— 由疑问点（risks）生成待发函问询（CanonicalInquiry）；
    * ``letters``      —— 由疑问点（risks）生成正式澄清函草稿（InquiryLetter，DRAFT 空正文）；
    * ``milestones``   —— 依据投标截止时间倒排七节点里程碑。

治理红线（不可由调用方绕过）：
- **解析结果 ≠ 最终数据**：只写可编辑草稿/待办，绝不触发批准/冻结/递交；写哪些区段
  必须由调用方在 ``sections`` 中显式给出。
- **不虚构**：``engine=simulated`` 时评分项/任务/疑问点来自内置**示例样例**而非本次
  招标文件，默认拒绝落库（``SimulatedParseError`` → 路由 409）；仅当显式
  ``allow_simulated=True``（前端警示勾选）才放行，并在审计中如实留痕。
- **租户隔离**：所有读取与下游写入均按 ``tenant_id`` 作用；跨租户项目/招标拒绝。
- **幂等去重**：同一解析对同一目标重复分发，按自然键去重，不产生重复记录。
- **废标条款只作自查清单**：``abolishments`` 落库为 category=disqualification 的
  Requirement（must），仅供投标前人工逐条核对，**不参与、不触发任何废标/否决判定**。
- **澄清函只建空正文 DRAFT**：``letters`` 复用 inquiry_service 落正式 ``InquiryLetter``，
  分发时**不批量调 AI 起草、绝不自动发函**；正文由用户在澄清函工作台对单封函点
  「AI 起草」（advisory），发函前服务强约束必须有正文（Phase 39.2）。
"""
from __future__ import annotations

import json
import re
from typing import Optional

from sqlalchemy.orm import Session

from enterprise import (
    BizProjectNotFoundError,
    CrossTenantError,
    create_biz_project,
    get_biz_project,
)
import inquiry_service
from milestone_service import MilestoneValidationError, backplan
from models import (
    BidDocument,
    BizProject,
    CanonicalBidTask,
    CanonicalInquiry,
    InquiryLetter,
    Requirement,
    ScoreCard,
    Tender,
)
import scoring as scoring_service
import tender as tender_service

# 区段 → 该分发所需的 RBAC 权限点（路由据此做按域 fail-closed 预检）
SECTION_PERMISSIONS = {
    "basic": "tender.write",
    "score": "tender.write",
    "abolishments": "tender.write",
    "tasks": "task.write",
    "inquiries": "inquiry.write",
    "letters": "inquiry.write",
    "milestones": "milestone.write",
}
ALL_SECTIONS = tuple(SECTION_PERMISSIONS.keys())

# 中文评分类别 → canonical 英文枚举
_SCORE_CATEGORY_MAP = {
    "技术": "technical",
    "商务": "business",
    "价格": "price",
}
_VALID_SCORE_CATEGORIES = {"technical", "business", "qualification", "service", "price"}


class DocAutofillError(Exception):
    """分发编排基础错误（路由映射 400）。"""


class SimulatedParseError(DocAutofillError):
    """simulated 解析结果未经显式许可不得落库（路由映射 409）。"""


# ----------------------------------------------------------------------
# 解析结果载入与规整
# ----------------------------------------------------------------------

def load_parsed_document(db: Session, tenant_id: int, document_id: int) -> dict:
    """按租户读取已持久化的 BidDocument 解析结果；跨租户/缺失 → 404 语义错误。"""
    doc = (db.query(BidDocument)
           .filter(BidDocument.id == document_id,
                   BidDocument.tenant_id == tenant_id)
           .first())
    if doc is None:
        raise DocAutofillError(f"解析文档不存在: {document_id}")
    try:
        parsed = json.loads(doc.parsed_json or "{}")
    except (TypeError, ValueError) as exc:
        raise DocAutofillError("解析文档结果损坏，无法分发") from exc
    if not isinstance(parsed, dict):
        raise DocAutofillError("解析文档结果结构非法")
    parsed.setdefault("engine", doc.engine or "simulated")
    return parsed


def _coerce_sections(sections) -> list[str]:
    if not sections:
        raise DocAutofillError("至少勾选一个待分发区段")
    chosen = []
    for s in sections:
        key = str(s or "").strip()
        if key not in SECTION_PERMISSIONS:
            raise DocAutofillError(f"未知分发区段: {key}")
        if key not in chosen:
            chosen.append(key)
    return chosen


def _info(parsed: dict) -> dict:
    info = parsed.get("project_info") or {}
    return info if isinstance(info, dict) else {}


def _budget_to_wanyuan(raw) -> Optional[float]:
    """把『1280 万元 / 1.28 亿元 / 12800000 元』折算为万元；无法解析 → None（不臆造）。"""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip().replace(",", "").replace("，", "")
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    if not m:
        return None
    value = float(m.group(1))
    if "亿" in text:
        return round(value * 10000.0, 4)
    if "万" in text:
        return round(value, 4)
    if "元" in text:
        return round(value / 10000.0, 4)
    # 纯数字：project_basic_parser 已统一折算为万元，按万元处理
    return round(value, 4)


def _normalize_score_category(raw: str) -> str:
    cat = _SCORE_CATEGORY_MAP.get(str(raw or "").strip())
    return cat if cat in _VALID_SCORE_CATEGORIES else "technical"


# ----------------------------------------------------------------------
# 主入口
# ----------------------------------------------------------------------

def distribute(db: Session, tenant_id: int, *, actor: str, sections,
               document_id: Optional[int] = None, parsed: Optional[dict] = None,
               project_id: Optional[int] = None, tender_id: Optional[int] = None,
               score_card_name: str = "", allow_simulated: bool = False,
               replan_milestones: bool = False) -> dict:
    """把解析结果按勾选区段分发到 canonical 表单；返回各区段 created/skipped/ids 汇总。"""
    chosen = _coerce_sections(sections)

    if parsed is None:
        if document_id is None:
            raise DocAutofillError("document_id 与 parsed 至少提供其一")
        parsed = load_parsed_document(db, tenant_id, document_id)

    engine = str(parsed.get("engine") or "simulated").strip().lower()
    if engine == "simulated" and not allow_simulated:
        raise SimulatedParseError(
            "当前为规则化模拟解析（示例样例，并非来自本招标文件），已默认阻止落库；"
            "如确认仅作演示，请显式勾选允许后重试。")

    info = _info(parsed)
    result = {
        "tenant_id": tenant_id,
        "engine": engine,
        "sections": {s: {"status": "skipped", "created": 0, "skipped": 0,
                         "ids": [], "note": "未勾选"} for s in ALL_SECTIONS},
        "project_id": project_id,
        "tender_id": tender_id,
        "errors": [],
    }

    # basic 必须先跑（其余区段依赖解析出的 project/tender 锚点）
    ordered = [s for s in ALL_SECTIONS if s in chosen]
    for section in ordered:
        try:
            if section == "basic":
                _run_basic(db, tenant_id, info, result,
                           project_id=project_id, tender_id=tender_id)
            elif section == "score":
                _run_score(db, tenant_id, parsed, result,
                           card_name=score_card_name)
            elif section == "abolishments":
                _run_abolishments(db, tenant_id, parsed, result)
            elif section == "tasks":
                _run_tasks(db, tenant_id, parsed, result, actor=actor)
            elif section == "inquiries":
                _run_inquiries(db, tenant_id, parsed, result, actor=actor)
            elif section == "letters":
                _run_letters(db, tenant_id, parsed, result, actor=actor)
            elif section == "milestones":
                _run_milestones(db, tenant_id, result,
                                replan=replan_milestones, actor=actor)
        except (CrossTenantError, inquiry_service.InquiryTenancyError) as exc:
            # 跨租户属安全事件：立即中止（不应发生，路由已按成员域解析）
            raise DocAutofillError(str(exc)) from exc
        except (DocAutofillError, MilestoneValidationError, BizProjectNotFoundError,
                inquiry_service.InquiryError) as exc:
            result["sections"][section] = {
                "status": "error", "created": 0, "skipped": 0, "ids": [],
                "note": str(exc)}
            result["errors"].append({"section": section, "message": str(exc)})
    return result


# ----------------------------------------------------------------------
# 区段：basic（项目 + 招标）
# ----------------------------------------------------------------------

def _resolve_project(db: Session, tenant_id: int, info: dict,
                     project_id: Optional[int]):
    if project_id is not None:
        p = get_biz_project(db, int(project_id))
        if p.tenant_id != tenant_id:
            raise CrossTenantError("项目不属于指定租户，拒绝跨租户绑定")
        return p, False
    name = (info.get("project_name") or "").strip()
    if not name:
        raise DocAutofillError("缺少项目名称，无法创建项目（请勾选既有项目或补全解析）")
    code = (info.get("project_code") or "").strip()
    q = db.query(BizProject).filter(BizProject.tenant_id == tenant_id,
                                   BizProject.name == name)
    existing = q.first()
    if existing is not None:
        return existing, False
    return create_biz_project(db, tenant_id, name, code=code), True


def _resolve_tender(db: Session, tenant_id: int, info: dict, project,
                    tender_id: Optional[int]):
    if tender_id is not None:
        t = tender_service.get_tender(db, int(tender_id))
        if t.tenant_id != tenant_id:
            raise CrossTenantError("招标不属于指定租户，拒绝跨租户访问")
        return t, False
    title = (info.get("project_name") or project.name or "").strip()
    if not title:
        raise DocAutofillError("缺少招标名称，无法创建招标")
    code = (info.get("project_code") or "").strip()
    q = db.query(Tender).filter(Tender.tenant_id == tenant_id,
                                Tender.biz_project_id == project.id)
    if code:
        existing = q.filter(Tender.code == code).first()
        if existing is not None:
            return existing, False
    existing = q.filter(Tender.title == title).first()
    if existing is not None:
        return existing, False
    t = tender_service.create_tender(
        db, tenant_id, title, biz_project_id=project.id, code=code,
        tenderer=(info.get("tenderer") or "").strip(),
        agency=(info.get("agency") or "").strip(),
        budget=_budget_to_wanyuan(info.get("budget")),
        bid_deadline=(info.get("deadline") or "").strip(),
        open_time=(info.get("open_time") or "").strip())
    return t, True


def _run_basic(db: Session, tenant_id: int, info: dict, result: dict, *,
               project_id, tender_id):
    project, project_created = _resolve_project(db, tenant_id, info, project_id)
    tender, tender_created = _resolve_tender(db, tenant_id, info, project, tender_id)
    result["project_id"] = project.id
    result["tender_id"] = tender.id
    created = int(project_created) + int(tender_created)
    result["sections"]["basic"] = {
        "status": "ok",
        "created": created,
        "skipped": 2 - created,
        "ids": {"project_id": project.id, "tender_id": tender.id},
        "note": f"项目={'新建' if project_created else '复用'}，招标={'新建' if tender_created else '复用'}",
    }


# ----------------------------------------------------------------------
# 区段：score（评分卡 + 评分项）
# ----------------------------------------------------------------------

def _run_score(db: Session, tenant_id: int, parsed: dict, result: dict, *,
               card_name: str):
    tender_id = result.get("tender_id")
    if not tender_id:
        raise DocAutofillError("评分卡需要先确定目标招标（请同时勾选/提供 basic 或招标）")
    items = [it for it in (parsed.get("score_items") or []) if isinstance(it, dict)]
    if not items:
        raise DocAutofillError("解析结果中没有评分项，无法生成评分卡")

    name = (card_name or "").strip() or "招标文件评分卡（解析自动填充）"
    card = (db.query(ScoreCard)
            .filter(ScoreCard.tenant_id == tenant_id,
                    ScoreCard.tender_id == tender_id,
                    ScoreCard.name == name).first())
    card_created = False
    if card is None:
        total = sum(float(it.get("max") or 0.0) for it in items) or 100.0
        card = scoring_service.create_score_card(
            db, tenant_id, tender_id, name,
            description="由招标文件解析一键分发生成（草稿，待人工核对）",
            total_score=total)
        card_created = True

    existing_names = {
        (i.name, i.category) for i in
        scoring_service.list_score_items(db, tenant_id, card.id)}
    total_max = sum(float(it.get("max") or 0.0) for it in items) or 1.0
    added = 0
    skipped = 0
    ids = []
    for it in items:
        cat = _normalize_score_category(it.get("category"))
        item_name = (str(it.get("name") or "").strip() or "未命名评分项")
        if (item_name, cat) in existing_names:
            skipped += 1
            continue
        max_score = float(it.get("max") or 0.0)
        weight = round(max_score / total_max, 6) if total_max > 0 else 0.0
        if weight > 1.0:
            weight = 0.0
        row = scoring_service.add_score_item(
            db, tenant_id, card.id, item_name, category=cat,
            weight=weight, max_score=max_score)
        existing_names.add((item_name, cat))
        ids.append(row.id)
        added += 1
    result["sections"]["score"] = {
        "status": "ok",
        "created": int(card_created) + added,
        "skipped": skipped,
        "ids": {"score_card_id": card.id, "item_ids": ids,
                "card_created": card_created},
        "note": f"评分卡={'新建' if card_created else '复用'}，新增评分项 {added} 个，去重 {skipped} 个",
    }


# ----------------------------------------------------------------------
# 区段：abolishments（废标/否决条款 → 投标自查清单）
# ----------------------------------------------------------------------

# 废标/否决条款在 requirements 表中的语义类别（区别于准入性 qualification）
_ABOLISH_CATEGORY = "disqualification"


def _run_abolishments(db: Session, tenant_id: int, parsed: dict, result: dict):
    tender_id = result.get("tender_id")
    if not tender_id:
        raise DocAutofillError("废标条款需要先确定目标招标（请同时勾选/提供 basic 或招标）")
    clauses = [str(c).strip()
               for c in (parsed.get("abolishments") or [])
               if isinstance(c, str)]
    clauses = [c for c in clauses if c]
    if not clauses:
        raise DocAutofillError("解析结果中没有废标/否决条款，无法生成自查清单")

    # 仅与同一招标下既有 disqualification 自查项按 (category,name) 幂等；
    # 不触碰 qualification/technical/business 等人工或其他来源的要求。
    existing = {
        name for (name,) in db.query(Requirement.name)
        .filter(Requirement.tenant_id == tenant_id,
                Requirement.tender_id == tender_id,
                Requirement.category == _ABOLISH_CATEGORY).all()}
    created, skipped, ids = 0, 0, []
    for text in clauses:
        if text in existing:
            skipped += 1
            continue
        row = Requirement(
            tenant_id=tenant_id, tender_id=tender_id, section_id=None,
            category=_ABOLISH_CATEGORY, name=text, content="",
            requirement_type="must",
            source_ref="招标文件解析自动填充（废标/否决条款自查）")
        db.add(row)
        db.flush()
        existing.add(text)
        ids.append(row.id)
        created += 1
    db.commit()
    result["sections"]["abolishments"] = {
        "status": "ok", "created": created, "skipped": skipped, "ids": ids,
        "note": (f"新增废标/否决自查项 {created} 条，去重 {skipped} 条"
                 "（仅投标前自查清单，不自动判定废标）"),
    }


# ----------------------------------------------------------------------
# 区段：tasks（canonical 投标任务）
# ----------------------------------------------------------------------

def _run_tasks(db: Session, tenant_id: int, parsed: dict, result: dict, *, actor: str):
    tender_id = result.get("tender_id")
    project_id = result.get("project_id")
    tasks = [t for t in (parsed.get("tasks") or []) if isinstance(t, dict)]
    if not tasks:
        raise DocAutofillError("解析结果中没有任务清单")
    existing = {
        n for (n,) in db.query(CanonicalBidTask.name)
        .filter(CanonicalBidTask.tenant_id == tenant_id,
                CanonicalBidTask.tender_id == tender_id).all()}
    created, skipped, ids = 0, 0, []
    for t in tasks:
        name = (str(t.get("name") or "").strip() or "未命名任务")
        if name in existing:
            skipped += 1
            continue
        status = str(t.get("status") or "未开始").strip()
        if status not in ("已完成", "进行中", "未开始"):
            status = "未开始"
        row = CanonicalBidTask(
            tenant_id=tenant_id, biz_project_id=project_id, tender_id=tender_id,
            name=name, assignee=(str(t.get("assignee") or "").strip() or None),
            deadline=(str(t.get("deadline") or "").strip() or None),
            status=status, created_by=actor, created_at=_now())
        db.add(row)
        db.flush()
        existing.add(name)
        ids.append(row.id)
        created += 1
    db.commit()
    result["sections"]["tasks"] = {
        "status": "ok", "created": created, "skipped": skipped, "ids": ids,
        "note": f"新增投标任务 {created} 个，按名称去重 {skipped} 个（默认未开始，待人工分派）",
    }


# ----------------------------------------------------------------------
# 区段：inquiries（疑问点 → 待发函问询草稿）
# ----------------------------------------------------------------------

def _run_inquiries(db: Session, tenant_id: int, parsed: dict, result: dict, *, actor: str):
    tender_id = result.get("tender_id")
    risks = [r for r in (parsed.get("risks") or []) if isinstance(r, dict)]
    risks = [r for r in risks if (str(r.get("desc") or "").strip())]
    if not risks:
        raise DocAutofillError("解析结果中没有疑问点（risks），无法生成问询草稿")
    existing = {
        q for (q,) in db.query(CanonicalInquiry.question)
        .filter(CanonicalInquiry.tenant_id == tenant_id,
                CanonicalInquiry.tender_id == tender_id).all()}
    created, skipped, ids = 0, 0, []
    for r in risks:
        desc = str(r.get("desc") or "").strip()
        rtype = (str(r.get("type") or "疑问").strip() or "疑问")
        question = f"[{rtype}] {desc}"
        if question in existing or desc in existing:
            skipped += 1
            continue
        row = CanonicalInquiry(
            tenant_id=tenant_id, tender_id=tender_id,
            source="招标文件解析自动填充", question=question,
            understanding=desc, suggested=None,
            status="待发函", created_by=actor, created_at=_now())
        db.add(row)
        db.flush()
        existing.add(question)
        ids.append(row.id)
        created += 1
    db.commit()
    result["sections"]["inquiries"] = {
        "status": "ok", "created": created, "skipped": skipped, "ids": ids,
        "note": f"生成待发函问询 {created} 条，去重 {skipped} 条（仅草稿，不自动发函）",
    }


# ----------------------------------------------------------------------
# 区段：letters（疑问点 → 正式澄清函空正文 DRAFT）
# ----------------------------------------------------------------------

# 澄清函主题最大长度（一句话）；超出截断，避免把整段疑问塞进主题
_LETTER_TOPIC_MAX = 60


def _letter_topic(rtype: str, desc: str) -> str:
    topic = f"[{rtype}] {desc}"
    if len(topic) > _LETTER_TOPIC_MAX:
        topic = topic[: _LETTER_TOPIC_MAX - 1].rstrip() + "…"
    return topic


def _run_letters(db: Session, tenant_id: int, parsed: dict, result: dict, *,
                 actor: str):
    tender_id = result.get("tender_id")
    if not tender_id:
        raise DocAutofillError("澄清函需要先确定目标招标（请同时勾选/提供 basic 或招标）")
    risks = [r for r in (parsed.get("risks") or []) if isinstance(r, dict)]
    risks = [r for r in risks if (str(r.get("desc") or "").strip())]
    if not risks:
        raise DocAutofillError("解析结果中没有疑问点（risks），无法生成澄清函草稿")

    # 幂等：仅与同一招标下既有 DRAFT 函按 question 去重；SENT/REPLIED/CLOSED/CANCELLED
    # 是已进入正式流程的历史事实，不视为重复（允许就同一疑问重新拟一版草稿）。
    existing = {
        q for (q,) in db.query(InquiryLetter.question)
        .filter(InquiryLetter.tenant_id == tenant_id,
                InquiryLetter.tender_id == tender_id,
                InquiryLetter.status == "DRAFT").all()}
    created, skipped, ids = 0, 0, []
    for r in risks:
        desc = str(r.get("desc") or "").strip()
        rtype = (str(r.get("type") or "疑问").strip() or "疑问")
        question = f"[{rtype}] {desc}"
        if question in existing:
            skipped += 1
            continue
        # 复用 Phase 39.2 服务：建空正文 DRAFT；tender_id 走服务层租户守卫。
        # source_ref=None（解析无结构化页码，不臆造），project_id 留空。
        letter = inquiry_service.create_letter(
            db, tenant_id, actor=actor,
            topic=_letter_topic(rtype, desc), question=question,
            tender_id=tender_id, project_id=None, source_ref=None)
        existing.add(question)
        ids.append(letter.id)
        created += 1
    db.commit()
    result["sections"]["letters"] = {
        "status": "ok", "created": created, "skipped": skipped, "ids": ids,
        "note": (f"生成正式澄清函草稿 {created} 封，去重 {skipped} 封"
                 "（仅空正文 DRAFT，不自动起草、不自动发函）"),
    }


# ----------------------------------------------------------------------
# 区段：milestones（按投标截止时间倒排）
# ----------------------------------------------------------------------

def _run_milestones(db: Session, tenant_id: int, result: dict, *, actor: str,
                    replan: bool):
    tender_id = result.get("tender_id")
    if not tender_id:
        raise DocAutofillError("倒排里程碑需要先确定目标招标")
    out = backplan(db, tenant_id, tender_id, actor=actor, replan=replan)
    db.commit()
    created = int(out.get("created", 0))
    updated = int(out.get("updated", 0))
    skipped = int(out.get("skipped", 0))
    status = "ok"
    note = (f"倒排里程碑：新建 {created}、更新 {updated}、保留 {skipped}"
            + ("（已重排）" if out.get("replanned") else "（已有计划未覆盖）"))
    result["sections"]["milestones"] = {
        "status": status, "created": created, "skipped": skipped,
        "updated": updated,
        "ids": {"tender_id": tender_id, "anchor": out.get("anchor")},
        "note": note,
    }


def _now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
