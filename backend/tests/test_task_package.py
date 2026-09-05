"""TASK-021 — AI Task Package 测试：核心字段 / 最小权限上下文 / 敏感黑名单 / 隔离 / 边界。

覆盖：
- Task Package 核心字段（task_id/tenant_id/project_id/agent/objective/input/constraints/output_schema/allowed_context）。
- 最小权限：allowed_context 只含授权引用，不 dump 全库。
- 敏感字段黑名单：allowed_context 含 password/api_key/secret 拒绝。
- 跨租户拒绝。
- 边界：不实现 TASK-022 MCP Server / TASK-023 WorkBuddy Executor。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import enterprise as ent_service
import tender as tender_service
import solution as solution_service
import task_package as tp_service
from task_package import SensitiveContentError, TaskPackageError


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
    """构造 项目 + 招标 + 方案 + 评分项 + 策略。"""
    p = ent_service.create_biz_project(db, t.id, "项目A")
    tdr = tender_service.create_tender(db, t.id, "招标A")
    sol = solution_service.create_solution(db, t.id, tdr.id, "方案A")
    return p, tdr, sol


# =====================================================================
# 核心字段
# =====================================================================

class TestTaskPackageFields:

    def test_create_with_required_fields(self, db):
        t = _make_tenant(db)
        p, tdr, sol = _make_ctx(db, t)
        pkg = tp_service.create_task_package(
            db, t.id, project_id=p.id, agent="tender-analysis",
            objective="分析招标方案", task_id="task_abc",
            input_data={"solution_id": sol.id},
        )
        assert pkg.task_id == "task_abc"
        assert pkg.tenant_id == t.id and pkg.project_id == p.id
        assert pkg.agent == "tender-analysis"
        assert pkg.status == "created"

    def test_task_id_auto_generated(self, db):
        t = _make_tenant(db)
        pkg = tp_service.create_task_package(db, t.id, objective="任务")
        assert pkg.task_id.startswith("task_")
        assert len(pkg.task_id) > 8


# =====================================================================
# 最小权限上下文（不是 DB dump）
# =====================================================================

class TestAllowedContextMinPrivilege:

    def test_allowed_context_builds_authorized_references(self, db):
        t = _make_tenant(db)
        _, tdr, sol = _make_ctx(db, t)
        ctx = tp_service.build_allowed_context(
            db, t.id, tender_id=tdr.id, solution_id=sol.id,
            allowed_document_ids=[1, 2, 3])
        # 只打包授权引用，不含完整内容 dump
        assert ctx["tender"]["id"] == tdr.id
        assert ctx["solution"]["id"] == sol.id
        assert ctx["knowledge"]["allowed_document_ids"] == [1, 2, 3]
        # 不 dump 招标的完整要求列表 / 方案完整正文
        assert "requirements" not in ctx["tender"]
        assert "full_text" not in ctx["solution"]

    def test_create_package_with_min_privilege_context(self, db):
        t = _make_tenant(db)
        _, tdr, sol = _make_ctx(db, t)
        ctx = tp_service.build_allowed_context(db, t.id, tender_id=tdr.id)
        pkg = tp_service.create_task_package(db, t.id, objective="分析",
                                             allowed_context=ctx)
        detail = tp_service.task_package_detail(db, pkg.task_id)
        assert detail["allowed_context"]["tender"]["id"] == tdr.id


# =====================================================================
# 敏感字段黑名单
# =====================================================================

class TestSensitiveBlacklist:

    def test_sensitive_context_rejected(self, db):
        """allowed_context 含敏感字段（password/api_key）→ 拒绝打包。"""
        t = _make_tenant(db)
        with pytest.raises(SensitiveContentError):
            tp_service.create_task_package(
                db, t.id, objective="x",
                allowed_context={"api_key": "sk-secret"})
        with pytest.raises(SensitiveContentError):
            tp_service.create_task_package(
                db, t.id, objective="x",
                allowed_context={"user": {"password_hash": "x"}})

    def test_nested_sensitive_rejected(self, db):
        t = _make_tenant(db)
        with pytest.raises(SensitiveContentError):
            tp_service.create_task_package(
                db, t.id, objective="x",
                allowed_context={"solution": {"authorization": "Bearer xxx"}})


# =====================================================================
# Tenant Isolation & 边界
# =====================================================================

class TestIsolationAndBoundary:

    def test_cross_tenant_project_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        p_a, _, _ = _make_ctx(db, ta)
        with pytest.raises(TaskPackageError):
            tp_service.create_task_package(db, tb.id, project_id=p_a.id, objective="x")

    def test_cross_tenant_tender_in_context_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, tdr_a, _ = _make_ctx(db, ta)
        with pytest.raises(TaskPackageError):
            tp_service.build_allowed_context(db, tb.id, tender_id=tdr_a.id)

    def test_list_task_packages_tenant_scoped(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tp_service.create_task_package(db, ta.id, objective="A")
        tp_service.create_task_package(db, tb.id, objective="B")
        assert len(tp_service.list_task_packages(db, ta.id)) == 1
        assert len(tp_service.list_task_packages(db, tb.id)) == 1

    def test_no_mcp_or_workbuddy(self):
        """【边界】不实现 TASK-022 MCP / TASK-023 WorkBuddy Executor。"""
        assert not hasattr(tp_service, "MCP")
        assert not hasattr(tp_service, "mcp_server")
        assert not hasattr(tp_service, "WorkBuddyExecutor")
        assert not hasattr(tp_service, "get_task_package_tool")
