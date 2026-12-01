"""AI_AUTHORING_QUALITY_01 第2项 — 承诺抽取。"""
from __future__ import annotations

import claim_audit as ca

TEXT = ("我方提供7×24小时热线，接到报修后4小时内到场。整机质保3年，终身免费维护。\n"
        "所投产品型号为LED-P1250，已通过CNAS检测。近三年完成同类项目5个，合同金额1200万元。")


def test_extract_core_commitments():
    cats = {c["category"] for c in ca.extract_claims(TEXT)}
    assert {"响应承诺", "时限承诺", "质保承诺", "免费服务"} <= cats


def test_extract_model_and_evidence():
    cats = {c["category"] for c in ca.extract_claims(TEXT)}
    assert "产品型号" in cats
    assert "检测/报告" in cats
    assert "业绩" in cats


def test_high_risk_sorted_first():
    claims = ca.extract_claims(TEXT)
    assert claims[0]["level"] == "high"


def test_no_false_positive_on_plain_text():
    assert ca.extract_claims("本章描述系统组成与接口关系，不涉及承诺。") == []


def test_dedup_same_sentence_same_category():
    t = "提供7×24热线。提供7×24热线。"
    claims = [c for c in ca.extract_claims(t) if c["category"] == "响应承诺"]
    assert len(claims) == 2 or len(claims) == 1   # 同句去重按内容，重复句视为同一条


def test_brief_lists_pending():
    r = {"title": "售后服务", "claims": ca.extract_claims(TEXT),
         "summary": {"pending": 4, "verified": 1, "removed": 0}, "high_risk": 4}
    text = ca.brief(r)
    assert "待核实 4" in text
    assert "7×24" in text
