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
