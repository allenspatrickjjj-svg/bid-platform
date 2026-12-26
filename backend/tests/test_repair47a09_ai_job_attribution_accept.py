"""REPAIR-47A-09 — 带真实项目/招标归属的 AI 任务人工确收闭环。

背景（实测缺陷）：
    ``business_ai_launcher`` 两处 ``job_service.create_job`` 都只把 ``tender_id``
    放进 ``input_json.business_refs``，**从未传 biz_project_id / tender_id 列**。
    ``create_job`` 的兜底 ``_pick(input_data, "project_id")`` 也取不到嵌套 refs，
    于是业务 AI 作业的 ``AIJob.biz_project_id`` / ``tender_id`` 恒为 NULL：
      · ``list_jobs(project_id=...)`` 永远查不到这些作业；
      · 复盘/审计无法从作业反查业务标的。

冻结不变量：
    BUSINESS_AI_JOB_WITHOUT_ATTRIBUTION = 0     （refs 含本租户 tender 时必须落归属）
    CROSS_TENANT_TENDER_ATTRIBUTION = 0         （他人 tender 不得写入本租户作业）
    HUMAN_ACCEPT_BACKFILL_ATTRIBUTION = 0       （确收不得"顺手补"归属）
    ACCEPT_TERMINAL_STATE = completed
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import enterprise as enterprise_service
import job as job_service
import main as app_main
import seed as seed_mod
import solution as solution_service
import tenant as tenant_service
import tender as tender_service
from business_ai_launcher import _job_attribution
from database import Base, get_db
from human_principal import make_human_principal
from models import ResultReview


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(c, username="admin", password="123456"):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _project_tender(db, tenant_id, name="项目A"):
    prj = enterprise_service.create_biz_project(db, tenant_id, name)
    db.commit()
    tdr = tender_service.create_tender(db, tenant_id, title=f"{name}-招标",
                                       biz_project_id=prj.id)
    db.commit()
    return prj, tdr


class TestAttributionResolution:

    def test_same_tenant_tender_resolves_project(self, env):
        _, db = env
        t = tenant_service.create_tenant(db, "r47a09-a", "租户A")
        db.commit()
        prj, tdr = _project_tender(db, t.id)

        attr = _job_attribution(db, t.id, {"tender_id": tdr.id})
        assert attr == {"biz_project_id": prj.id, "tender_id": tdr.id}

    def test_cross_tenant_tender_not_attributed(self, env):
        _, db = env
        t1 = tenant_service.create_tenant(db, "r47a09-b1", "租户B1")
        t2 = tenant_service.create_tenant(db, "r47a09-b2", "租户B2")
        db.commit()
        _, tdr = _project_tender(db, t2.id, "他人项目")

        # 用 A 租户去解析 B 租户的招标 → 一律不落归属（fail closed）
        assert _job_attribution(db, t1.id, {"tender_id": tdr.id}) == {
            "biz_project_id": None, "tender_id": None}

    def test_missing_or_invalid_ref_yields_none(self, env):
        _, db = env
        t = tenant_service.create_tenant(db, "r47a09-c", "租户C")
        db.commit()
        assert _job_attribution(db, t.id, {}) == {"biz_project_id": None, "tender_id": None}
        assert _job_attribution(db, t.id, None) == {"biz_project_id": None, "tender_id": None}
        assert _job_attribution(db, t.id, {"tender_id": "abc"}) == {
            "biz_project_id": None, "tender_id": None}
        assert _job_attribution(db, t.id, {"tender_id": 999999}) == {
            "biz_project_id": None, "tender_id": None}


class TestAttributedHumanAccept:

    def test_attributed_job_accepts_to_completed(self, env):
        """真实项目/招标归属的作业：确收 → completed，归属不得被改写。"""
        c, db = env
        auth = _login(c)
        t = tenant_service.create_tenant(db, "r47a09-d", "租户D")
        db.commit()
        _, principal = make_human_principal(db, t, username="admin", bind=True, grant=True)
        db.commit()
        prj, tdr = _project_tender(db, t.id, "确收项目")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案D")
        ch = solution_service.add_chapter(db, t.id, sol.id, "第一章")
        sec = solution_service.add_section(db, t.id, ch.id, "第1节")

        attr = _job_attribution(db, t.id, {"tender_id": tdr.id})
        job = job_service.create_job(db, t.id, "solution.generate_section",
                                     capability="module_rewrite",
                                     input_data={"tender_id": tdr.id,
                                                 "solution_id": sol.id},
                                     **attr)
        job_service.transition_job(db, job.id, "running")
        job_service.transition_job(db, job.id, "awaiting_review")
        job_service.set_job_result(db, job.id, {"content": "AI 建议正文"})
        db.commit()
        assert job.biz_project_id == prj.id and job.tender_id == tdr.id

        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept",
                         "reviewed_by": "SHOULD_BE_IGNORED"}, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["decision"] == "accept"

        db.expire_all()
        after = job_service.get_job(db, job.id)
        assert after.status == "completed"
        # 归属在确收前后保持一致，不被"顺手补"或清空
        assert after.biz_project_id == prj.id
        assert after.tender_id == tdr.id
        # reviewer 由服务端 principal 推导
        assert r.json()["reviewed_by"] != "SHOULD_BE_IGNORED"
        rr = db.query(ResultReview).filter_by(tenant_id=t.id, job_id=job.id).all()
        assert len(rr) == 1 and rr[0].decision == "accept"

    def test_job_list_filter_by_project_finds_attributed_job(self, env):
        """归属落库的真正意义：按项目过滤能查到作业。"""
        _, db = env
        t = tenant_service.create_tenant(db, "r47a09-e", "租户E")
        db.commit()
        prj, tdr = _project_tender(db, t.id, "过滤项目")
        job = job_service.create_job(db, t.id, "solution.generate_section",
                                     input_data={"tender_id": tdr.id},
                                     **_job_attribution(db, t.id, {"tender_id": tdr.id}))
        db.commit()

        rows = job_service.list_jobs(db, t.id, project_id=prj.id)
        assert [r.id for r in rows] == [job.id]
        # 未归属作业不得被项目过滤命中
        orphan = job_service.create_job(db, t.id, "solution.generate_section")
        db.commit()
        assert orphan.id not in [r.id for r in job_service.list_jobs(db, t.id, project_id=prj.id)]

    def test_accept_never_backfills_attribution(self, env):
        """无归属作业确收后仍为 NULL —— 不得按 session/租户猜测补归属。"""
        c, db = env
        auth = _login(c)
        t = tenant_service.create_tenant(db, "r47a09-f", "租户F")
        db.commit()
        make_human_principal(db, t, username="admin", bind=True, grant=True)
        db.commit()
        prj, tdr = _project_tender(db, t.id, "不归属项目")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案F")
        ch = solution_service.add_chapter(db, t.id, sol.id, "第一章")
        solution_service.add_section(db, t.id, ch.id, "第1节")

        job = job_service.create_job(db, t.id, "external_task",
                                     input_data={"solution_id": sol.id})
        job_service.transition_job(db, job.id, "running")
        job_service.transition_job(db, job.id, "awaiting_review")
        job_service.set_job_result(db, job.id, {"content": "正文"})
        db.commit()

        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept"}, headers=auth)
        assert r.status_code == 200, r.text

        db.expire_all()
        after = job_service.get_job(db, job.id)
        assert after.status == "completed"
        assert after.biz_project_id is None and after.tender_id is None


class TestLauncherWiring:
    """直连 launcher（WORKBUDDY，不调用 AI）：验证作业归属真的被写入。

    这条是缺陷的原始位置（launcher 里两处 create_job 都没传归属列），
    只有走一次真实 launch 才能证明修复接上了，而不是只测辅助函数。
    """

    def test_workbuddy_launch_persists_attribution(self, env, monkeypatch):
        c, db = env
        import rbac as rbac_service
        from auth import hash_password
        from models import LegacyUserMembership, Membership, Organization, Role, TenantUser, User
        import business_ai_launcher as launcher

        t = tenant_service.create_tenant(db, "r47a09-g", "租户G")
        db.commit()
        prj, tdr = _project_tender(db, t.id, "launch 项目")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案G")

        user = db.query(User).filter_by(username="admin").first()
        principal = TenantUser(tenant_id=t.id, username="launch#u", name="U",
                              password_hash=hash_password("pw"), status="active")
        db.add(principal)
        db.commit()
        db.refresh(principal)
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    tenant_user_id=principal.id, role_code="member"))
        role = Role(tenant_id=t.id, code="launch-ops", name="launch ops", is_system=False)
        db.add(role)
        db.commit()
        db.refresh(role)
        rbac_service.ensure_system_rbac(db)      # 权限点行必须先存在
        for code in ("tender.read", "tender.write"):
            rbac_service.assign_permission_to_role(db, role.id, code)
        org = Organization(tenant_id=t.id, code="launch-org", name="launch org")
        db.add(org)
        db.commit()
        db.refresh(org)
        db.add(Membership(tenant_id=t.id, organization_id=org.id,
                          user_id=principal.id, role_code=role.code))
        db.commit()

        launch = launcher.launch_business_ai(
            db, t.id, principal.id,
            task_type="solution.generate_section",
            execution_mode="WORKBUDDY",
            business_refs={"tender_id": tdr.id, "solution_id": sol.id},
            instruction="生成技术方案章节",
            idempotency_key="r47a09-idem-1",
        )
        assert launch["mode"] == "WORKBUDDY"

        from models import AIJob
        jobs = (db.query(AIJob).filter(AIJob.tenant_id == t.id,
                                       AIJob.tender_id == tdr.id).all())
        assert len(jobs) == 1, [ (j.id, j.tender_id, j.biz_project_id) for j in db.query(AIJob).all() ]
        assert jobs[0].biz_project_id == prj.id


class TestSolutionLinkFromBusinessRefs:
    """业务 AI 作业的 solution 关联（缺陷 2：确收不写 Final）。

    launcher 把 refs 放在 ``input_json.business_refs``，顶层无 solution_id；
    ``_job_solution_id`` 此前只读顶层 → accept 时 sol_id=None，
    Human Accept 成功却从不写 SolutionContent final。
    """

    def test_job_solution_id_reads_business_refs(self, env):
        _, db = env
        from result_pipeline import _job_solution_id
        t = tenant_service.create_tenant(db, "r47a09-h", "租户H")
        db.commit()
        prj, tdr = _project_tender(db, t.id, "refs 项目")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案H")

        job = job_service.create_job(
            db, t.id, "solution.generate_section",
            capability="module_rewrite",
            input_data={"task_type": "solution.generate_section",
                        "business_refs": {"tender_id": tdr.id,
                                          "solution_id": sol.id}})
        db.commit()
        assert _job_solution_id(db, job) == sol.id

    def test_accept_writes_final_for_business_ai_job(self, env):
        """业务 AI 作业确收必须真的产出 final 版本（而不是只改状态）。"""
        c, db = env
        auth = _login(c)
        t = tenant_service.create_tenant(db, "r47a09-i", "租户I")
        db.commit()
        make_human_principal(db, t, username="admin", bind=True, grant=True)
        db.commit()
        prj, tdr = _project_tender(db, t.id, "final 项目")
        sol = solution_service.create_solution(db, t.id, tdr.id, "方案I")
        ch = solution_service.add_chapter(db, t.id, sol.id, "第一章")
        sec = solution_service.add_section(db, t.id, ch.id, "第1节")

        job = job_service.create_job(
            db, t.id, "solution.generate_section",
            capability="module_rewrite",
            input_data={"task_type": "solution.generate_section",
                        "business_refs": {"tender_id": tdr.id,
                                          "solution_id": sol.id}},
            **_job_attribution(db, t.id, {"tender_id": tdr.id}))
        job_service.transition_job(db, job.id, "running")
        job_service.transition_job(db, job.id, "awaiting_review")
        job_service.set_job_result(db, job.id, {"content": "AI 生成的技术方案正文"})
        db.commit()

        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept"}, headers=auth)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["solution_id"] == sol.id
        assert body["final_version"] is not None

        finals = [v for v in solution_service.list_section_versions(
            db, t.id, sol.id, sec.id) if v.content_type == "final"]
        assert len(finals) == 1
        assert "AI 生成的技术方案正文" in (finals[0].content or "")


class TestFlywheelStepDegradationVisible:
    """飞轮步骤降级必须可见（缺陷 3：静默 simulated）。

    实测：tender_ops 的 5 个步骤 capability（tender_analysis /
    scoring_breakdown / risk_identification / capability_matching /
    tender_strategy）在 routing.json 中都不存在，因此每次执行都落到
    simulated 占位；旧实现 except Exception 后不记录任何原因，
    调用方只能看到 engine=simulated，无法区分"密钥缺失/模型不可用/命名写错"。
    """

    def test_unavailable_capability_reports_reason(self, env):
        _, db = env
        import tender_ops as ops_service

        t = tenant_service.create_tenant(db, "r47a09-j", "租户J")
        db.commit()
        tdr = tender_service.create_tender(db, t.id, title="降级测试招标")
        db.commit()

        executors = ops_service._default_executors()
        fn = executors["tender_analysis"]
        ctx = ops_service.StepContext(db, t.id, tdr.id, None, "tender_analysis", 1)
        out = fn(ctx)
        # 引擎仍诚实标注 simulated（不伪造 ai）
        assert out["engine"] == "simulated"
        # 但必须带出降级原因，且原因指向真实缺口
        assert out.get("degraded") is True
        assert "unavailable" in (out.get("degraded_reason") or "")
        assert "tender_analysis" in (out.get("degraded_reason") or "")
