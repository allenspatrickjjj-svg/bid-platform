"""Phase 28 — Human Accept 安全门禁回归测试。

门禁链路（服务端强制）：
    Authenticated User.id
      → IdentityResolutionService（Identity Bridge）
      → TenantUser.id
      → Tenant isolation
      → RBAC authorization
      → eligible reviewed External Result
      → Human Accept
      → Final

核心断言：``reviewed_by`` 不再是可信身份来源；服务端从 authenticated
principal 推导 reviewer identity，客户端任何输入都无法覆盖。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import tender as tender_service
import solution as solution_service
import job as job_service
import result_pipeline as rp
from enterprise import CrossTenantError
from identity_bridge import IdentityNotBoundError
from rbac import PermissionDeniedError
from human_principal import make_human_principal, grant_review_permission


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_job_awaiting(db, t):
    tdr = tender_service.create_tender(db, t.id, "招标A")
    sol = solution_service.create_solution(db, t.id, tdr.id, "方案A")
    ch = solution_service.add_chapter(db, t.id, sol.id, "章")
    sec = solution_service.add_section(db, t.id, ch.id, "节")
    job = job_service.create_job(db, t.id, "external_task",
                                 input_data={"solution_id": sol.id})
    job_service.transition_job(db, job.id, "running")
    job_service.transition_job(db, job.id, "awaiting_review")
    job_service.set_job_result(db, job.id, {"content": "AI 生成的方案内容"})
    db.commit()
    return tdr, sol, ch, sec, job


# =====================================================================
# 负向：各类未授权 / 伪造一律 DENY
# =====================================================================

class TestDenyPaths:

    def test_unauthenticated_accept_denied(self, db):
        """无服务端 principal（None / 0 / 负数 / 字符串）一律拒绝。"""
        t = _make_tenant(db)
        _, _, _, _, job = _make_job_awaiting(db, t)
        for bad in (None, 0, -1, "admin", "1", True, False):
            with pytest.raises(rp.HumanPrincipalRequiredError):
                rp.human_review(db, t.id, job.id, "accept",
                                reviewed_by="admin", principal_user_id=bad)

    def test_unbound_user_denied(self, db):
        """已认证但 Identity Bridge 未绑定 → 拒绝（fail closed）。"""
        t = _make_tenant(db)
        _, _, _, _, job = _make_job_awaiting(db, t)
        uid, _ = make_human_principal(db, t, username="unbound", bind=False)
        with pytest.raises(IdentityNotBoundError):
            rp.human_review(db, t.id, job.id, "accept",
                            reviewed_by="unbound", principal_user_id=uid)
        # 拒绝后不得产生任何副作用
        assert rp.list_result_reviews(db, t.id, job.id) == []
        assert job_service.get_job(db, job.id).status == "awaiting_review"

    def test_insufficient_rbac_denied(self, db):
        """已绑定但缺少 review.accept 权限 → 拒绝（解析 ≠ 授权）。"""
        t = _make_tenant(db)
        _, _, _, _, job = _make_job_awaiting(db, t)
        uid, _ = make_human_principal(db, t, username="noright",
                                      bind=True, grant=False)
        with pytest.raises(PermissionDeniedError):
            rp.human_review(db, t.id, job.id, "accept",
                            reviewed_by="noright", principal_user_id=uid)

    def test_cross_tenant_denied(self, db):
        """Job 属于 ta，却以 tb 身份/租户调用 → 拒绝（租户隔离）。"""
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _, _, _, _, job_a = _make_job_awaiting(db, ta)
        # 主体在 tb 已绑定且已授权，但 job_a 属于 ta
        uid, _ = make_human_principal(db, tb, username="crosser")
        with pytest.raises(CrossTenantError):
            rp.human_review(db, tb.id, job_a.id, "accept",
                            principal_user_id=uid)

    def test_tenant_id_from_other_tenant_not_bound_denied(self, db):
        """主体只属于 ta，却请求 tb 租户 → Identity Bridge fail closed。"""
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        uid, _ = make_human_principal(db, ta, username="onlya")
        _, _, _, _, job_b = _make_job_awaiting(db, tb)
        with pytest.raises(IdentityNotBoundError):
            rp.human_review(db, tb.id, job_b.id, "accept",
                            principal_user_id=uid)


# =====================================================================
# 伪造 reviewed_by 不得覆盖服务端身份
# =====================================================================

class TestForgedReviewedBy:

    def test_forged_reviewed_by_cannot_override_principal(self, db):
        """客户端提交 "admin" / 他人用户名 / 他人ID，均被服务端身份覆盖。"""
        t = _make_tenant(db)
        _, _, _, _, job = _make_job_awaiting(db, t)
        uid, tu = make_human_principal(db, t, username="realreviewer")

        for forged in ("admin", "root", "someone-else", str(uid + 999),
                       "platform_admin"):
            # 每个伪造值都会消耗状态，因此用独立 job
            _, _, _, _, j = _make_job_awaiting(db, t)
            rr = rp.human_review(db, t.id, j.id, "accept",
                                 reviewed_by=forged, principal_user_id=uid)
            # 一律记录为服务端推导的真实 principal 身份
            assert rr.reviewed_by == tu.username, (
                f"伪造 {forged!r} 竟然覆盖了服务端身份: {rr.reviewed_by}")


# =====================================================================
# 正向：已认证 + 已绑定 + 已授权 → PASS
# =====================================================================

class TestAllowedPath:

    def test_authenticated_bound_human_pass(self, db):
        """完整合法链路：accept 成功并生成唯一 Final（source=human 语义）。"""
        t = _make_tenant(db)
        _, sol, _, sec, job = _make_job_awaiting(db, t)
        uid, tu = make_human_principal(db, t, username="okreviewer")

        rr = rp.human_review(db, t.id, job.id, "accept",
                             note="人工确认", principal_user_id=uid)
        assert rr.decision == "accept"
        assert rr.final_version is not None
        assert rr.reviewed_by == tu.username          # 服务端推导
        assert job_service.get_job(db, job.id).status == "completed"

        versions = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        finals = [v for v in versions if v.content_type == "final"]
        assert len(finals) == 1                        # 唯一 Final

    def test_duplicate_accept_denied(self, db):
        """重复 accept → 拒绝（终态幂等，不产生第二份 Final / ResultReview）。"""
        t = _make_tenant(db)
        _, sol, _, sec, job = _make_job_awaiting(db, t)
        uid, _ = make_human_principal(db, t, username="dupreviewer")

        rp.human_review(db, t.id, job.id, "accept", principal_user_id=uid)
        with pytest.raises(rp.ResultNotReadyError):
            rp.human_review(db, t.id, job.id, "accept", principal_user_id=uid)

        versions = solution_service.list_section_versions(db, t.id, sol.id, sec.id)
        assert len([v for v in versions if v.content_type == "final"]) == 1
        assert len(rp.list_result_reviews(db, t.id, job.id)) == 1


# =====================================================================
# AI / External Executor 不得获得 Human Accept 权限
# =====================================================================

class TestExecutorCannotAccept:

    def test_mcp_tool_surface_has_no_human_accept(self):
        """MCP 工具面不得暴露 human accept / final / knowledge 写权限。"""
        from mcp_transport import TOOLS
        names = set(TOOLS.keys())
        forbidden = {"human_review", "human_accept", "accept_result",
                     "create_final", "write_final", "deposit_knowledge"}
        assert not (names & forbidden), f"MCP 暴露了人工确认类工具: {names & forbidden}"

    def test_executor_permission_catalog_excludes_accept(self):
        """MCP 权限目录不得包含 review.accept。"""
        from mcp_tools import TOOL_PERMISSIONS
        assert "review.accept" not in set(TOOL_PERMISSIONS.values())
