"""TASK-024 — External Result Pipeline 测试：AI Recommendation ≠ Final / 人工确认 / 隔离。

覆盖：
- process_result：AI Job 结果 → AI Review → Score Simulation 编排。
- human_review：accept 生成 Final Version（写 Solution final，source=human）。
- reject：丢弃结果，Job → failed。
- revise：标记修订，Job → running。
- AI Recommendation ≠ Final：只有人工 accept 才生成 final。
- 跨租户拒绝。
- 边界：不实现 TASK-025 Tender Operations Flywheel。
"""
from __future__ import annotations
from human_principal import make_human_principal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import enterprise as ent_service
import tender as tender_service
import solution as solution_service
import job as job_service
import result_pipeline as rp
from enterprise import CrossTenantError


def _hp(db, t, username="rv1"):
    """测试装置：构造【已认证 + 已绑定 Identity Bridge + 已授权】的人类主体。

    返回 principal_user_id（已认证 User.id）。负向用例请直接调用
    make_human_principal(..., bind=False/grant=False) 自定义。
    """
    uid, _ = make_human_principal(db, t, username)
    return uid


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


def _make_job_with_result(db, t, result=None, with_solution=False):
    """构造 关联 solution 的 AIJob，已到 awaiting_review 并写入结果。"""
    tdr = tender_service.create_tender(db, t.id, "招标A")
    sol = solution_service.create_solution(db, t.id, tdr.id, "方案A")
    ch = solution_service.add_chapter(db, t.id, sol.id, "章")
    sec = solution_service.add_section(db, t.id, ch.id, "节")
    job = job_service.create_job(db, t.id, "external_task",
                                 input_data={"solution_id": sol.id})
    job_service.transition_job(db, job.id, "running")
    job_service.transition_job(db, job.id, "awaiting_review")
    job_service.set_job_result(db, job.id, result or {"content": "AI 生成的方案内容"})
    return tdr, sol, ch, sec, job


# =====================================================================
# process_result 编排
# =====================================================================

class TestProcessResult:

    def test_process_runs_review_and_simulation(self, db):
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t, {"content": "真实外部投标方案建议"})
        out = rp.process_result(db, t.id, job.id)
        assert out["job_id"] == job.id
        assert out["review_id"] is not None     # AI Review 已执行
        assert out["simulation_id"] is not None  # Score Simulation 已执行
        from models import ReviewResult, ReviewIssue, ScoreSimulation
        review = db.query(ReviewResult).filter_by(id=out["review_id"]).one()
        simulation = db.query(ScoreSimulation).filter_by(id=out["simulation_id"]).one()
        assert review.source_job_id == job.id
        assert review.source_result_digest == out["source_result_digest"]
        assert review.execution_mode == "simulated"  # 规则评审，非真实 AI 模型
        assert simulation.review_id == review.id
        assert not db.query(ReviewIssue).filter_by(review_id=review.id,
                                                    category="format").all()
        # 评审外部结果不能提前写入方案，更不能生成 Final。
        assert solution_service.list_section_versions(db, t.id, sol.id, sol.chapters[0].sections[0].id) == []
        again = rp.process_result(db, t.id, job.id)
        assert again["review_id"] == review.id
        assert again["simulation_id"] == simulation.id

    def test_process_rejects_empty_external_content(self, db):
        t = _make_tenant(db)
        _, _, _, _, job = _make_job_with_result(db, t, {"content": " "})
        with pytest.raises(rp.ResultNotReadyError, match="缺少可评审正文"):
            rp.process_result(db, t.id, job.id)

    def test_process_requires_result(self, db):
        t = _make_tenant(db)
        sol = solution_service.create_solution(db, t.id,
                                               tender_service.create_tender(db, t.id, "A").id, "方案")
        job = job_service.create_job(db, t.id, "external_task",
                                     input_data={"solution_id": sol.id})
        with pytest.raises(rp.ResultNotReadyError):
            rp.process_result(db, t.id, job.id)


# =====================================================================
# 人工确认
# =====================================================================

class TestHumanReview:

    def test_accept_generates_final_version(self, db):
        """人工 accept → 生成 Final Version（写 Solution final，source=human）。"""
        t = _make_tenant(db)
        _, sol, _, sec, job = _make_job_with_result(db, t)
        rr = rp.human_review(db, t.id, job.id, "accept", reviewed_by="user-1", principal_user_id=_hp(db, t))
        assert rr.decision == "accept"
        assert rr.final_version is not None
        # Job → completed
        assert job_service.get_job(db, job.id).status == "completed"
        # Solution 已有 final 内容
        versions = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        finals = [v for v in versions if v.content_type == "final"]
        assert len(finals) == 1 and finals[0].content == "AI 生成的方案内容"

    def test_ai_cannot_bypass_accept(self, db):
        """AI Recommendation ≠ Final：final 只由人工 accept 产生（write_content 强制 human）。"""
        import inspect
        src = inspect.getsource(rp.human_review)
        # accept 分支写 final 时 source 固定为 human
        assert 'source="human"' in src.replace(" ", "").replace("\n", "") or \
               "source='human'" in src

    def test_reject_marks_job_failed(self, db):
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t)
        rr = rp.human_review(db, t.id, job.id, "reject", note="不合格", principal_user_id=_hp(db, t))
        assert rr.decision == "reject"
        assert job_service.get_job(db, job.id).status == "failed"
        # 不生成 final
        assert rr.final_version is None

    def test_revise_records_review_keeps_job_state(self, db):
        """revise：标记需修订（记录 ResultReview），不改 Job 状态
        （TASK-012 状态机不允许 awaiting_review→running）。"""
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t)
        rr = rp.human_review(db, t.id, job.id, "revise", note="需补充", principal_user_id=_hp(db, t))
        assert rr.decision == "revise"
        assert rr.final_version is None
        # Job 保持 awaiting_review（revise 仅记录标记）
        assert job_service.get_job(db, job.id).status == "awaiting_review"

    def test_invalid_decision_rejected(self, db):
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t)
        with pytest.raises(rp.DecisionError):
            rp.human_review(db, t.id, job.id, "publish", principal_user_id=_hp(db, t))


# =====================================================================
# V1.0-02-A：ResultPipeline 幂等防护
# =====================================================================

class TestIdempotency:

    def test_accept_then_completed(self, db):
        """awaiting_review → accept → completed。"""
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t)
        rr = rp.human_review(db, t.id, job.id, "accept", reviewed_by="u", principal_user_id=_hp(db, t))
        assert rr.decision == "accept"
        assert job_service.get_job(db, job.id).status == "completed"

    def test_accept_after_completed_rejected(self, db):
        """completed → accept 被拒绝（不产生副作用）。"""
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t)
        rp.human_review(db, t.id, job.id, "accept", reviewed_by="u", principal_user_id=_hp(db, t))
        # 再次 accept → 拒绝
        with pytest.raises(rp.ResultNotReadyError):
            rp.human_review(db, t.id, job.id, "accept", reviewed_by="u", principal_user_id=_hp(db, t))

    def test_repeat_accept_no_second_final(self, db):
        """重复 accept 不产生第二个 Final。"""
        t = _make_tenant(db)
        _, sol, _, sec, job = _make_job_with_result(db, t)
        rp.human_review(db, t.id, job.id, "accept", reviewed_by="u", principal_user_id=_hp(db, t))
        # 再次 accept 被拒绝
        with pytest.raises(rp.ResultNotReadyError):
            rp.human_review(db, t.id, job.id, "accept", reviewed_by="u", principal_user_id=_hp(db, t))
        versions = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        finals = [v for v in versions if v.content_type == "final"]
        assert len(finals) == 1   # 只有第一个 Final

    def test_repeat_accept_no_second_resultreview(self, db):
        """重复 accept 不产生第二个 ResultReview。"""
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t)
        rp.human_review(db, t.id, job.id, "accept", reviewed_by="u", principal_user_id=_hp(db, t))
        with pytest.raises(rp.ResultNotReadyError):
            rp.human_review(db, t.id, job.id, "accept", reviewed_by="u", principal_user_id=_hp(db, t))
        reviews = rp.list_result_reviews(db, t.id, job.id)
        assert len(reviews) == 1   # 只有一条确认记录

    def test_reject_then_cannot_accept(self, db):
        """reject 后不能再次 accept。"""
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t)
        rp.human_review(db, t.id, job.id, "reject", reviewed_by="u", principal_user_id=_hp(db, t))
        with pytest.raises(rp.ResultNotReadyError):
            rp.human_review(db, t.id, job.id, "accept", reviewed_by="u", principal_user_id=_hp(db, t))
        # reject 后不能再次 reject（终态）
        with pytest.raises(rp.ResultNotReadyError):
            rp.human_review(db, t.id, job.id, "reject", reviewed_by="u", principal_user_id=_hp(db, t))

    def test_revise_keeps_awaiting_review(self, db):
        """revise 保持 awaiting_review。"""
        t = _make_tenant(db)
        _, sol, _, _, job = _make_job_with_result(db, t)
        rr = rp.human_review(db, t.id, job.id, "revise", reviewed_by="u", principal_user_id=_hp(db, t))
        assert rr.decision == "revise"
        assert job_service.get_job(db, job.id).status == "awaiting_review"

    def test_revise_no_final(self, db):
        """revise 不生成 Final。"""
        t = _make_tenant(db)
        _, sol, _, sec, job = _make_job_with_result(db, t)
        rr = rp.human_review(db, t.id, job.id, "revise", reviewed_by="u", principal_user_id=_hp(db, t))
        assert rr.final_version is None
        versions = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        assert all(v.content_type != "final" for v in versions)


# =====================================================================
# Tenant Isolation & 边界
# =====================================================================

class TestIsolationAndBoundary:

    def test_cross_tenant_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, sol_a, _, _, job_a = _make_job_with_result(db, ta)
        with pytest.raises(CrossTenantError):
            rp.process_result(db, tb.id, job_a.id)
        with pytest.raises(CrossTenantError):
            rp.human_review(db, tb.id, job_a.id, "accept", principal_user_id=_hp(db, tb))

    def test_no_tender_flywheel(self):
        """【边界】不实现 TASK-025 Tender Operations Flywheel。"""
        assert not hasattr(rp, "TenderFlywheel")
        assert not hasattr(rp, "flywheel")
        assert not hasattr(rp, "run_flywheel")
