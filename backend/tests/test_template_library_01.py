"""AI_TEMPLATE_WORKSPACE_01 — 章节切分与专有信息标记。"""
from __future__ import annotations

import json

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


def test_docx_keeps_table_structure():
    import io

    from docx import Document

    doc = Document()
    doc.add_heading("一、服务方案", level=1)
    doc.add_paragraph("正文说明")
    t = doc.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "项目"
    t.cell(0, 1).text = "要求"
    t.cell(1, 0).text = "响应"
    t.cell(1, 1).text = "4 小时"
    buf = io.BytesIO()
    doc.save(buf)

    secs = lib.sections_for("x.docx", buf.getvalue(), "")
    kinds = [s["kind"] for s in secs]
    assert "table" in kinds
    table = next(s for s in secs if s["kind"] == "table")
    meta = json.loads(table["meta_json"])
    assert meta["rows"] == 2 and meta["cols"] == 2
    assert meta["matrix"][0][0] == "项目"


def test_xlsx_sheet_structure():
    import io

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "评分表"
    ws.append(["序号", "评分项", "分值"])
    ws.append([1, "技术方案", 12])
    buf = io.BytesIO()
    wb.save(buf)

    secs = lib.sections_for("x.xlsx", buf.getvalue(), "")
    assert len(secs) == 1 and secs[0]["kind"] == "sheet"
    meta = json.loads(secs[0]["meta_json"])
    assert meta["sheet"] == "评分表"
    assert meta["header"] == ["序号", "评分项", "分值"]
    assert meta["rows"] == 2


def test_batch_partial_failure(monkeypatch):
    good = b"ok"
    bad = b"bad"

    def fake_create(db, tenant_id, **kw):
        if kw["filename"].endswith(".bad"):
            raise RuntimeError("解析失败")
        return {"id": 1, "sha256": "x" * 64, "existing": False}

    monkeypatch.setattr(lib, "create_template", fake_create)
    class _Q:
        def filter(self, *a, **k): return self
        def all(self): return []
    class _DB:
        def query(self, *a): return _Q()
    out = lib.create_batch(_DB(), 3, [("a.txt", good), ("b.bad", bad)], user=None)
    assert out["ok"] == 1 and out["failed"] == 1
    assert any(r.get("error") for r in out["results"])
