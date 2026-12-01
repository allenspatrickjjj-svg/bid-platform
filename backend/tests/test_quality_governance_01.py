"""AI_QUALITY_DASHBOARD_02 — 预警分类与整改键稳定性。"""
from __future__ import annotations

import quality_governance as qg


def test_alert_key_stable_and_unique():
    a = qg._key(1, "评分要求覆盖", "未响应条款A")
    b = qg._key(1, "评分要求覆盖", "未响应条款A")
    c = qg._key(1, "评分要求覆盖", "未响应条款B")
    d = qg._key(2, "评分要求覆盖", "未响应条款A")
    assert a == b and a != c and a != d


def test_category_mapping_covers_technical_and_business():
    assert qg.CATEGORY_BY_DIM["技术参数响应完整性"] == "技术风险"
    assert qg.CATEGORY_BY_DIM["商务服务承诺完整性"] == "商务风险"
    assert qg.CATEGORY_BY_DIM["未经证实的承诺"] == "真实性风险"
    assert qg.CATEGORY_BY_DIM["旧项目专有残留"] == "真实性风险"


def test_high_level_dims():
    assert qg.LEVEL_BY_DIM["评分要求覆盖"] == "high"
    assert qg.LEVEL_BY_DIM["未经证实的承诺"] == "high"
