"""章节「评分点编写思路 + 框架大纲」生成器。

定位（用户流程）：
  项目基础信息/概况 → 生成各评分点编写思路与框架大纲 → 人工修改确认
  → 作为任务包的一部分交给任意执行端（平台 AI / MCP 豆包 / WorkBuddy / 灵犀）
  → 针对性编写方案内容。

红线（与平台既有红线一致）：
- **只基于真实评分项与其得分条件（Requirement）生成**，不臆造得分点；
- 得分条件缺失时如实标注「得分条件未录入，请补充」，绝不编造；
- 生成的 Markdown 结构化大纲供人工改写，AI 草稿 ≠ 最终稿；
- 全程只读业务数据，写操作只落在 proposal_outlines（草稿/确认态）。
"""
from __future__ import annotations

from typing import Any, Dict, List

# 章节 → 关注的评分类别（用于把评分点分配到章节）
SECTION_CATEGORY_HINTS: Dict[str, List[str]] = {
    "PROJECT_UNDERSTANDING": [],           # 项目理解：全局，引用全部得分点做"理解度"回应
    "TECHNICAL_SOLUTION": ["technical", "技术"],
    "IMPLEMENTATION_PLAN": ["technical", "技术"],
    "PERSONNEL_ORGANIZATION": ["technical", "商务", "commercial", "business"],
    "SERVICE_ASSURANCE": ["商务", "commercial", "business"],
    "RISK_CONTROL": ["technical", "技术"],
    "COMMERCIAL_RESPONSE": ["商务", "commercial", "business"],
    "SCORING_CRITERIA_RESPONSE": [],       # 评分项响应：逐条对应全部评分点
}

# 各类别评分点的写作要点提示（通用方法论，不含任何具体项目数据）
CATEGORY_WRITING_HINTS: Dict[str, List[str]] = {
    "technical": [
        "先给出总体技术架构与选型依据，再逐条对应技术评分点。",
        "对每条技术评分点给出「现状要求 → 我方方案 → 达成效果」三段式回应。",
        "关键参数用表格对照（招标要求值 / 我方值 / 是否优于），避免形容词堆砌。",
    ],
    "commercial": [
        "逐条对应商务评分点（资质、业绩、服务承诺、商务条款响应）。",
        "业绩与资质给出可核验的时间、金额、合同主体，不写无法核验的内容。",
        "服务承诺给出可量化的时限与响应机制（如 7×24、2 小时到场）。",
    ],
    "price": [
        "报价说明须与商务条款一致，避免前后口径冲突导致废标。",
        "如有拦标价，明确报价未超限并说明报价构成。",
    ],
}

# 章节大纲模板（分层结构；具体条目由真实评分点填充）
SECTION_OUTLINE_TEMPLATE: Dict[str, List[str]] = {
    "PROJECT_UNDERSTANDING": [
        "项目背景与建设目标", "需求理解与关键点识别", "我方对项目难点的认识与应对思路",
    ],
    "TECHNICAL_SOLUTION": [
        "总体技术架构", "分项技术方案", "关键技术指标对照", "安全与合规设计",
    ],
    "IMPLEMENTATION_PLAN": [
        "实施总体安排", "里程碑与进度计划", "资源配置与保障", "质量控制与验收",
    ],
    "PERSONNEL_ORGANIZATION": [
        "项目组织架构", "核心人员与职责", "人员投入计划",
    ],
    "SERVICE_ASSURANCE": [
        "服务体系与响应机制", "质保期与运维保障", "培训与知识转移",
    ],
    "RISK_CONTROL": [
        "风险识别与评估", "风险应对措施", "应急预案",
    ],
    "COMMERCIAL_RESPONSE": [
        "商务条款响应", "资质与业绩", "服务承诺",
    ],
    "SCORING_CRITERIA_RESPONSE": [
        "评分项逐条响应索引", "得分点对照说明",
    ],
}


def _cat_of(item: Any) -> str:
    raw = str(getattr(item, "category", "") or "")
    low = raw.lower()
    if low in ("technical", "技术"):
        return "technical"
    if low in ("price", "价格"):
        return "price"
    if low in ("commercial", "business", "商务"):
        return "commercial"
    return raw or "未分类"


def _items_for_section(items: List[Any], section_type: str) -> List[Any]:
    """按章节关注类别筛选评分项；无特定类别的章节取全部（逐条响应）。"""
    hints = SECTION_CATEGORY_HINTS.get(section_type)
    if not hints:
        return list(items)
    wanted = {h.lower() for h in hints}
    picked = [it for it in items if _cat_of(it).lower() in wanted]
    return picked


def _requirement_lines(db, tenant_id, item: Any) -> List[str]:
    """读取评分项关联的得分条件（Requirement）；缺失如实标注。"""
    rid = getattr(item, "requirement_id", None)
    if not rid:
        return []
    from models import Requirement

    req = db.query(Requirement).filter(
        Requirement.id == rid, Requirement.tenant_id == tenant_id).first()
    if not req:
        return []
    parts = []
    if getattr(req, "name", None):
        parts.append(f"得分条件：{req.name}")
    if getattr(req, "requirement_type", None):
        parts.append(f"类型：{req.requirement_type}")
    return parts


def build_section_outline(db, tenant_id: int, section_type: str,
                          score_items: List[Any],
                          section_title: str = "") -> Dict[str, Any]:
    """生成一个章节的编写思路（thinking）与框架大纲（outline）。

    返回 dict：{score_item_ids, thinking, outline, missing_conditions}
    纯确定性：只使用真实评分项与其关联得分条件，无数据则如实标注。
    """
    picked = _items_for_section(score_items, section_type)

    # ---- 编写思路 ----
    lines: List[str] = []
    lines.append(f"本章节（{section_title or section_type}）需回应以下评分点：")
    if not picked:
        lines.append("（平台未匹配到本章节对应的评分项；请确认招标评分表是否已录入。）")
    missing_conditions: List[str] = []
    for it in picked:
        name = getattr(it, "name", None) or "未命名评分点"
        max_score = getattr(it, "max_score", None)
        weight = getattr(it, "weight", None)
        head = f"- 【{name}】"
        meta = []
        if max_score is not None:
            meta.append(f"满分 {max_score}")
        if weight is not None:
            meta.append(f"权重 {weight}")
        if meta:
            head += "（" + "，".join(meta) + "）"
        lines.append(head)
        conds = _requirement_lines(db, tenant_id, it)
        if conds:
            for c in conds:
                lines.append(f"    {c}")
        else:
            lines.append("    得分条件：未录入（请在评分项中补充，勿凭空编写）")
            missing_conditions.append(name)
        note = getattr(it, "evidence_note", None)
        if note:
            lines.append(f"    得分依据：{note}")

    # 方法论提示（按本章节涉及的类别去重）
    cats = []
    for it in picked:
        c = _cat_of(it)
        if c not in cats:
            cats.append(c)
    if cats:
        lines.append("")
        lines.append("写作要点：")
        for c in cats:
            for hint in CATEGORY_WRITING_HINTS.get(c, []):
                lines.append(f"- {hint}")

    thinking = "\n".join(lines)

    # ---- 框架大纲 ----
    outline_lines: List[str] = [f"# {section_title or section_type}", ""]
    tmpl = SECTION_OUTLINE_TEMPLATE.get(section_type, [])
    for idx, part in enumerate(tmpl, start=1):
        outline_lines.append(f"{idx}. {part}")
    if picked:
        outline_lines.append("")
        outline_lines.append("## 评分点对应落位")
        for it in picked:
            name = getattr(it, "name", None) or "未命名评分点"
            outline_lines.append(f"- {name} → 在上述第几节回应（编写时标注）")
    outline = "\n".join(outline_lines)

    return {
        "score_item_ids": [getattr(it, "id", None) for it in picked
                           if getattr(it, "id", None) is not None],
        "thinking": thinking,
        "outline": outline,
        "missing_conditions": missing_conditions,
    }

# ---------------------------------------------------------------------------
# 大模型起草（可选）：生成更丰富的编写思路与大纲初稿
# ---------------------------------------------------------------------------

LLM_SYSTEM_PROMPT = """你是投标方案编写顾问。基于给定的真实评分点与项目信息，
起草该章节的「编写思路」与「框架大纲」。

严格约束：
1. 只能使用输入中提供的真实评分点、得分条件与项目信息；
2. 严禁虚构任何评分点、得分条件、业绩、资质、参数或时间；
3. 输入中缺失的信息，写「需在编制时补充」，不得自行补全；
4. 输出必须是 JSON 对象，含 thinking（编写思路）与 outline（框架大纲）两个字符串字段；
5. 大纲使用「一、（一）1.」分层结构，且每条大纲标注其回应的评分点。"""

LLM_USER_TEMPLATE = """章节：{title}

本项目真实的评分点如下（只可基于这些点编写）：
{score_points}

项目概况：
{context}

请输出 JSON：{{"thinking": "编写思路…", "outline": "框架大纲…"}}"""


def _score_points_text(db, tenant_id: int, items) -> str:
    """把真实评分点渲染成提示词片段（含得分条件；缺失如实标注）。"""
    lines = []
    for it in items:
        name = getattr(it, "name", None) or "未命名评分点"
        meta = []
        if getattr(it, "max_score", None) is not None:
            meta.append(f"满分 {it.max_score}")
        if getattr(it, "weight", None) is not None:
            meta.append(f"权重 {it.weight}")
        head = f"- {name}" + (f"（{'，'.join(meta)}）" if meta else "")
        lines.append(head)
        conds = _requirement_lines(db, tenant_id, it)
        if conds:
            for c in conds:
                lines.append(f"    {c}")
        else:
            lines.append("    得分条件：输入中未提供，请勿虚构")
        note = getattr(it, "evidence_note", None)
        if note:
            lines.append(f"    得分依据：{note}")
    return "\n".join(lines) if lines else "（本项目暂无评分点数据）"


def build_section_outline_llm(db, tenant_id: int, section_type: str,
                              score_items, section_title: str = "",
                              context: str = "",
                              llm_caller=None):
    """用大模型起草章节编写思路与大纲；失败返回 None（由调用方回退）。

    返回的 dict 与 build_section_outline 同构，并额外带 source="llm"。
    """
    picked = _items_for_section(score_items, section_type)
    prompt = LLM_USER_TEMPLATE.format(
        title=section_title or section_type,
        score_points=_score_points_text(db, tenant_id, picked),
        context=context or "（未提供项目概况）",
    )

    caller = llm_caller
    if caller is None:
        try:
            from ai.service import AIServiceError, get_service
            from llm import chat_json

            def _default(system_prompt: str, user_prompt: str) -> dict:
                return get_service().generate_with_fallback(
                    "proposal_outline_draft",
                    system_prompt=system_prompt, user_prompt=user_prompt,
                    legacy_chat_json=chat_json)
        except Exception:  # noqa: BLE001
            return None
        caller = _default

    try:
        raw = caller(LLM_SYSTEM_PROMPT, prompt)
    except Exception:  # noqa: BLE001  任何失败都如实回退，不中断流程
        return None

    # 兼容：服务返回的可能是 dict 或 JSON 字符串
    data = raw
    if isinstance(raw, str):
        import json as _json
        try:
            data = _json.loads(raw)
        except Exception:  # noqa: BLE001
            return None
    if not isinstance(data, dict):
        return None
    # 部分通道会把正文包在 content / text 字段中
    if "thinking" not in data:
        for key in ("content", "text", "result"):
            inner = data.get(key)
            if isinstance(inner, dict) and "thinking" in inner:
                data = inner
                break
            if isinstance(inner, str):
                import json as _json
                try:
                    parsed = _json.loads(inner)
                    if isinstance(parsed, dict) and "thinking" in parsed:
                        data = parsed
                        break
                except Exception:  # noqa: BLE001
                    continue

    thinking = str(data.get("thinking") or "").strip()
    outline = str(data.get("outline") or "").strip()
    if not thinking and not outline:
        return None

    return {
        "score_item_ids": [getattr(it, "id", None) for it in picked
                           if getattr(it, "id", None) is not None],
        "thinking": thinking,
        "outline": outline,
        "missing_conditions": [],
        "source": "llm",
    }
