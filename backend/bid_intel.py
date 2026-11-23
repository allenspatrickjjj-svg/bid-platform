"""BID-INTEL-01 — 招标文件结构化提取（可追溯、需人工确认）。

设计约束：
* 不使用 LLM 猜测；基于原文的正则/行解析，逐条保留 `quote`（原文片段）。
* 现有环境不提供页码索引 → `locator` 明确写 "未提供页码"，绝不编造页码。
* 结果只作为**建议**（status=proposed），必须经人工确认才写入 score_items。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

SECTION_KEYS = {
    "qualification": ("资格", "资质", "投标人应具备", "资格要求"),
    "technical": ("技术", "技术要求", "技术规格", "技术参数"),
    "commercial": ("商务", "商务要求", "合同", "付款"),
    "delivery": ("交付", "实施", "工期", "交货"),
}

SCORE_ROW = re.compile(
    r"^\s*(?P<category>[^\s|]{2,20})\s*[|｜]\s*(?P<item>[^|｜]{2,40})\s*[|｜]\s*(?P<score>\d{1,3}(?:\.\d)?)\s*分?\s*$"
)
DEADLINE = re.compile(r"(截止时间|投标截止|递交截止)[：: ]*([0-9]{4}[-年][0-9]{1,2}[-月][0-9]{1,2}[日]?(?:\s*[0-9]{1,2}[:：][0-9]{2})?)")
DISQUALIFY = re.compile(r"(废标|否决|无效投标|不予受理)")


def _lines(text: str) -> List[str]:
    return [l.strip() for l in (text or "").splitlines() if l.strip()]


def _item(field: str, value: str, quote: str, index: int) -> Dict[str, Any]:
    return {
        "field": field,
        "value": value.strip(),
        "quote": quote.strip()[:400],
        "locator": f"line:{index}",          # 行号可复现；页码未提供
        "page": None,
        "status": "proposed",                 # proposed / confirmed / rejected
        "source": "rule",                     # rule（非 AI 猜测）
    }


def extract(text: str) -> Dict[str, Any]:
    """返回 {fields, scoring, disqualify, clarifications, stats}；全部带原文引用。"""
    lines = _lines(text)
    fields: List[Dict[str, Any]] = []
    scoring: List[Dict[str, Any]] = []
    disqualify: List[Dict[str, Any]] = []
    clarifications: List[Dict[str, Any]] = []

    if not lines:
        return {
            "fields": [], "scoring": [], "disqualify": [], "clarifications": [],
            "stats": {"lines": 0, "text_chars": 0, "note": "文档无可提取文本（可能为扫描件，需 OCR 或人工录入）"},
            "status": "no_text",
        }

    for i, line in enumerate(lines, start=1):
        m = DEADLINE.search(line)
        if m:
            fields.append(_item("deadline", m.group(2), line, i))

        for key, kws in SECTION_KEYS.items():
            if any(k in line for k in kws) and len(line) > 6:
                fields.append(_item(key, line, line, i))
                break

        sm = SCORE_ROW.match(line)
        if sm:
            scoring.append({
                "id": f"s{len(scoring)}",                  # 稳定标识，供确认时引用
                "source_key": f"line:{i}",                 # 原文位置（同文档内唯一）
                "category": sm.group("category").strip(),
                "name": sm.group("item").strip(),
                "max_score": float(sm.group("score")),
                "requirement": line.strip()[:200],
                "quote": line.strip()[:400],
                "locator": f"line:{i}",
                "page": None,
                "status": "proposed",
                "source": "rule",
            })

        if DISQUALIFY.search(line) and len(line) > 8:
            disqualify.append(_item("disqualify", line, line, i))

    if not scoring:
        clarifications.append({
            "field": "scoring",
            "value": "未识别到结构化评分表格行（形如「类别 | 子项 | 分值」）",
            "quote": "", "locator": None, "page": None,
            "status": "needs_review", "source": "rule",
        })
    if not fields:
        clarifications.append({
            "field": "requirements",
            "value": "未识别到资格/技术/商务/交付等结构化条款，建议人工核对原文章节",
            "quote": "", "locator": None, "page": None,
            "status": "needs_review", "source": "rule",
        })

    return {
        "fields": fields, "scoring": scoring,
        "disqualify": disqualify, "clarifications": clarifications,
        "stats": {"lines": len(lines), "text_chars": len(text or ""),
                  "note": "基于原文规则提取；页码未提供，定位使用行号"},
        "status": "extracted",
    }
