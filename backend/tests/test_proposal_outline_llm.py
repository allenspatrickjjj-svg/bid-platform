"""大模型起草大纲：采纳与回退行为测试。

红线：
- LLM 可用时采纳其输出，来源标记为 llm；
- LLM 抛错 / 返回空 / 返回非 JSON → 如实回退规则生成，**不臆造**、不中断；
- 无论哪种来源，生成后一律 DRAFT，须人工确认。
"""
from __future__ import annotations

from proposal_outline_builder import build_section_outline_llm


class _Item:
    def __init__(self, item_id, name, category, max_score=10.0, weight=0.1):
        self.id = item_id
        self.name = name
        self.category = category
        self.max_score = max_score
        self.weight = weight
        self.requirement_id = None
        self.evidence_note = None


class _DB:
    def query(self, _m):
        class _Q:
            def filter(self, *a, **k):
                return self

            def first(self):
                return None
        return _Q()


def test_llm_output_adopted_and_tagged():
    def caller(_sys, _user):
        return {"thinking": "AI 起草的编写思路", "outline": "一、总体架构"}

    r = build_section_outline_llm(_DB(), 1, "TECHNICAL_SOLUTION",
                                  [_Item(1, "技术方案", "technical")],
                                  section_title="技术方案",
                                  context="某项目概况", llm_caller=caller)
    assert r is not None and r["source"] == "llm"
    assert r["thinking"] == "AI 起草的编写思路"
    assert r["outline"] == "一、总体架构"


def test_llm_failure_falls_back_to_none():
    """调用失败 → 返回 None（由调用方回退规则生成），绝不伪造内容。"""
    def caller(_sys, _user):
        raise RuntimeError("服务不可用")

    assert build_section_outline_llm(_DB(), 1, "TECHNICAL_SOLUTION",
                                     [_Item(1, "技术方案", "technical")],
                                     llm_caller=caller) is None


def test_invalid_payload_falls_back():
    """空内容 / 非 JSON / 非 dict → 一律回退，不把脏数据当成果。"""
    def empty(_sys, _user):
        return {"thinking": "", "outline": ""}

    def bad_json(_sys, _user):
        return "这不是 JSON"

    def wrong_type(_sys, _user):
        return ["not", "a", "dict"]

    for c in (empty, bad_json, wrong_type):
        assert build_section_outline_llm(_DB(), 1, "TECHNICAL_SOLUTION",
                                         [_Item(1, "技术方案", "technical")],
                                         llm_caller=c) is None


def test_prompt_carries_real_score_points_only():
    """提示词必须携带真实评分点，且缺失得分条件如实写明勿虚构。"""
    captured = {}

    def caller(sysp, userp):
        captured["user"] = userp
        return {"thinking": "x", "outline": "y"}

    build_section_outline_llm(_DB(), 1, "TECHNICAL_SOLUTION",
                              [_Item(1, "技术方案", "technical", 15, 0.15)],
                              section_title="技术方案", context="概况A",
                              llm_caller=caller)
    assert "技术方案" in captured["user"]
    assert "满分 15" in captured["user"]
    assert "得分条件：输入中未提供，请勿虚构" in captured["user"]
    assert "概况A" in captured["user"]
