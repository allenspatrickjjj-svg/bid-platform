"""AI_TEMPLATE_WORKSPACE_01 — 章节切分与专有信息标记。"""
from __future__ import annotations

import template_library as lib


def test_split_sections_by_headings():
    text = """一、项目概述
本项目建设视频会议室。

二、售后服务方案
提供 7×24 响应。

2.1 备件供应
本地备件库。
"""
    secs = lib.split_sections(text)
    assert [s["title"] for s in secs][:3] == ["一、项目概述", "二、售后服务方案", "2.1 备件供应"]
    assert secs[1]["level"] == 1
    assert secs[2]["level"] == 2
    assert "7×24" in secs[1]["body"]


def test_specific_content_marked_not_generic():
    text = """一、项目概述
项目编号：ZB-2025-001，甲方：某某局。

二、服务承诺
响应时限 2 小时到现场。
"""
    secs = lib.split_sections(text)
    assert secs[0]["generic"] == 0
    assert secs[1]["generic"] == 0


def test_generic_section_kept():
    secs = lib.split_sections("一、服务目标\n确保系统稳定运行。\n")
    assert secs and secs[0]["generic"] == 1


def test_plain_text_without_headings_returns_single_section():
    secs = lib.split_sections("没有任何标题的一段说明文字。")
    assert len(secs) == 1 and secs[0]["title"] == "（正文）"


def test_kinds_cover_required_types():
    for k in ("technical", "after_sales", "implementation", "schedule",
              "training", "quality", "emergency", "commercial"):
        assert k in lib.KINDS
