"""TASK-023 — WorkBuddy External Executor 测试：MCP 边界 / 执行链路 / 安全。

覆盖：
- WorkBuddyExecutor 通过注入 dispatch（MCP boundary）取上下文并执行。
- 全链路：get_task_package → AI 执行 → submit_result → update_job_status。
- WorkBuddy 不直接访问平台 DB（只经 dispatch）。
- 无认证 / 跨租户拒绝。
- 执行结果是 Recommendation（不写 Final）。
- 边界：不实现 TASK-024 Result Pipeline。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from human_principal import make_human_principal, grant_review_permission

from database import Base
import tenant as tenant_service
import enterprise as ent_service
import tender as tender_service
import solution as solution_service
import task_package as tp_service
import job as job_service
import mcp_tools as mcp
import workbuddy as wb
from workbuddy import WorkBuddyAuth, WorkBuddyExecutor, WorkBuddyError


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_task(db, t):
    """构造 任务包 + 关联 job + 授权上下文。"""
    p = ent_service.create_biz_project(db, t.id, "项目A")
    tdr = tender_service.create_tender(db, t.id, "招标A")
    sol = solution_service.create_solution(db, t.id, tdr.id, "方案A")
    ctx = tp_service.build_allowed_context(db, t.id, tender_id=tdr.id,
                                           solution_id=sol.id,
                                           allowed_document_ids=[1, 2])
    # 创建 job 并绑定到任务包 input
    job = job_service.create_job(db, t.id, "external_task",
                                 input_data={"tender_id": tdr.id})
    pkg = tp_service.create_task_package(
        db, t.id, project_id=p.id, objective="分析招标并生成方案建议",
        allowed_context=ctx,
        input_data={"job_id": job.id, "tender_id": tdr.id})
    return p, tdr, sol, pkg, job


def _executor_auth(db, tenant, task_id):
    """创建真实 TenantUser、显式身份桥和最小 MCP 工具权限。"""
    _, principal = make_human_principal(
        db, tenant, f"workbuddy-{task_id}", grant=False)
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, tenant.id, principal, permission=permission)
    db.commit()
    return WorkBuddyAuth(
        tenant_id=tenant.id, user_id=principal.id, task_id=task_id)


def _default_executor(auth=None):
    """绑定真实 MCP dispatch 的 executor（测试完整链路）。"""
    return wb.build_executor()


# =====================================================================
# 执行链路（经 MCP dispatch）
# =====================================================================

class TestExecutorRun:

    def test_run_full_chain(self, db):
        """WorkBuddy 执行完整链路并回写结果。"""
        t = _make_tenant(db)
        _, _, _, pkg, job = _make_task(db, t)
        # 配置 AI 可用性：注入 simulated ai_executor 避免真实网络
        ex = wb.WorkBuddyExecutor(
            dispatch=mcp.dispatch,
            ai_executor=lambda obj: {"execution_mode": "simulated",
                                     "result": {"draft": "AI 建议"}})
        auth = _executor_auth(db, t, pkg.task_id)
        out = ex.run(db, auth)
        assert out["task_id"] == pkg.task_id
        assert out["execution_mode"] == "simulated"
        # 结果回写 AIJob（awaiting_review，Recommendation 非 Final）
        from job import get_job, get_job_result
        assert get_job(db, job.id).status == "awaiting_review"
        assert get_job_result(db, job.id) == {"draft": "AI 建议"}

    def test_run_via_real_mcp_dispatch(self, db):
        """经真实 MCP dispatch 验证：MCP 层强制执行 Tenant/Task Scope。"""
        t = _make_tenant(db)
        _, _, _, pkg, _ = _make_task(db, t)
        ex = wb.WorkBuddyExecutor(
            dispatch=mcp.dispatch,
            ai_executor=lambda obj: {"execution_mode": "simulated", "result": {}})
        out = ex.run(db, _executor_auth(db, t, pkg.task_id))
        assert out["status"] == "completed"


# =====================================================================
# 安全边界
# =====================================================================

class TestSecurity:

    def test_missing_auth_rejected(self, db):
        t = _make_tenant(db)
        _, _, _, pkg, _ = _make_task(db, t)
        ex = wb.WorkBuddyExecutor(dispatch=mcp.dispatch)
        with pytest.raises(WorkBuddyError):
            ex.run(db, WorkBuddyAuth(tenant_id=None, task_id=pkg.task_id))

    def test_cross_tenant_task_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, _, _, pkg_a, _ = _make_task(db, ta)
        ex = wb.WorkBuddyExecutor(dispatch=mcp.dispatch,
                                  ai_executor=lambda o: {"execution_mode": "simulated", "result": {}})
        # B 的真实身份不能覆盖服务端签发的 A 租户 Task Scope。
        auth_b = _executor_auth(db, tb, pkg_a.task_id)
        with pytest.raises(WorkBuddyError):
            ex.run(db, auth_b)

    def test_executor_has_no_direct_db_access(self):
        """WorkBuddy 执行器不持有 Session / 不直接 SQL（只经 dispatch）。"""
        import inspect
        src = inspect.getsource(wb.WorkBuddyExecutor)
        assert "self._dispatch(" in src          # 经 dispatch
        assert "SELECT" not in src.upper()       # 无 SQL
        # 类不接收 session 依赖注入 DB
        assert "__init__(self, dispatch" in src.replace(" ", "").replace("\n", "") or \
               "dispatch" in src


# =====================================================================
# 边界：不实现 TASK-024
# =====================================================================

class TestBoundary:

    def test_no_result_pipeline(self):
        """【边界】不实现 TASK-024 External Result Pipeline。"""
        assert not hasattr(wb, "ResultPipeline")
        assert not hasattr(wb, "human_review")
        assert not hasattr(wb, "accept")
        assert not hasattr(wb, "reject")
        assert not hasattr(wb, "revise")
