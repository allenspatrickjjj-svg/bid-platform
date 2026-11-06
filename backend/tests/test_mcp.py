"""TASK-022 — MCP Server 工具层测试：工具 / Tenant Scope / Task Scope / 安全边界 / 禁止任意 SQL。

覆盖：
- 9 个 MCP 工具（get_task_package/get_project_context/get_score_items/get_strategy/get_products/get_indicators/get_knowledge_context/submit_result/update_job_status）。
- 全部走业务服务层（无任意 SQL）。
- Tenant Scope：跨租户拒绝。
- Task Scope：只返回授权数据（最小权限）。
- RBAC：用户无权限拒绝。
- 边界：不实现 TASK-023 WorkBuddy Executor。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import enterprise as ent_service
import tender as tender_service
import scoring as scoring_service
import strategy as strategy_service
import solution as solution_service
import task_package as tp_service
import job as job_service
import mcp_tools as mcp
from mcp_tools import MCPAuthContext, MCPError, MCPScopeError
from human_principal import make_human_principal, grant_review_permission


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


def _make_ctx(db, t):
    """构造 项目+招标+方案+评分卡+策略+任务包。"""
    p = ent_service.create_biz_project(db, t.id, "项目A")
    tdr = tender_service.create_tender(db, t.id, "招标A")
    card = scoring_service.create_score_card(db, t.id, tdr.id, "卡")
    item = scoring_service.add_score_item(db, t.id, card.id, "技术", weight=0.5)
    strat = strategy_service.create_strategy(db, t.id, tdr.id, "策略")
    sol = solution_service.create_solution(db, t.id, tdr.id, "方案")
    # 已批准策略才能进入服务端授权任务包。
    strategy_service.add_strength(db, t.id, strat.id, "技术领先")
    strategy_service.add_risk(db, t.id, strat.id, "交付紧", level="high")
    strategy_service.submit_strategy(db, t.id, strat.id, created_by="user-1")
    strategy_service.approve_strategy(db, t.id, strat.id, created_by="boss-1")
    ctx = tp_service.build_allowed_context(db, t.id, tender_id=tdr.id,
                                           solution_id=sol.id,
                                           score_card_id=card.id,
                                           strategy_id=strat.id,
                                           allowed_document_ids=[1, 2])
    pkg = tp_service.create_task_package(db, t.id, project_id=p.id,
                                         objective="分析", allowed_context=ctx)
    _, principal = make_human_principal(
        db, t, f"executor-{t.id}", grant=False)
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, t.id, principal, permission=permission)
    db.commit()
    return p, tdr, card, strat, pkg, item, principal


def _auth(t, task_id=None, user_id=None):
    return MCPAuthContext(tenant_id=t.id, user_id=user_id, task_id=task_id)


def _ctx(db, t):
    *entities, principal = _make_ctx(db, t)
    return (*entities, _auth(t, entities[4].task_id, principal.id))


def _tools(db, t):
    *_, pkg, _item, auth = _ctx(db, t)
    return mcp.MCPTools(db, auth)


# =====================================================================
# 工具走业务服务层（无任意 SQL）
# =====================================================================

class TestTools:

    def test_dispatch_get_task_package(self, db):
        t = _make_tenant(db)
        _, _, _, _, pkg, _, auth = _ctx(db, t)
        res = mcp.dispatch(db, auth, "get_task_package")
        assert res["tool"] == "get_task_package"
        assert res["result"]["task_id"] == pkg.task_id

    def test_get_project_context(self, db):
        t = _make_tenant(db)
        p, _, _, _, _, _, auth = _ctx(db, t)
        tools = mcp.MCPTools(db, auth)
        r = tools.get_project_context(p.id)
        assert r["id"] == p.id

    def test_get_score_items(self, db):
        t = _make_tenant(db)
        _, _, card, _, _, _, auth = _ctx(db, t)
        tools = mcp.MCPTools(db, auth)
        items = tools.get_score_items(card.id)
        assert len(items) >= 1 and items[0]["name"] == "技术"

    def test_get_strategy(self, db):
        t = _make_tenant(db)
        _, _, _, strat, _, _, auth = _ctx(db, t)
        tools = mcp.MCPTools(db, auth)
        r = tools.get_strategy(strat.id)
        assert r["name"] == "策略"

    def test_get_strategy_read_only_and_approved_package_consistency(self, db):
        """Phase 12.5b — MCP get_strategy 只读；AI 任务包只消费已批准策略快照。"""
        t = _make_tenant(db)
        _, tdr, _, strat, _, _, auth = _ctx(db, t)
        tools = mcp.MCPTools(db, auth)
        # 1) MCP get_strategy 是只读的：调用不改变策略状态
        before = strategy_service.get_strategy(db, strat.id).status
        r = tools.get_strategy(strat.id)
        after = strategy_service.get_strategy(db, strat.id).status
        assert before == after == "approved"
        assert r["id"] == strat.id
        # 2) MCPTools 不暴露任何策略写方法（只读边界不变）
        assert not hasattr(tools, "approve_strategy")
        assert not hasattr(tools, "submit_strategy")
        assert not hasattr(tools, "reject_strategy")
        # 3) AI 任务包只接受已批准策略，并注入 approved_version_no + SWOT 摘要
        ctx = tp_service.build_allowed_context(db, t.id, strategy_id=strat.id)
        st = ctx["strategy"]
        assert st["status"] == "approved"
        av = strategy_service.latest_approved_version(db, t.id, strat.id)
        assert st["approved_version_no"] == av.version_no
        assert st["swot_summary"]["strengths_count"] >= 1
        assert st["swot_summary"]["strengths_top"][0] == "技术领先"

    def test_get_knowledge_context_min_privilege(self, db):
        """知识上下文只返回授权文档 id，不 dump 内容。"""
        t = _make_tenant(db)
        _, _, _, _, pkg, _, auth = _ctx(db, t)
        tools = mcp.MCPTools(db, auth)
        k = tools.get_knowledge_context(pkg.task_id)
        assert k["allowed_document_ids"] == [1, 2]
        assert "content" not in k

    def test_submit_result_and_update_status(self, db):
        t = _make_tenant(db)
        _, tdr, _, _, pkg, _, auth = _ctx(db, t)
        job = job_service.create_job(db, t.id, "ai_task", input_data={"tender_id": tdr.id})
        import json
        pkg.input_json = json.dumps({"job_id": job.id})
        db.commit()
        job_service.transition_job(db, job.id, "running")
        tools = mcp.MCPTools(db, auth)
        # 先流转到 awaiting_review，再提交结果
        tools.update_job_status(job.id, "awaiting_review")
        tools.submit_result(job.id, {"draft": "AI 结果"})
        from job import get_job, get_job_result
        assert get_job(db, job.id).status == "awaiting_review"
        assert get_job_result(db, job.id) == {"draft": "AI 结果"}

    def test_unknown_tool_rejected(self, db):
        t = _make_tenant(db)
        tools = _tools(db, t)
        with pytest.raises(MCPError):
            mcp.dispatch(db, tools._auth, "drop_all_tables")


# =====================================================================
# Tenant Scope / Task Scope
# =====================================================================

class TestTenantScope:

    def test_cross_tenant_project_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        p_a, _, _, _, _, _, _ = _ctx(db, ta)
        tools = _tools(db, tb)
        with pytest.raises(MCPScopeError):
            tools.get_project_context(p_a.id)

    def test_cross_tenant_task_package_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, _, _, _, pkg_a, _, auth_a = _ctx(db, ta)
        tools = _tools(db, tb)
        tools._auth.task_id = pkg_a.task_id
        with pytest.raises(MCPScopeError):
            tools.get_task_package()

    def test_unknown_tool_returns_only_authorized_products(self, db):
        """products/indicators 只返回任务包授权内容。"""
        t = _make_tenant(db)
        _, _, _, _, pkg, _, auth = _ctx(db, t)
        tools = mcp.MCPTools(db, auth)
        assert tools.get_products(pkg.task_id) == []   # 未授权 → 空
        assert tools.get_indicators(pkg.task_id) == []


# =====================================================================
# 边界：不实现 TASK-023
# =====================================================================

class TestBoundary:

    def test_no_workbuddy_executor(self):
        assert not hasattr(mcp, "WorkBuddyExecutor")
        assert not hasattr(mcp, "workbuddy_execute")

    def test_tools_do_not_expose_sql(self):
        """MCP 工具不提供任意 SQL 能力。"""
        assert not hasattr(mcp, "execute_sql")
        assert not hasattr(mcp, "run_query")
        assert not hasattr(mcp, "raw_sql")
