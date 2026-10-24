"""Phase 39.2 — 问询函（澄清函）服务层：AI 起草 + 落库 + 发函/回函跟踪。

支撑 spec：docs/phase-31-v1.2-product-gap-discovery.md §Phase 39
  "问询函 AI 起草+落库+发函/回函跟踪"；Acceptance："问询函落库可跟踪"。

红线：
- **AI 只起草，绝不自动发函**：``generate_draft`` 只写 ``draft_body``（advisory），
  发函必须由人工触发 ``send_letter``（服务端身份 + 审计）。
- **AI 归因诚实**：返回 ``ai_engine``（llm / simulated）与 ``ai_note``；降级时
  明确写"规则化草稿"，不把模板冒充模型输出。
- **tenant 守卫**：所有读写按 ``tenant_id`` 过滤，跨租户 → 404。
- **身份服务端派生**：``sent_by`` 来自路由层会话，绝不取请求体。
- 生命周期：DRAFT → SENT → REPLIED → CLOSED；DRAFT → CANCELLED；SENT → CLOSED。
"""
from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy.orm import Session

from models import INQUIRY_CHANNELS, InquiryLetter, Tender

SYSTEM_PROMPT = (
    "你是投标项目经理的澄清函撰写助手。基于招标文件原文依据与疑问，起草一封"
    "正式、克制、可执行的中文澄清函（问询函）。要求：\n"
    "1) 只询问必要事项，逐条编号，问题边界清晰，不做推测性指控；\n"
    "2) 明确引用原文位置（章节/页码），说明歧义点与影响；\n"
    "3) 请求招标方以书面澄清/补遗答复，并注明答复将作为投标依据；\n"
    "4) 不承诺任何报价、工期或技术方案细节。\n"
    "仅返回 JSON：{\"draft\": \"完整函件正文（含称呼、正文、落款占位）\"}"
)

_ENGINE_LLM = "llm"
_ENGINE_SIMULATED = "simulated"


class InquiryError(Exception):
    """问询函域基础错误。"""


class InquiryValidationError(InquiryError):
    """输入校验失败（→ 400）。"""


class InquiryNotFoundError(InquiryError):
    """资源不存在（→ 404）。"""


class InquiryTenancyError(InquiryError):
    """跨租户访问（→ 404，不泄露存在性）。"""


class InquiryLifecycleError(InquiryError):
    """生命周期冲突（→ 409）。"""


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ----------------------------------------------------------------------
# 守卫
# ----------------------------------------------------------------------

def get_tender(db: Session, tenant_id: int, tender_id: int) -> Tender:
    t = (db.query(Tender)
         .filter(Tender.id == tender_id, Tender.tenant_id == tenant_id)
         .first())
    if t is None:
        raise InquiryTenancyError("招标不存在或不属于当前租户")
    return t


def get_letter(db: Session, tenant_id: int, letter_id: int) -> InquiryLetter:
    row = (db.query(InquiryLetter)
           .filter(InquiryLetter.id == letter_id,
                   InquiryLetter.tenant_id == tenant_id)
           .first())
    if row is None:
        raise InquiryTenancyError("问询函不存在或不属于当前租户")
    return row


def list_letters(db: Session, tenant_id: int, *,
                 tender_id: Optional[int] = None,
                 status: Optional[str] = None) -> list[InquiryLetter]:
    q = db.query(InquiryLetter).filter(InquiryLetter.tenant_id == tenant_id)
    if tender_id is not None:
        q = q.filter(InquiryLetter.tender_id == tender_id)
    if status is not None:
        q = q.filter(InquiryLetter.status == status)
    return sorted(q.all(), key=lambda r: (r.created_at or "", r.id))


def letter_dict(row: InquiryLetter) -> dict:
    return {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "tender_id": row.tender_id,
        "project_id": row.project_id,
        "reference_no": row.reference_no,
        "topic": row.topic,
        "source_ref": row.source_ref,
        "question": row.question,
        "draft_body": row.draft_body,
        "ai_engine": row.ai_engine,
        "ai_note": row.ai_note,
        "status": row.status,
        "sent_at": row.sent_at,
        "sent_by": row.sent_by,
        "sent_channel": row.sent_channel,
        "reply_body": row.reply_body,
        "replied_at": row.replied_at,
        "reply_ref": row.reply_ref,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


# ----------------------------------------------------------------------
# 写：起草 / 编辑
# ----------------------------------------------------------------------

def _require_text(value: Optional[str], field: str) -> str:
    text = (value or "").strip()
    if not text:
        raise InquiryValidationError(f"{field}不能为空")
    return text


def create_letter(db: Session, tenant_id: int, *, actor: str,
                  topic: str, question: str,
                  tender_id: Optional[int] = None,
                  project_id: Optional[int] = None,
                  source_ref: Optional[str] = None,
                  reference_no: Optional[str] = None,
                  draft_body: Optional[str] = None) -> InquiryLetter:
    """新建问询函（DRAFT）；``tender_id`` 走 tenant 守卫。"""
    topic_text = _require_text(topic, "主题")
    question_text = _require_text(question, "待澄清问题")
    if tender_id is not None:
        get_tender(db, tenant_id, tender_id)

    row = InquiryLetter(
        tenant_id=tenant_id,
        tender_id=tender_id,
        project_id=project_id,
        reference_no=(reference_no or "").strip() or None,
        topic=topic_text,
        source_ref=(source_ref or "").strip() or None,
        question=question_text,
        draft_body=(draft_body or "").strip() or None,
        ai_engine=None,
        ai_note=None,
        status="DRAFT",
        created_by=actor,
        created_at=_now(),
        updated_at=None,
    )
    db.add(row)
    db.flush()
    return row


def update_letter(db: Session, tenant_id: int, letter_id: int, *, actor: str,
                  topic: Optional[str] = None,
                  question: Optional[str] = None,
                  source_ref: Optional[str] = None,
                  reference_no: Optional[str] = None,
                  draft_body: Optional[str] = None) -> InquiryLetter:
    """编辑草稿内容（仅 DRAFT；发出后内容冻结为历史证据）。"""
    row = get_letter(db, tenant_id, letter_id)
    if row.status != "DRAFT":
        raise InquiryLifecycleError(
            f"问询函当前状态 {row.status} 不可编辑（仅 DRAFT 可改）")
    if topic is not None:
        row.topic = _require_text(topic, "主题")
    if question is not None:
        row.question = _require_text(question, "待澄清问题")
    if source_ref is not None:
        row.source_ref = source_ref.strip() or None
    if reference_no is not None:
        row.reference_no = reference_no.strip() or None
    if draft_body is not None:
        row.draft_body = draft_body.strip() or None
        # 人工改写后：AI 归因不再适用（诚实标注）
        row.ai_engine = None
        row.ai_note = "人工编辑"
    row.updated_at = _now()
    db.flush()
    return row


def _fallback_draft(row: InquiryLetter, tender: Optional[Tender]) -> str:
    tender_line = (f"项目名称：{tender.title}" if tender else "项目名称：（未关联招标）")
    ref = f"（原文依据：{row.source_ref}）" if row.source_ref else ""
    return (
        f"致：{tender.tenderer if tender and tender.tenderer else '招标人/招标代理机构'}\n\n"
        f"主题：关于{tender_line}的澄清事项\n\n"
        f"我方在研读招标文件过程中，对以下事项存在理解歧义，特此函请澄清：\n\n"
        f"一、{row.question}\n{ref}\n\n"
        f"二、请贵方以书面澄清或补遗形式予以明确；该澄清将作为我方编制投标文件"
        f"与报价的共同依据。\n\n"
        f"三、若需我方补充说明，请与我方投标联系人联系。\n\n"
        f"特此函告。\n\n"
        f"（落款：投标单位名称 / 日期待填）"
    )


def _extract_draft(raw) -> Optional[str]:
    """从 AI 响应中提取正文；结构不符一律视为失败（不猜）。"""
    if not isinstance(raw, dict):
        return None
    for key in ("draft", "draft_body", "body", "content", "letter"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def generate_draft(db: Session, tenant_id: int, letter_id: int, *,
                   actor: str) -> dict:
    """AI 起草问询函正文（advisory）。返回 {letter, engine, note}。

    - 平台 AI 优先 → legacy LLM → 均不可用则规则化草稿（明确标注 simulated）；
    - 只写 ``draft_body``，**不发函**；
    - 非 DRAFT 状态拒绝（避免覆盖已发出内容）。
    """
    row = get_letter(db, tenant_id, letter_id)
    if row.status != "DRAFT":
        raise InquiryLifecycleError(
            f"问询函当前状态 {row.status} 不可重新起草（仅 DRAFT 可起草）")

    tender = None
    if row.tender_id is not None:
        tender = get_tender(db, tenant_id, row.tender_id)

    user_prompt = (
        f"招标项目：{tender.title if tender else '（未关联）'}\n"
        f"招标单位：{(tender.tenderer if tender and tender.tenderer else '未知')}\n"
        f"招标编号：{(tender.code if tender and tender.code else '未知')}\n"
        f"原文依据：{row.source_ref or '（未填写）'}\n"
        f"待澄清问题：{row.question}\n"
        f"我方编号：{row.reference_no or '（未填写）'}\n"
        "请按系统要求输出 JSON。"
    )

    engine = _ENGINE_SIMULATED
    note = "未配置可用大模型，返回规则化草稿（需人工改写后发函）。"
    draft = None

    try:
        from ai.service import get_service
        from llm import chat_json

        raw = get_service().generate_with_fallback(
            "inquiry_draft",
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=1600,
            legacy_chat_json=chat_json,
        )
        draft = _extract_draft(raw)
        if draft:
            engine = _ENGINE_LLM
            note = "由真实大模型起草（advisory，须人工审阅后发函）。"
        else:
            note = "大模型返回结构不符，已回退规则化草稿。"
    except Exception as exc:  # noqa: BLE001
        note = f"大模型调用失败，已回退规则化草稿：{type(exc).__name__}"

    if not draft:
        draft = _fallback_draft(row, tender)

    row.draft_body = draft
    row.ai_engine = engine
    row.ai_note = note
    row.updated_at = _now()
    db.flush()
    return {"letter": row, "engine": engine, "note": note}


# ----------------------------------------------------------------------
# 写：生命周期（发函 / 回函 / 关闭 / 取消）
# ----------------------------------------------------------------------

def send_letter(db: Session, tenant_id: int, letter_id: int, *,
                sent_by: str,
                sent_channel: Optional[str] = "email") -> InquiryLetter:
    """发函（DRAFT → SENT）：需有正文，身份由服务端写入。"""
    row = get_letter(db, tenant_id, letter_id)
    if row.status != "DRAFT":
        raise InquiryLifecycleError(
            f"问询函当前状态 {row.status} 不可发函（仅 DRAFT 可发）")
    if not (row.draft_body or "").strip():
        raise InquiryValidationError("发函前必须先起草或填写函件正文")
    channel = (sent_channel or "email").strip()
    if channel not in INQUIRY_CHANNELS:
        raise InquiryValidationError(
            f"发函渠道非法：{sent_channel!r}（允许 {list(INQUIRY_CHANNELS)}）")
    row.status = "SENT"
    row.sent_by = sent_by
    row.sent_at = _now()
    row.sent_channel = channel
    row.updated_at = _now()
    db.flush()
    return row


def record_reply(db: Session, tenant_id: int, letter_id: int, *,
                 actor: str, reply_body: str,
                 reply_ref: Optional[str] = None) -> InquiryLetter:
    """登记回函（SENT → REPLIED）。"""
    row = get_letter(db, tenant_id, letter_id)
    if row.status != "SENT":
        raise InquiryLifecycleError(
            f"问询函当前状态 {row.status} 不可登记回函（仅 SENT 可登记）")
    row.reply_body = _require_text(reply_body, "回函内容")
    row.reply_ref = (reply_ref or "").strip() or None
    row.replied_at = _now()
    row.status = "REPLIED"
    row.updated_at = _now()
    db.flush()
    return row


def close_letter(db: Session, tenant_id: int, letter_id: int, *,
                 actor: str) -> InquiryLetter:
    """关闭问询函（SENT / REPLIED → CLOSED）。"""
    row = get_letter(db, tenant_id, letter_id)
    if row.status not in ("SENT", "REPLIED"):
        raise InquiryLifecycleError(
            f"问询函当前状态 {row.status} 不可关闭（仅 SENT/REPLIED 可关闭）")
    row.status = "CLOSED"
    row.updated_at = _now()
    db.flush()
    return row


def cancel_letter(db: Session, tenant_id: int, letter_id: int, *,
                  actor: str) -> InquiryLetter:
    """取消问询函（仅 DRAFT）。"""
    row = get_letter(db, tenant_id, letter_id)
    if row.status != "DRAFT":
        raise InquiryLifecycleError(
            f"问询函当前状态 {row.status} 不可取消（仅 DRAFT 可取消）")
    row.status = "CANCELLED"
    row.updated_at = _now()
    db.flush()
    return row


def summary(db: Session, tenant_id: int, *, tender_id: Optional[int] = None) -> dict:
    """跟踪概览（前端计数条）：各状态数量 + 待办提示。"""
    rows = list_letters(db, tenant_id, tender_id=tender_id)
    counts = {s: 0 for s in ("DRAFT", "SENT", "REPLIED", "CLOSED", "CANCELLED")}
    for row in rows:
        counts[row.status] = counts.get(row.status, 0) + 1
    return {
        "tender_id": tender_id,
        "total": len(rows),
        "counts": counts,
        "awaiting_reply": counts["SENT"],
        "ready_to_close": counts["REPLIED"],
    }
