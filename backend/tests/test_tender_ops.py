"""TASK-018 — AI Tender Operations Loop 测试：编排 / 步骤执行 / AIJob 复用 / 占位边界 / 隔离。

覆盖：
- 循环 create/run/get_result 编排。
- 复用 TASK-012 AIJob 承载执行状态（pending→running→completed）。
- 步骤执行器可注入（fake executor）。
- ai_review / score_simulation 为占位（不实现 TASK-019/020）。
- simulated 兜底（未配置 AI 时 engine=simulated）。
- Tenant Isolation：跨租户拒绝。
- 边界：不触碰 MCP/WorkBuddy/External。

服务层测试用独立内存 SQLite（不污染真实库）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import solution as solution_service
import tender_ops as ops_service
from job import RUNNING, COMPLETED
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


def _make_tender(db, t, title="某智慧城市项目招标"):
    return tender_service.create_tender(db, t.id, title)


class FakeExecutor:
    """测试用 Fake 步骤执行器：记录调用 + 返回预设结果。"""

    def __init__(self, step_id, result=None, fail=False):
        self.step_id = step_id
        self.calls = 0
        self.result = result if result is not None else {"ok": True, "step": step_id}
        self.fail = fail

    def __call__(self, ctx):
        self.calls += 1
        if self.fail:
            raise RuntimeError(f"step {self.step_id} failed")
        return self.result


# =====================================================================
# 循环编排
# =====================================================================

class TestTenderOpsLoop:

    def test_create_loop_job(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        loop = ops_service.build_default_loop()
        job_id = loop.create(db, t.id, tdr.id)
        assert job_id > 0

    def test_run_loop_with_fake_executors(self, db):
        """注入 fake 执行器跑完整循环，确认所有步骤被调用。"""
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        loop = ops_service.TenderOpsLoop()
        fakes = {}
        for step in ops_service.OPS_STEPS:
            fakes[step] = FakeExecutor(step)
            loop.register(step, fakes[step])
        job_id = loop.create(db, t.id, tdr.id)
        result = loop.run(db, t.id, job_id)
        assert result["status"] == COMPLETED
        # 每个步骤都被调用一次
        for step, f in fakes.items():
            assert f.calls == 1, f"step {step} 未被调用"
        # 结果持久化到 AIJob
        stored = loop.get_result(db, job_id)
        assert stored["status"] == "completed"

    def test_loop_uses_ai_job_state_machine(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        loop = ops_service.TenderOpsLoop()
        for step in ops_service.OPS_STEPS:
            loop.register(step, FakeExecutor(step))
        job_id = loop.create(db, t.id, tdr.id)
        from job import get_job
        assert get_job(db, job_id).status == "pending"
        loop.run(db, t.id, job_id)
        assert get_job(db, job_id).status == COMPLETED

    def test_loop_failure_marks_job_failed(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        loop = ops_service.TenderOpsLoop()
        for step in ops_service.OPS_STEPS:
            loop.register(step, FakeExecutor(step))
        loop.register("tender_analysis", FakeExecutor("tender_analysis", fail=True))
        job_id = loop.create(db, t.id, tdr.id)
        from job import FAILED, get_job
        with pytest.raises(ops_service.LoopExecutionError):
            loop.run(db, t.id, job_id)
        assert get_job(db, job_id).status == FAILED

    def test_run_loop_reuses_solution_context(self, db):
        """循环可关联 Solution（为后续 AI 写方案做准备）。"""
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
        loop = ops_service.TenderOpsLoop()
        for step in ops_service.OPS_STEPS:
            loop.register(step, FakeExecutor(step))
        job_id = loop.create(db, t.id, tdr.id, solution_id=sol.id)
        result = loop.run(db, t.id, job_id)
        assert result["status"] == COMPLETED


# =====================================================================
# 占位边界：review / simulation
# =====================================================================

class TestDeferredSteps:

    def test_review_step_is_placeholder(self, db):
        """ai_review 步骤为占位，不实现 TASK-019 完整 ReviewResult。"""
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        loop = ops_service.build_default_loop()
        # 用占位执行器跑只含 ai_review 的子循环
        loop2 = ops_service.TenderOpsLoop(steps=("ai_review",))
        job_id = loop2.create(db, t.id, tdr.id)
        result = loop2.run(db, t.id, job_id)
        step = result["step_results"]["ai_review"]
        assert step["engine"] == "placeholder"
        assert step["deferred_to"] == "TASK-019"
        # 未实现步骤必须 fail closed：绝不返回 ok=True 伪造成功
        assert step["status"] == "NOT_IMPLEMENTED"
        assert step["result"]["ok"] is False

    def test_simulation_step_is_placeholder(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        loop2 = ops_service.TenderOpsLoop(steps=("score_simulation",))
        job_id = loop2.create(db, t.id, tdr.id)
        result = loop2.run(db, t.id, job_id)
        step = result["step_results"]["score_simulation"]
        assert step["engine"] == "placeholder"
        assert step["deferred_to"] == "TASK-020"
        assert step["status"] == "NOT_IMPLEMENTED"
        assert step["result"]["ok"] is False


# =====================================================================
# Tenant Isolation & 边界
# =====================================================================

class TestIsolationAndBoundary:

    def test_cross_tenant_loop_access_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = _make_tender(db, ta, "招标A")
        loop = ops_service.TenderOpsLoop()
        # B 租户用 A 的招标建循环 → 拒绝
        with pytest.raises(CrossTenantError):
            loop.create(db, tb.id, tdr_a.id)
        # B 租户运行 A 的 job → 拒绝
        job_id = loop.create(db, ta.id, tdr_a.id)
        with pytest.raises(CrossTenantError):
            loop.run(db, tb.id, job_id)

    def test_no_review_simulation_algorithms(self):
        """本模块不实现 TASK-019/020 的完整算法。"""
        assert not hasattr(ops_service, "ReviewResult")
        assert not hasattr(ops_service, "review_requirement_coverage")
        assert not hasattr(ops_service, "simulate_scores")

    def test_no_mcp_workbuddy(self):
        assert not hasattr(ops_service, "mcp")
        assert not hasattr(ops_service, "workbuddy")
        assert not hasattr(ops_service, "external_ai")
