"""PROJECT_INTELLIGENCE_01 — 导入抽取纯函数与冲突规则。"""
from __future__ import annotations

import import_intel_service as svc


def test_classify_categories():
    assert svc._classify("技术方案") == "technical"
    assert svc._classify("售后服务") == "commercial"
    assert svc._classify("投标报价") == "price"


def test_extract_scores_from_table_rows():
    text = (
        "[评分表1:2] 序号 | 评审项目 | 评分标准 | 材料 | 分值\n"
        "[评分表1:3] 1 | 技术方案 | 思路清晰 | 方案文本 | 12\n"
        "[评分表1:4] 2 | 售后服务 | 响应及时 | 承诺函 | 4.5\n"
        "[评分表1:5] | 分值合计 | | | 16.5\n"
    )
    items = svc._extract_scores_from_tables(text)
    names = {i["name"]: i["points"] for i in items}
    assert names["技术方案"] == 12.0
    assert names["售后服务"] == 4.5
    assert all("合计" not in n for n in names)


def test_score_row_rejects_out_of_range():
    text = "[评分表1:3] 1 | 设备 | 说明 | — | 999\n"
    assert svc._extract_scores_from_tables(text) == []


def test_extract_equipment_rows():
    text = "[表8:3] 1 | LED显示屏 | 20 | 平方米 | 点间距1.25\n"
    rows = svc._extract_equipment(text)
    assert rows and rows[0]["no"] == 1 and rows[0]["quantity"] == "20"


def test_dedupe_keeps_first():
    items = [{"name": "技术方案", "points": 12.0},
             {"name": "技术方案", "points": 12.0},
             {"name": "售后服务", "points": 4.5}]
    assert len(svc._dedupe_scores(items)) == 2


def test_num_parses_chinese_amounts():
    assert svc._num("939860元") == 939860.0
    assert svc._num("1,280 万元") == 1280.0
    assert svc._num("") is None
