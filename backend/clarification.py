"""澄清问题识别（规则检测，不猜测、不编造条款）。

每条结果带原文片段与行号定位；区分 level：rule（规则命中）与 ai（模型建议）。
"""
from __future__ import annotations

from typing import Dict, List

PATTERNS = [
    ("ambiguity", ("未明确", "不明确", "待定", "暂定", "另行确定", "另行约定"),
     "条款表述不明确"),
    ("conflict", ("不一致", "矛盾", "冲突", "与前述", "与上文"),
     "章节间要求可能矛盾"),
    ("missing_condition", ("详见合同", "按合同约定", "由双方协商", "另行提供"),
     "实施条件或边界未写清"),
    ("acceptance", ("验收标准", "验收方式", "验收合格"),
     "验收标准需明确"),
    ("commercial", ("付款", "质保", "违约金", "保证金"),
     "商务条款需确认"),
]
TYPE_LABEL = {
    "ambiguity": "表述不明确", "conflict": "要求矛盾", "missing_condition": "条件缺失",
    "acceptance": "验收不明", "commercial": "商务歧义",
}


def detect(text: str) -> List[Dict[str, object]]:
    """从招标文件正文识别待澄清候选；无文本返回空列表（不假装识别）。"""
    if not text or not text.strip():
        return []
    items: List[Dict[str, object]] = []
    for idx, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if len(line) < 8:
            continue
        for qtype, kws, _label in PATTERNS:
            hit = next((k for k in kws if k in line), None)
            if hit is None:
                continue
            items.append({
                "title": f"{TYPE_LABEL[qtype]}：{line[:24]}",
                "question_type": qtype,
                "source_quote": line[:400],
                "source_locator": f"line:{idx}",
                "question": f"原文出现「{hit}」，请明确该项的具体要求与判定口径。",
                "suggestion": "建议在答疑截止前以书面形式向招标人确认，并保留回复作为响应依据。",
                "severity": "high" if qtype in ("conflict", "acceptance") else "medium",
                "level": "rule",
            })
            break
    return items
