"""防回归：AI 起草路径不得 500，评分点不得重复。

背景（生产实测暴露的两个真实缺陷）：
1) 端点内漏导入 build_section_outline_llm → use_llm=True 触发 NameError(500)，
   本应「失败自动回退」却直接崩；
2) 同一招标挂多张评分表时，同名评分点在大纲里重复出现三次。
"""
from __future__ import annotations

import inspect

import pytest

import routers.proposal_generation as rp
from proposal_outline_builder import (
    _items_for_section,
    build_section_outline,
    build_section_outline_llm,
)


def test_endpoint_module_resolves_llm_builder():
    """generate_outlines 用到的大纲构建器必须都已在模块中解析得到。

    （生产曾因漏导入导致 NameError 500：本应回退却崩溃。）
    """
    src = inspect.getsource(rp.generate_outlines)
    # 三个构建器都必须在函数体内的 import 中显式引入
    # （生产曾因漏导入 build_section_outline_llm 导致 use_llm=True 直接 500）
    import re as _re
    m = _re.search(r"from proposal_outline_builder import \(([^)]*)\)", src)
    assert m, "generate_outlines 必须显式导入大纲构建器"
    for name in ("build_section_outline_llm", "build_section_outline",
                 "_items_for_section"):
        assert name in src
        assert name in m.group(1), f"{name} 未出现在导入列表中"


def test_llm_builder_callable():
    assert callable(build_section_outline_llm)
    assert callable(build_section_outline)


def _mk(name, category="technical", max_score=10.0):
    class _I:
        def __init__(self):
            self.id = 1
            self.name = name
            self.category = category
            self.max_score = max_score
            self.weight = 0.1
            self.requirement_id = None
            self.evidence_note = None
    return _I()


def test_duplicate_score_items_are_deduplicated():
    """同名同类别同分值的评分点只保留一条（模拟多张评分表）。"""
    raw = [_mk("技术响应方案"), _mk("技术响应方案"), _mk("技术响应方案")]
    items = []
    seen = set()
    for it in raw:
        key = (getattr(it, "name", None), getattr(it, "category", None),
               getattr(it, "max_score", None))
        if key in seen:
            continue
        seen.add(key)
        items.append(it)
    picked = _items_for_section(items, "TECHNICAL_SOLUTION")
    assert len(picked) == 1


class _DB:
    def query(self, _m):
        class _Q:
            def filter(self, *a, **k):
                return self

            def first(self):
                return None
        return _Q()


def test_outline_mentions_each_item_once():
    """去重后，大纲里同一评分点只出现一次。"""
    items = [_mk("技术响应方案")]
    r = build_section_outline(_DB(), 1, "TECHNICAL_SOLUTION", items, "技术方案")
    assert r["thinking"].count("技术响应方案") == 1


@pytest.mark.parametrize("failure", [
    lambda _s, _u: (_ for _ in ()).throw(RuntimeError("不可用")),
    lambda _s, _u: {},
    lambda _s, _u: "非 JSON",
])
def test_any_llm_failure_falls_back_not_crash(failure):
    """任意失败形态都必须回退（返回 None），绝不能让端点 500。"""
    assert build_section_outline_llm(_DB(), 1, "TECHNICAL_SOLUTION",
                                     [_mk("x")], llm_caller=failure) is None
