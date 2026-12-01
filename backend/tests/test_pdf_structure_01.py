"""PDF_STRUCTURE_01 — PDF 表格结构化提取。"""
from __future__ import annotations

import hashlib
import json
import os

import pytest

import template_library as lib

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "pdf")


def _bytes(name):
    with open(os.path.join(FIX, name), "rb") as fh:
        return fh.read()


def _secs(name):
    return lib.sections_for(name, _bytes(name), "")


def test_single_page_table_structure():
    secs = _secs("scoring_one_page.pdf")
    tables = [s for s in secs if s["kind"] == "table"]
    assert len(tables) == 1
    meta = json.loads(tables[0]["meta_json"])
    assert meta["page"] == 1
    assert meta["rows"] == 4 and meta["cols"] == 4
    assert meta["header"] == ["No.", "Item", "Score", "Category"]
    assert meta["matrix"][1] == ["1", "Technical Proposal", "12", "Tech"]
    assert meta["matrix"][3][2] == "4.5"


def test_multi_page_tables_keep_page_numbers():
    secs = _secs("scoring_multi_page.pdf")
    tables = [json.loads(s["meta_json"]) for s in secs if s["kind"] == "table"]
    assert len(tables) == 2
    assert {t["page"] for t in tables} == {1, 2}
    assert tables[0]["header"][1] == "Item"
    assert tables[1]["matrix"][1][1] == "LED Display"


def test_no_table_pdf_has_no_table_nodes():
    secs = _secs("no_table.pdf")
    assert not [s for s in secs if s["kind"] == "table"]
    body = " ".join(s["body"] for s in secs)
    assert "no tables" in body


def test_scanned_pdf_marked_ocr_required():
    secs = _secs("scanned_image.pdf")
    ocr = [s for s in secs if s["kind"] == "ocr_required"]
    assert len(ocr) == 1
    assert "OCR" in ocr[0]["title"]
    assert ocr[0]["body"] == ""


def test_duplicate_table_deduplicated():
    secs = _secs("duplicate_table.pdf")
    tables = [s for s in secs if s["kind"] == "table"]
    assert len(tables) == 1, "同一表格重复出现应只保留一份"


def test_table_text_not_duplicated_in_body():
    secs = _secs("scoring_one_page.pdf")
    body = " ".join(s["body"] for s in secs if s["kind"] != "table")
    assert "Technical Proposal" not in body, "表格内文字不应重复进入正文段落"


def test_fallback_when_pdf_engine_fails(monkeypatch):
    def _boom(_):
        raise RuntimeError("pdfplumber 崩了")
    monkeypatch.setattr(lib, "_pdf_blocks", _boom)
    secs = lib.sections_for("x.pdf", _bytes("no_table.pdf"), "一、标题\n正文内容")
    assert secs and secs[0]["kind"] in ("heading", "body")


def test_sha256_unchanged_by_parsing():
    raw = _bytes("scoring_one_page.pdf")
    before = hashlib.sha256(raw).hexdigest()
    lib.sections_for("x.pdf", raw, "")
    assert hashlib.sha256(raw).hexdigest() == before


def test_incomplete_header_still_parsed():
    secs = _secs("duplicate_table.pdf")
    meta = json.loads([s for s in secs if s["kind"] == "table"][0]["meta_json"])
    assert meta["cols"] >= 3
    assert meta["matrix"][0][0] == "No."


def test_cross_page_table_merged_into_one_node():
    secs = _secs("cross_page_table.pdf")
    tables = [s for s in secs if s["kind"] == "table"]
    assert len(tables) == 1, "跨页续表应合并为一个节点"
    meta = json.loads(tables[0]["meta_json"])
    assert meta["pages"] == [1, 2]
    assert meta["mode"] == "auto"       # 重复表头 + 对齐 → 自动合并
    assert meta["rows"] == 61           # 1 表头 + 60 数据行
    assert meta["matrix"][0] == ["No.", "Item", "Score", "Category"]
    assert meta["matrix"][1][0] == "1"
    assert meta["matrix"][-1][0] == "60"   # 末行不能丢
    assert ("自动合并" in tables[0]["title"]) or ("p1-2" in tables[0]["title"])


def test_repeated_header_dropped_on_merge():
    meta = json.loads([s for s in _secs("cross_page_table.pdf")
                       if s["kind"] == "table"][0]["meta_json"])
    headers = [r for r in meta["matrix"] if r[:2] == ["No.", "Item"]]
    assert len(headers) == 1, "重复表头应只保留一份"


def test_three_page_table_merged_no_row_loss():
    secs = _secs("three_page_table.pdf")
    tables = [s for s in secs if s["kind"] == "table"]
    assert len(tables) == 1
    meta = json.loads(tables[0]["meta_json"])
    assert meta["mode"] == "auto"
    assert len(meta["pages"]) >= 3
    nums = [r[0] for r in meta["matrix"][1:]]
    assert len(nums) == 140 and nums[-1] == "140"
    assert meta["matrix"][0] == ["No.", "Item", "Score", "Category"]
    assert meta["matrix"].count(meta["matrix"][0]) == 1


def test_large_table_kept_full_in_meta():
    secs = _secs("big_table_250.pdf")
    meta = json.loads([s for s in secs if s["kind"] == "table"][0]["meta_json"])
    assert meta["rows"] == 251
    assert len(meta["matrix"]) == 251
    assert meta["matrix"][-1][0] == "250"


def test_meta_for_ui_truncates_preview_not_data():
    big = {"rows": 250, "matrix": [["a"] * 3 for _ in range(250)]}
    ui = lib._meta_for_ui(json.dumps(big))
    assert ui["truncated"] is True
    assert ui["total_rows"] == 250
    assert len(ui["preview_matrix"]) == 200
    assert "matrix" not in ui


def test_possible_continuation_not_auto_merged():
    secs = _secs("possible_continuation.pdf")
    tables = [json.loads(s["meta_json"]) for s in secs if s["kind"] == "table"]
    assert len(tables) == 2, "仅凭列数相同+靠页底不得自动合并"
    assert tables[0]["mode"] == "independent"
    assert tables[0]["possible_next"] is True
    assert tables[1]["possible_prev"] is True


def test_independent_same_cols_no_candidate():
    secs = _secs("independent_same_cols.pdf")
    tables = [json.loads(s["meta_json"]) for s in secs if s["kind"] == "table"]
    assert len(tables) == 2
    assert not any(t["possible_next"] or t["possible_prev"] for t in tables)
