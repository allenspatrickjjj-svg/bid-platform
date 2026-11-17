"""V1.0-10 — 方案工作台 + AI Review + Score Simulation + Result Pipeline REST 测试。

覆盖：
- 方案 / 章节 / 小节 / 要求映射 / 版本化内容（ai_draft / human_edit）。
- AI Review（规则分析模拟）+ 评审列表/详情。
- Score Simulation + Re-score + 列表/详情。
- Result Pipeline：process_result（Review+Simulation）、human_review accept → Final、
  幂等（重复 accept 拒绝）、Recommendation ≠ Final（直接写 final → 400）。
- 跨租户访问拒绝（404）；未登录 401。

测试隔离（V1.0-05 红线）：独立临时 SQLite :memory: + StaticPool + dependency_overrides。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import tenant as tenant_service
import tender as tender_service
import solution as solution_service
import strategy as strategy_service
import job as job_service
import main as app_main


def _bind_human(db, t, extra_perms=()):
    """把已登录 admin 绑定为租户 t 下【已绑定 + 已授权】的人工主体。

    Human Gate 前置：API 层租户与身份均来自服务端会话，
    因此登录用户必须是该租户成员且 Identity Bridge 已绑定并具备 review.accept。

    BP-SEC-F2-12：`process_result` 端点现要求 solution.write，
    需要时通过 extra_perms 追加（不改变本用例任何业务断言）。
    """
    from human_principal import make_human_principal
    _, tu = make_human_principal(db, t, username="admin")
    if extra_perms:
        import rbac as _rbac
        from models import Membership, Role
        m = db.query(Membership).filter_by(tenant_id=t.id, user_id=tu.id).first()
        role = db.query(Role).filter_by(tenant_id=t.id, code=m.role_code).first()
        for code in extra_perms:
            _rbac.assign_permission_to_role(db, role.id, code)
    db.commit()
    return tu


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _make_tenant(db, code="t1"):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    # BP-SEC-F2-09：方案创建端点现要求调用方是租户成员；演示 admin 按「未绑定主体」
    # 绑定成员关系，从而走既有 admin 回退语义（不改变测试断言）。
    from models import LegacyUserMembership, User
    admin = db.query(User).filter_by(username="admin").first()
    if admin is not None and not db.query(LegacyUserMembership).filter_by(
            user_id=admin.id, tenant_id=t.id).first():
        db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t.id, role_code="member"))
        db.commit()
    return t


def _make_tender(db, tenant_id, title="招标A"):
    t = tender_service.create_tender(db, tenant_id, title=title)
    db.commit()
    return t


def _make_solution_tree(db, tenant_id, tender_id):
    """建方案 + 章节 + 小节，供内容写入 / 人工确认 final 使用。"""
    sol = solution_service.create_solution(db, tenant_id, tender_id, "方案A")
    ch = solution_service.add_chapter(db, tenant_id, sol.id, "第一章")
    sec = solution_service.add_section(db, tenant_id, ch.id, "第1节")
    db.commit()
    return sol, ch, sec


# =====================================================================
# 方案工作台
# =====================================================================

class TestSolutionApi:

    def test_solution_chapter_section_content_versions(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)

        r = c.post(f"/api/tenants/{t.id}/solutions",
                   json={"tender_id": tdr.id, "name": "政务云投标方案"}, headers=auth)
        assert r.status_code == 200, r.text
        sid = r.json()["id"]

        r = c.post(f"/api/solutions/{sid}/chapters",
                   json={"tenant_id": t.id, "title": "总体架构", "order_index": 1}, headers=auth)
        assert r.status_code == 200, r.text
        cid = r.json()["id"]

        r = c.post(f"/api/chapters/{cid}/sections",
                   json={"tenant_id": t.id, "title": "架构设计", "order_index": 1}, headers=auth)
        assert r.status_code == 200, r.text
        sec_id = r.json()["id"]

        # 写 AI 草稿
        r = c.post(f"/api/solutions/{sid}/sections/{sec_id}/content",
                   json={"tenant_id": t.id, "content_type": "ai_draft",
                         "content": "采用微服务架构"}, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["version_no"] == 1

        # 人工编辑（追加版本，version_no 递增，不覆盖草稿快照）
        r = c.post(f"/api/solutions/{sid}/sections/{sec_id}/content",
                   json={"tenant_id": t.id, "content_type": "human_edit",
                         "content": "调整为云原生架构"}, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["version_no"] == 2

        # 章节树
        r = c.get(f"/api/solutions/{sid}/chapters?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1
        assert len(r.json()[0]["sections"]) == 1

        # 版本列表（方案 + 小节）
        r = c.get(f"/api/solutions/{sid}/versions?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 2
        r = c.get(f"/api/solutions/{sid}/sections/{sec_id}/versions?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 2

    def test_direct_final_write_rejected(self, client):
        """AI 不能直接写 final（Recommendation ≠ Final 红线）。"""
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sol, ch, sec = _make_solution_tree(db, t.id, tdr.id)
        r = c.post(f"/api/solutions/{sol.id}/sections/{sec.id}/content",
                   json={"tenant_id": t.id, "content_type": "final",
                         "content": "强行写 final"}, headers=auth)
        assert r.status_code == 400

    def test_solution_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "sa")
        t2 = _make_tenant(db, "sb")
        tdr = _make_tender(db, t1.id)
        r = c.post(f"/api/tenants/{t1.id}/solutions",
                   json={"tender_id": tdr.id, "name": "s"}, headers=auth)
        sid = r.json()["id"]
        r2 = c.get(f"/api/solutions/{sid}/chapters?tenant_id={t2.id}", headers=auth)
        assert r2.status_code == 404


# =====================================================================
# AI Review + Score Simulation
# =====================================================================

class TestReviewSimulationApi:

    def test_review_and_simulation_flow(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sol, ch, sec = _make_solution_tree(db, t.id, tdr.id)

        # AI 评审（规则模拟）
        r = c.post(f"/api/solutions/{sol.id}/review",
                   json={"tenant_id": t.id, "execution_mode": "simulated"}, headers=auth)
        assert r.status_code == 200, r.text
        rid = r.json()["id"]

        # 评审详情含 issues
        r = c.get(f"/api/reviews/{rid}?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200
        assert "issues" in r.json()

        # 评分模拟（关联 review）
        r = c.post(f"/api/solutions/{sol.id}/simulate",
                   json={"tenant_id": t.id, "review_id": rid}, headers=auth)
        assert r.status_code == 200, r.text
        sim_id = r.json()["id"]

        # Re-score（新记录，不覆盖）
        r = c.post(f"/api/solutions/{sol.id}/rescore",
                   json={"tenant_id": t.id, "review_id": rid}, headers=auth)
        assert r.status_code == 200, r.text

        # 列表 + 详情
        r = c.get(f"/api/solutions/{sol.id}/simulations?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 2
        r = c.get(f"/api/simulations/{sim_id}?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and "expected_score" in r.json()

    def test_review_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "sa")
        t2 = _make_tenant(db, "sb")
        tdr = _make_tender(db, t1.id)
        sol, ch, sec = _make_solution_tree(db, t1.id, tdr.id)
        rid = c.post(f"/api/solutions/{sol.id}/review",
                     json={"tenant_id": t1.id}, headers=auth).json()["id"]
        r = c.get(f"/api/reviews/{rid}?tenant_id={t2.id}", headers=auth)
        assert r.status_code == 404

    def test_approved_strategy_review_and_simulation_contract(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        strategy = strategy_service.create_strategy(
            db, t.id, tdr.id, "approved", competitive_strategy="differentiation")
        strategy_service.add_strength(db, t.id, strategy.id, "local delivery")
        strategy_service.submit_strategy(db, t.id, strategy.id, created_by="author")
        strategy_service.approve_strategy(db, t.id, strategy.id, created_by="approver")
        sol = solution_service.create_solution(
            db, t.id, tdr.id, "strategy solution", strategy_id=strategy.id)

        response = c.post(
            f"/api/solutions/{sol.id}/review",
            json={"tenant_id": t.id, "execution_mode": "simulated"}, headers=auth)
        assert response.status_code == 200, response.text
        detail = c.get(
            f"/api/reviews/{response.json()['id']}?tenant_id={t.id}", headers=auth)
        assert detail.status_code == 200, detail.text
        assert any(issue["category"] == "strategy_alignment"
                   for issue in detail.json()["issues"])

        response = c.post(
            f"/api/solutions/{sol.id}/simulate",
            json={"tenant_id": t.id}, headers=auth)
        assert response.status_code == 200, response.text
        detail = c.get(
            f"/api/simulations/{response.json()['id']}?tenant_id={t.id}", headers=auth)
        assert detail.status_code == 200, detail.text
        impact = detail.json()["strategy_impact"]
        assert impact["strategy_id"] == strategy.id
        assert impact["approved_version_no"] == 2
        assert impact["basis"] == "approved_strategy_snapshot"
        assert impact["is_final"] is False


# =====================================================================
# Result Pipeline（人工确认 / 幂等 / Recommendation ≠ Final）
# =====================================================================

class TestResultPipelineApi:

    def _make_job_awaiting(self, db, tenant_id, solution_id):
        job = job_service.create_job(db, tenant_id, "external_task",
                                     input_data={"solution_id": solution_id})
        job_service.transition_job(db, job.id, "running")
        job_service.transition_job(db, job.id, "awaiting_review")
        job_service.set_job_result(db, job.id, {"content": "最终版方案正文"})
        return job

    def test_accept_generates_final_and_idempotent(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        _bind_human(db, t, extra_perms=("solution.write",))
        tdr = _make_tender(db, t.id)
        sol, ch, sec = _make_solution_tree(db, t.id, tdr.id)
        job = self._make_job_awaiting(db, t.id, sol.id)

        # process_result → Review + Simulation
        r = c.post(f"/api/jobs/{job.id}/process",
                   json={"tenant_id": t.id}, headers=auth)
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["review_id"] is not None
        assert out["simulation_id"] is not None

        assert c.get(f"/api/jobs/{job.id}/assessment?tenant_id={t.id}").status_code == 401
        material = c.get(f"/api/jobs/{job.id}/assessment?tenant_id={t.id}", headers=auth)
        assert material.status_code == 200, material.text
        assert material.json()["ready_for_accept"] is True
        assert material.json()["review"]["source_job_id"] == job.id
        assert material.json()["simulation"]["review_id"] == out["review_id"]

        # 人工确认 accept → Final
        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept",
                         "reviewed_by": "评审员"}, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["decision"] == "accept"
        assert r.json()["final_version"] is not None

        # 小节已产生 final 内容
        finals = [v for v in solution_service.list_section_versions(
            db, t.id, sol.id, sec.id) if v.content_type == "final"]
        assert len(finals) == 1

        # 幂等：再次 accept → 400（终态不可重复确认）
        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept",
                         "reviewed_by": "评审员"}, headers=auth)
        assert r.status_code == 400

        # 确认记录仅 1 条
        r = c.get(f"/api/jobs/{job.id}/reviews?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1

    def test_reject_does_not_generate_final(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        _bind_human(db, t)
        tdr = _make_tender(db, t.id)
        sol, ch, sec = _make_solution_tree(db, t.id, tdr.id)
        job = self._make_job_awaiting(db, t.id, sol.id)
        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "reject",
                         "note": "不合格", "reviewed_by": "评审员"}, headers=auth)
        assert r.status_code == 200, r.text
        finals = [v for v in solution_service.list_section_versions(
            db, t.id, sol.id, sec.id) if v.content_type == "final"]
        assert len(finals) == 0

    def test_unauth_401(self, client):
        c, db = client
        t = _make_tenant(db)
        _bind_human(db, t)
        assert c.get(f"/api/tenants/{t.id}/solutions").status_code == 401
