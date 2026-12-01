"""AI_AUTHORING_QUALITY_01 — 条款级覆盖分析。"""
from __future__ import annotations

import quality_analysis as qa

REQ = ("1. 技术方案思路清晰，内容详实，技术路线合理，得12分。\n"
       "2. 提供完整的系统架构图与设备清单，缺一项扣1分。\n"
       "3. 提供 7×24 小时响应承诺及备件保障方案，得4.5分。")
PROP = "我方技术方案思路清晰，技术路线合理，并提供系统架构图。响应机制为7×24小时热线，备件本地库。"


def test_split_clauses_by_numbering():
    cs = qa.split_clauses(REQ)
    assert len(cs) == 3
    assert cs[0].startswith("1")
    assert "设备清单" in cs[1]


def test_clause_dedup_and_min_length():
    cs = qa.split_clauses("短句。重复条款内容一致。重复条款内容一致。")
    assert len(cs) == 1


def test_tokens_keeps_rate_and_drops_score_numbers():
    t = qa.tokens("提供 7×24 小时服务，得4.5分")
    assert "7×24" in t
    assert "4.5" not in t


def test_covered_partial_missing_classification():
    r = qa.analyze_text(REQ, PROP)
    statuses = [c["status"] for c in r["clauses"]]
    assert statuses[0] == "covered"
    assert statuses[1] == "missing"
    assert statuses[2] in ("partial", "covered")
    assert r["summary"]["covered"] == 1
    assert r["coverage_ratio"] > 0


def test_empty_proposal_marks_all_missing():
    r = qa.analyze_text(REQ, "")
    assert r["summary"]["missing"] == len(r["clauses"])
    assert r["coverage_ratio"] == 0


def test_pending_when_proposal_says_pending():
    r = qa.analyze_text("提供检测报告与认证证书。", "该部分待确认，尚未提供。")
    assert r["clauses"][0]["status"] == "pending"


def test_digit_mismatch_downgrades():
    r = qa.analyze_text("响应时间不超过 2 小时。", "响应时间满足要求，服务及时。")
    assert r["clauses"][0]["status"] in ("partial", "missing")
    assert r["clauses"][0]["digit_mismatch"] is True


def test_missing_brief_lists_gaps():
    r = qa.analyze_text(REQ, PROP)
    r["item"] = {"name": "技术方案", "max_score": 12.0}
    text = qa.missing_brief(r)
    assert "评分点：技术方案" in text
    assert "缺关键词" in text


GOOD = ("一、需求理解\n本项目为视频会议室建设，需满足 8m×2.4m 显示面积、点间距 1.25mm、亮度 600cd/㎡。\n"
        "二、技术方案\n采用 SMD1010 模组 320×160mm，分辨率 256×128，刷新 3840Hz。\n"
        "三、实施计划\n分三阶段实施，每阶段 5 个工作日，投入 3 名工程师。\n"
        "四、售后保障\n提供 7×24 小时热线，4 小时内到场，整机质保 3 年。")


def _score(text):
    return qa._specificity_score(text), qa._structure_score(text), qa._conciseness_score(text)


def test_specificity_rewards_numbers():
    spec, _, _ = _score(GOOD)
    assert spec["numbers"] >= 6
    assert spec["score"] > 6


def test_specificity_penalises_filler():
    filler = "我们将确保优质高效的全方位一站式服务，专业团队丰富经验，竭诚为您服务。" * 3
    spec, _, _ = _score(filler)
    assert spec["filler_hits"] > 0
    assert spec["score"] < 6


def test_structure_counts_headings():
    _, st, _ = _score(GOOD)
    assert st["heads"] >= 4
    assert st["score"] >= 10


def test_conciseness_detects_duplicates():
    _, _, c = _score("同一句话。同一句话。同一句话。")
    assert c["dup_ratio"] > 0.3


def test_empty_text_scores_zero_via_structure():
    spec, st, c = _score("")
    assert spec["score"] == 0 and st["heads"] == 0 and c["score"] == 0


# ---------------- v2 九维评分（AI_QUALITY_GOVERNANCE_02）

GOOD_TEXT = ("一、需求理解\n本项目需满足点间距 1.25mm、亮度 600cd/㎡、显示面积 8m×2.4m，依据招标文件第三章。\n"
             "二、技术方案\n采用 SMD1010 模组 320×160mm，分辨率 256×128，刷新 3840Hz，参数见检测报告。\n"
             "三、实施计划\n分三阶段，每阶段 5 个工作日，投入 3 名工程师，进度安排见附件。\n"
             "四、售后服务\n提供 7×24 小时热线，4 小时内到场，整机质保 3 年，备件本地库，含培训与应急方案。")


def test_grade_bands():
    assert qa.grade_of(90) == "优秀"
    assert qa.grade_of(80) == "良好"
    assert qa.grade_of(65) == "待完善"
    assert qa.grade_of(59.9) == "不合格"


def test_nine_dimensions_sum_to_score():
    r = qa.evaluate(GOOD_TEXT, REQ)
    assert len(r["dimensions"]) == 9
    assert abs(sum(d["score"] for d in r["dimensions"]) - r["score"]) < 0.05
    assert r["rules_version"] == qa.RULES_VERSION


def test_dimension_missing_fields_present():
    r = qa.evaluate(GOOD_TEXT, REQ)
    for d in r["dimensions"]:
        assert {"name", "score", "max", "reason", "suggestion", "kind"} <= set(d)


def test_low_quality_text_scores_below_threshold():
    r = qa.evaluate("我们将提供优质高效的全方位服务，确保一切顺利。", REQ)
    assert r["score"] < qa.MIN_SCORE
    assert r["needs_rewrite"] is True
    assert any(i["kind"] == "内容缺失" for i in r["issues"])


def test_legacy_residue_flagged_as_confirmed_mismatch():
    r = qa.evaluate("合同编号：ABC-2023，本项目承接自其他项目。", REQ)
    legacy = [d for d in r["dimensions"] if d["name"] == "旧项目专有残留"][0]
    assert legacy["score"] < legacy["max"]
    assert any(i["kind"] == "确认不符合" for i in r["issues"])


def test_unverified_claims_deduct_and_mark_pending():
    claims = [{"level": "high", "status": "pending", "text": "7×24 响应，4 小时到场"}]
    r = qa.evaluate(GOOD_TEXT, REQ, claims=claims)
    dim = [d for d in r["dimensions"] if d["name"] == "未经证实的承诺"][0]
    assert dim["score"] < dim["max"]
    assert any(i["kind"] == "人工待确认" for i in r["issues"])


def test_missing_evidence_flagged_not_as_wrong_fact():
    claims = [{"level": "medium", "status": "pending", "text": "刷新 3840Hz"}]
    r = qa.evaluate(GOOD_TEXT, REQ, claims=claims)
    evidence_issues = [i for i in r["issues"] if i["dim"] == "证据与原文一致性"]
    assert all(i["kind"] == "证据缺失" for i in evidence_issues)


def test_override_requires_meaningful_reason():
    try:
        qa.create_override(None, 1, 1, reason="短", user=None)
    except ValueError as exc:
        assert "8" in str(exc)
    else:
        raise AssertionError("理由过短应被拒绝")
