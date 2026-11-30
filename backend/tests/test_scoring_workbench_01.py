"""SCORING_WORKBENCH_01 — 章节构造与文本工具（不依赖数据库）。"""
from __future__ import annotations

from types import SimpleNamespace

import scoring_workbench as wb


def _item(name="技术方案", score=12.0, rid=1):
    return SimpleNamespace(id=1, name=name, max_score=score, requirement_id=rid,
                           weight=0.12, category="technical")


def test_chapter_carries_objective_and_focus():
    req = SimpleNamespace(content="技术方案思路清晰，内容详实", name="技术方案")
    ch = wb._chapter_from_item(_item(), req, 1, "technical")
    assert ch["name"] == "技术方案"
    assert "12" in ch["objective"]
    assert "思路清晰" in ch["focus"]
    assert ch["category"] == "technical"


def test_chapter_without_requirement_marks_pending():
    ch = wb._chapter_from_item(_item(rid=None), None, 2, "technical")
    assert "待与招标原文核对" in ch["focus"]


def test_commercial_solution_words():
    assert any(w in "售后服务方案" for w in wb.COMMERCIAL_SOLUTION_WORDS)
    assert not any(w in "同类业绩" for w in wb.COMMERCIAL_SOLUTION_WORDS)


def test_money_and_short_helpers():
    assert wb._money(939860) == "939,860.00 元"
    assert wb._short("a\n\nb   c", 10) == "a b c"
    assert wb._qty_from("1 | LED显示屏 | 20 | 平方米") == "20 台/套"
    assert wb._qty_from("无数量") == ""


def test_allowed_status():
    assert wb.ALLOWED_STATUS == ("draft", "pending_review", "approved", "rejected")


def test_line_diff_counts_added_and_removed():
    old = "第一章 目标\n旧内容\n共同行"
    new = "第一章 目标\n新内容\n共同行\n新增段落"
    d = wb.line_diff(old, new)
    assert d["added"] == 2 and d["removed"] == 1
    assert d["changed"] is True
    kinds = [x["type"] for x in d["lines"]]
    assert "add" in kinds and "del" in kinds


def test_line_diff_identical_has_no_change():
    d = wb.line_diff("同一段", "同一段")
    assert d["changed"] is False and d["added"] == 0 and d["removed"] == 0


def test_line_diff_handles_empty_old():
    d = wb.line_diff("", "全新草稿\n第二行")
    assert d["added"] == 2 and d["old_lines"] == 0
