"""PROJECT_INTELLIGENCE_02 — 评分表精确抽取（列语义 + 合计校验）。"""
from __future__ import annotations

import os

import pytest

import import_intel_service as svc

DOCX = r"C:/Users/louka/Desktop/5274---24SC00JG58 视频会议室设备器材采购项目 发售稿.docx"


class _Cell:
    def __init__(self, text):
        self.text = text


class _Row:
    def __init__(self, cells):
        self.cells = [_Cell(c) for c in cells]


class _Table:
    def __init__(self, rows):
        self.rows = [_Row(r) for r in rows]


@pytest.fixture()
def fake_docx(monkeypatch):
    """构造 docx.Document 的替身，避免依赖真实文件。"""
    import docx

    holder = {}

    def fake_open(_):
        return holder["doc"]

    monkeypatch.setattr(docx, "Document", fake_open)
    return holder


def _doc(tables):
    class D:
        def __init__(self, ts):
            self.tables = ts
    return D(tables)


def test_table_column_extraction(fake_docx):
    fake_docx["doc"] = _doc([
        _Table([
            ["序号", "评审项目", "评审内容及规则", "投标人需提供的资料", "标准分值（分）"],
            ["", "技术方案", "思路清晰", "提供技术方案", "12"],
            ["", "技术指标", "全部满足", "检测报告", "12"],
            ["分值合计", "分值合计", "分值合计", "分值合计", "24"],
        ]),
    ])
    tables = svc._docx_score_tables(b"")
    items = svc._extract_scores_precise(tables)
    assert [i["name"] for i in items] == ["技术方案", "技术指标"]
    assert [i["points"] for i in items] == [12.0, 12.0]
    assert items[0]["locator"] == "表1!r2"
    assert tables[0]["total"] == 24.0


def test_total_row_not_counted_as_item(fake_docx):
    fake_docx["doc"] = _doc([
        _Table([["序号", "评审项目", "规则", "材料", "分值"],
                ["", "售后服务", "响应及时", "承诺", "4.5"],
                ["分值合计", "分值合计", "分值合计", "分值合计", "4.5"]]),
    ])
    items = svc._extract_scores_precise(svc._docx_score_tables(b""))
    assert len(items) == 1 and items[0]["points"] == 4.5


def test_empty_form_table_skipped(fake_docx):
    """应答表模板（有表头无数据）不得产生评分项。"""
    fake_docx["doc"] = _doc([
        _Table([["序号", "评分项目", "评分标准", "应答情况", "应答页码", "备注"],
                ["1", "", "", "", "", ""], ["2", "", "", "", "", ""]]),
    ])
    assert svc._docx_score_tables(b"") == []


def test_price_table_detected_by_keyword(fake_docx):
    fake_docx["doc"] = _doc([
        _Table([["序号", "评审项目", "规则", "材料", "分值"],
                ["1.", "文件编写", "编制规范", "", "2.5"],
                ["2.", "报价", "基准价法", "", "22.5"],
                ["分值合计", "分值合计", "分值合计", "分值合计", "25"]]),
    ])
    items = svc._extract_scores_precise(svc._docx_score_tables(b""))
    assert {i["category"] for i in items} == {"price"}
    assert round(sum(i["points"] for i in items), 2) == 25.0


def test_xlsx_requires_header_before_rows():
    text = (
        "[Sheet1]\n"
        "1 | 设备 | 20 | 平方米\n"                      # 无表头 → 不是评分
        "序号 | 评审项目 | 规则 | 材料 | 分值\n"
        "1 | 技术方案 | 思路 | 方案 | 12\n"
    )
    items = svc._extract_scores_from_xlsx(text)
    assert len(items) == 1 and items[0]["name"] == "技术方案"


def test_duplicate_items_deduped():
    items = [{"name": "技术方案", "points": 12.0}, {"name": "技术方案", "points": 12.0}]
    assert len(svc._dedupe_scores(items)) == 1


@pytest.mark.skipif(not os.path.exists(DOCX), reason="真实招标文件不在本机")
def test_real_tender_totals():
    """真实 5274：18 项，技术 60 / 商务 15 / 价格 25。"""
    tables = svc._docx_score_tables(open(DOCX, "rb").read())
    items = svc._extract_scores_precise(tables)
    assert len(items) == 18
    got = {c: round(sum(i["points"] for i in items if i["category"] == c), 2)
           for c in ("technical", "commercial", "price")}
    assert got == {"technical": 60.0, "commercial": 15.0, "price": 25.0}
    assert all(i["locator"].startswith("表") for i in items)
