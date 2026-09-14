"""TASK-019/Phase 12.6 — AI Review 测试：结构化维度 / 策略对齐 / 隔离。

覆盖：
- ReviewResult 绑定 tenant/tender/solution/solution_version。
- ReviewIssue 完整结构（severity/category/location/requirement/evidence/suggestion/status）。
- analyze_solution 生成 10 维度检查。
- Review 是 Recommendation，不写 Final Solution。
- 跨租户拒绝。
- 边界：不实现 TASK-020（无 expected_score/score_range/loss/模拟算法）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import solution as solution_service
import review as review_service
import strategy as strategy_service
from enterprise import CrossTenantError


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_solution_with_requirement(db, t, with_content=False):
    """构造 方案 + 招标要求 + 映射 + 可选章节内容。"""
    tdr = tender_service.create_tender(db, t.id, "某智慧城市项目招标")
    req = tender_service.add_requirement(db, t.id, tdr.id, "云资源池", content="≥1200核")
    sol = solution_service.create_solution(db, t.id, tdr.id, "技术方案")
    ch = solution_service.add_chapter(db, t.id, sol.id, "总体设计")
    sec = solution_service.add_section(db, t.id, ch.id, "架构设计")
    solution_service.map_requirement(db, t.id, sol.id, sec.id, req.id)
    if with_content:
        solution_service.write_content(db, t.id, sol.id, sec.id,
                                       "本方案采用云资源池架构，满足性能要求。",
                                       "ai_draft", source="ai")
    return tdr, req, sol, ch, sec


# =====================================================================
# ReviewResult / ReviewIssue 结构
# =====================================================================

class TestReviewStructure:

    def test_analyze_creates_review_bound_to_version(self, db):
        t = _make_tenant(db)
        tdr, req, sol, ch, sec = _make_solution_with_requirement(db, t)
        # 先写一版内容（版本号=1）
        solution_service.write_content(db, t.id, sol.id, sec.id, "内容", "ai_draft")
        rv = review_service.analyze_solution(db, t.id, sol.id)
        assert rv.tenant_id == t.id and rv.tender_id == tdr.id
        assert rv.solution_id == sol.id
        assert rv.solution_version == 1       # 绑定当前版本
        assert rv.execution_mode == "simulated"

    def test_issue_has_all_fields(self, db):
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_solution_with_requirement(db, t)
        rv = review_service.analyze_solution(db, t.id, sol.id)
        # 取一条 issue 验证结构
        issues = review_service.review_detail(db, rv.id)["issues"]
        assert len(issues) >= 1
        iss = issues[0]
        for field in ("severity", "category", "location", "requirement_id",
                      "evidence", "suggestion", "status"):
            assert field in iss, f"issue 缺字段 {field}"

    def test_multiple_reviews_do_not_overwrite(self, db):
        """Review 不覆盖历史 review：每次分析生成新 ReviewResult。"""
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_solution_with_requirement(db, t)
        r1 = review_service.analyze_solution(db, t.id, sol.id)
        r2 = review_service.analyze_solution(db, t.id, sol.id)
        assert r1.id != r2.id
        assert len(review_service.list_reviews(db, t.id, sol.id)) == 2


# =====================================================================
# 11 维度分析
# =====================================================================

class TestReviewDimensions:

    def test_all_eleven_categories_are_defined(self):
        assert len(review_service.REVIEW_CATEGORIES) == 11
        assert "strategy_alignment" in review_service.REVIEW_CATEGORIES

    def test_analyze_generates_issues_across_categories(self, db):
        t = _make_tenant(db)
        tdr, req, sol, ch, sec = _make_solution_with_requirement(db, t)
        rv = review_service.analyze_solution(db, t.id, sol.id)
        assert "策略对齐结论：无已批准策略" in rv.summary
        issues = review_service.review_detail(db, rv.id)["issues"]
        categories = {i["category"] for i in issues}
        # 至少覆盖 completeness / format / requirement_coverage
        assert "completeness" in categories or "format" in categories
        assert all(i["category"] in review_service.REVIEW_CATEGORIES
                   for i in issues)
        assert all(i["severity"] in review_service.SEVERITY_LEVELS
                   for i in issues)

    def test_analysis_with_content_and_no_issue_path(self, db):
        """完整方案内容 → 基础检查通过，无 critical 禁限项。"""
        t = _make_tenant(db)
        tdr, req, sol, ch, sec = _make_solution_with_requirement(db, t)
        solution_service.write_content(db, t.id, sol.id, sec.id,
                                       "本方案采用云资源池架构，满足全部技术参数要求。",
                                       "ai_draft", source="ai")
        rv = review_service.analyze_solution(db, t.id, sol.id)
        assert "策略对齐结论：无已批准策略" in rv.summary
        issues = review_service.review_detail(db, rv.id)["issues"]
        # 无 prohibited（禁限项）问题
        assert all(i["category"] != "prohibited" for i in issues)

    def test_approved_strategy_deviation_is_reported_without_writing_solution(self, db):
        t = _make_tenant(db)
        tdr, _, sol, _, sec = _make_solution_with_requirement(db, t)
        strategy = strategy_service.create_strategy(
            db, t.id, tdr.id, "差异化策略", competitive_strategy="differentiation")
        strategy_service.add_strength(db, t.id, strategy.id, "本地化运维")
        strategy_service.submit_strategy(db, t.id, strategy.id, created_by="author")
        strategy_service.approve_strategy(db, t.id, strategy.id, created_by="approver")
        sol.strategy_id = strategy.id
        db.commit()
        solution_service.write_content(db, t.id, sol.id, sec.id,
                                       "本方案仅描述通用交付流程。",
                                       "ai_draft", source="ai")

        rv = review_service.analyze_solution(db, t.id, sol.id)
        assert "策略对齐结论：偏离" in rv.summary
        issues = review_service.review_detail(db, rv.id)["issues"]
        alignment = [i for i in issues if i["category"] == "strategy_alignment"]
        assert len(alignment) == 1
        assert f"策略#{strategy.id}" in alignment[0]["evidence"]
        assert all(v.content_type != "final" for v in
                   solution_service.list_section_versions(db, t.id, sol.id, sec.id))

    def test_only_approved_snapshot_can_drive_alignment(self, db):
        t = _make_tenant(db)
        tdr, _, sol, _, sec = _make_solution_with_requirement(db, t)
        strategy = strategy_service.create_strategy(
            db, t.id, tdr.id, "未批准策略", competitive_strategy="low_price")
        sol.strategy_id = strategy.id
        db.commit()
        solution_service.write_content(db, t.id, sol.id, sec.id, "无关正文", "ai_draft")

        rv = review_service.analyze_solution(db, t.id, sol.id)
        assert "策略对齐结论：无已批准策略" in rv.summary
        issues = review_service.review_detail(db, rv.id)["issues"]
        assert all(i["category"] != "strategy_alignment" for i in issues)


# =====================================================================
# Review 是 Recommendation，不写 Final
# =====================================================================

class TestReviewIsRecommendation:

    def test_review_does_not_write_final_solution(self, db):
        """Review 是 Recommendation，不得自动写入 Final Solution。"""
        t = _make_tenant(db)
        _, _, sol, ch, sec = _make_solution_with_requirement(db, t)
        solution_service.write_content(db, t.id, sol.id, sec.id, "人工内容", "human_edit", source="human")
        review_service.analyze_solution(db, t.id, sol.id)
        # 方案内容未被 review 修改（无 final 自动写入）
        versions = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        assert all(v.content_type != "final" for v in versions)


# =====================================================================
# Tenant Isolation & 边界
# =====================================================================

class TestIsolationAndBoundary:

    def test_cross_tenant_review_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, _, sol_a, _, _ = _make_solution_with_requirement(db, ta)
        with pytest.raises(CrossTenantError):
            review_service.analyze_solution(db, tb.id, sol_a.id)

    def test_no_score_simulation(self):
        """【边界】不实现 TASK-020 评分模拟。"""
        assert not hasattr(review_service, "simulate_scores")
        assert not hasattr(review_service, "expected_score")
        assert not hasattr(review_service, "score_range")
        # 无评分模拟函数（expected_score/score_range 只作为边界注释出现，不实现为代码）
        for name in dir(review_service):
            if name in ("expected_score", "score_range", "simulate_scores",
                        "simulate_scoring"):
                assert False, f"实现了 TASK-020 能力: {name}"
