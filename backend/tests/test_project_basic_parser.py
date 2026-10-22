"""项目基础信息智能解析测试。

锁定红线：
- 只抽取文本中真实出现的内容，抽不到就列入 missing（绝不臆造）；
- 每个字段附原文证据，便于人工核对；
- 日期/金额归一化正确（元 → 万元）；
- 空输入、无匹配输入如实返回，不假称成功。
"""
from __future__ import annotations

from project_basic_parser import (
    _normalize_amount,
    _normalize_datetime,
    parse_project_basic_info,
)

SAMPLE = """采购公告
项目名称：某市智慧城市政务云平台建设项目
项目编号：ZB-2026-0731
招标人：某市大数据管理局
代理机构：某招标有限责任公司
开标时间：2026年8月15日 09:30
投标截止时间：2026年8月15日 09:00
拦标价：1280万元
项目预算：1500万元
"""


def test_parses_all_present_fields_with_evidence():
    r = parse_project_basic_info(SAMPLE)
    assert r["ok"] is True
    f = r["fields"]
    assert f["name"] == "某市智慧城市政务云平台建设项目"
    assert f["project_code"] == "ZB-2026-0731"
    assert f["tenderer"] == "某市大数据管理局"
    assert f["agency"] == "某招标有限责任公司"
    assert f["open_time"] == "2026-08-15 09:30"
    assert f["deadline"] == "2026-08-15 09:00"
    assert f["bid_ceiling"] == 1280.0
    assert f["budget"] == 1500.0
    # 每个字段都必须有原文证据
    assert set(r["evidence"].keys()) == set(f.keys())
    assert "项目名称：" in r["evidence"]["name"]


def test_missing_fields_reported_not_invented():
    """文本里没有的字段 → 进 missing，绝不出现在 fields 中。"""
    r = parse_project_basic_info(SAMPLE)
    assert "项目负责人" in r["missing"]
    assert "owner" not in r["fields"]
    assert "scale" not in r["fields"]


def test_empty_input_is_honest():
    r = parse_project_basic_info("   ")
    assert r["ok"] is False
    assert r["fields"] == {}
    assert "空" in r["message"]


def test_unrecognized_text_is_honest():
    r = parse_project_basic_info("这是一段与招标无关的文字，没有任何字段信息。")
    assert r["ok"] is False
    assert r["fields"] == {}


def test_amount_unit_conversion_yuan_to_wan():
    assert _normalize_amount("12,800,000元") == 1280.0
    assert _normalize_amount("1280万元") == 1280.0


def test_datetime_normalization():
    assert _normalize_datetime("2026年8月15日 09:30") == "2026-08-15 09:30"
    assert _normalize_datetime("2026-08-15") == "2026-08-15"


def test_alias_variants_supported():
    """不同招标文件写法（采购人/最高限价等）都应能识别。"""
    text = ("采购项目名称：某系统升级项目\n"
            "采购人：某局\n"
            "最高限价：980万元\n")
    r = parse_project_basic_info(text)
    f = r["fields"]
    assert f["name"] == "某系统升级项目"
    assert f["tenderer"] == "某局"
    assert f["bid_ceiling"] == 980.0
