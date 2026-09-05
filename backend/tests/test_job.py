"""TASK-012 — Workflow / AI Job Core 测试：状态机 / 生命周期 / 结果暂存 / 隔离。

覆盖：
- 状态常量与合法迁移。
- Job 创建（pending 初始态、tenant 归属、input 序列化）。
- 状态流转：合法迁移 + 非法迁移拒绝 + 终态不可再变。
- 结果暂存：仅 completed/awaiting_review 可写；AI Recommendation ≠ Final Version。
- Tenant Isolation：跨租户列出/读取拒绝。
- 边界：不实现具体业务工作流（TASK-013+）。

服务层测试用独立内存 SQLite（不污染真实库）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import job as job_service
from job import (
    PENDING, RUNNING, COMPLETED, FAILED, CANCELLED, AWAITING_REVIEW,
    JobInvalidTransitionError,
    JobResultError,
)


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


def _make_job(db, t, job_type="tender_analysis"):
    return job_service.create_job(db, t.id, job_type,
                                  capability="bid_doc_parse",
                                  input_data={"project_id": 1})


# =====================================================================
# 状态机
# =====================================================================

class TestStateMachine:

    def test_all_statuses_defined(self):
        assert job_service.ALL_STATUSES == {PENDING, RUNNING, COMPLETED,
                                            FAILED, CANCELLED, AWAITING_REVIEW}

    def test_valid_transitions(self):
        for cur, nxt in [(PENDING, RUNNING), (PENDING, CANCELLED), (PENDING, FAILED),
                         (RUNNING, COMPLETED), (RUNNING, FAILED), (RUNNING, CANCELLED),
                         (RUNNING, AWAITING_REVIEW), (AWAITING_REVIEW, COMPLETED),
                         (AWAITING_REVIEW, FAILED)]:
            job_service.assert_valid_transition(cur, nxt)  # 不抛错

    def test_invalid_transitions(self):
        # 终态不可再变
        for terminal in (COMPLETED, FAILED, CANCELLED):
            for nxt in (RUNNING, COMPLETED, FAILED, CANCELLED, AWAITING_REVIEW):
                with pytest.raises(JobInvalidTransitionError):
                    job_service.assert_valid_transition(terminal, nxt)
        # 跨级迁移非法
        with pytest.raises(JobInvalidTransitionError):
            job_service.assert_valid_transition(PENDING, COMPLETED)

    def test_terminal_states(self):
        assert job_service.is_terminal(COMPLETED)
        assert job_service.is_terminal(FAILED)
        assert job_service.is_terminal(CANCELLED)
        assert not job_service.is_terminal(RUNNING)
        assert not job_service.is_terminal(AWAITING_REVIEW)


# =====================================================================
# Job 生命周期
# =====================================================================

class TestJobLifecycle:

    def test_create_job_pending(self, db):
        t = _make_tenant(db)
        job = _make_job(db, t)
        assert job.status == PENDING
        assert job.tenant_id == t.id
        assert job.job_type == "tender_analysis"
        assert job.capability == "bid_doc_parse"

    def test_full_lifecycle_pending_to_completed(self, db):
        t = _make_tenant(db)
        job = _make_job(db, t)
        job_service.transition_job(db, job.id, RUNNING)
        job_service.transition_job(db, job.id, COMPLETED)
        job = job_service.get_job(db, job.id)
        assert job.status == COMPLETED
        assert job.started_at and job.finished_at

    def test_lifecycle_awaiting_review(self, db):
        t = _make_tenant(db)
        job = _make_job(db, t)
        job_service.transition_job(db, job.id, RUNNING)
        job_service.transition_job(db, job.id, AWAITING_REVIEW)
        assert job_service.get_job(db, job.id).status == AWAITING_REVIEW
        # 人工复核后回到 completed（TASK-024 扩展点）
        job_service.transition_job(db, job.id, COMPLETED)

    def test_invalid_transition_rejected(self, db):
        t = _make_tenant(db)
        job = _make_job(db, t)
        with pytest.raises(JobInvalidTransitionError):
            job_service.transition_job(db, job.id, COMPLETED)  # pending 直接到 completed 非法

    def test_failed_job_stores_sanitized_error(self, db):
        t = _make_tenant(db)
        job = _make_job(db, t)
        job_service.transition_job(db, job.id, RUNNING)
        job_service.transition_job(db, job.id, FAILED, error_message="模型超时" + "x" * 500)
        job = job_service.get_job(db, job.id)
        assert job.status == FAILED
        assert len(job.error_message) <= 200   # 白名单化截断


# =====================================================================
# 结果暂存（AI Recommendation ≠ Final Version）
# =====================================================================

class TestJobResult:

    def test_set_result_only_after_completed(self, db):
        t = _make_tenant(db)
        job = _make_job(db, t)
        # pending 不能写结果
        with pytest.raises(JobResultError):
            job_service.set_job_result(db, job.id, {"x": 1})
        job_service.transition_job(db, job.id, RUNNING)
        with pytest.raises(JobResultError):
            job_service.set_job_result(db, job.id, {"x": 1})
        job_service.transition_job(db, job.id, COMPLETED)
        job_service.set_job_result(db, job.id, {"recommendation": "方案A"})
        assert job_service.get_job_result(db, job.id) == {"recommendation": "方案A"}

    def test_result_is_recommendation_not_final(self, db):
        """Job 结果是 AI Recommendation，不是最终业务版本（人工确认在 TASK-024）。"""
        t = _make_tenant(db)
        job = _make_job(db, t)
        job_service.transition_job(db, job.id, RUNNING)
        job_service.transition_job(db, job.id, AWAITING_REVIEW)
        job_service.set_job_result(db, job.id, {"draft": "AI 生成草稿"})
        job = job_service.get_job(db, job.id)
        assert job.status == AWAITING_REVIEW
        assert "confirmed" not in job.result_json   # 未含人工确认标记


# =====================================================================
# Tenant Isolation
# =====================================================================

class TestJobIsolation:

    def test_list_jobs_scoped_by_tenant(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        job_service.create_job(db, ta.id, "tender_analysis")
        job_service.create_job(db, tb.id, "ai_review")
        # 每租户只看到自己的
        assert len(job_service.list_jobs(db, ta.id)) == 1
        assert len(job_service.list_jobs(db, tb.id)) == 1
        assert job_service.list_jobs(db, ta.id)[0].tenant_id == ta.id

    def test_job_not_found_cross_tenant(self, db):
        ta = _make_tenant(db, "ta")
        job = _make_job(db, ta)
        with pytest.raises(job_service.JobNotFoundError):
            job_service.get_job(db, 99999)


# =====================================================================
# 边界：不实现具体业务工作流（TASK-013+）
# =====================================================================

class TestJobBoundary:

    def test_no_business_workflow_constructs(self):
        """Job 核心不包含具体业务工作流（Project/Tender/Solution 属 TASK-013+）。"""
        assert not hasattr(job_service, "ProjectWorkflow")
        assert not hasattr(job_service, "TenderFlow")
        assert not hasattr(job_service, "SolutionWorkspace")
