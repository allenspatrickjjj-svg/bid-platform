"""HRA — Human Accept Authorization 定向回归（TASK-AI-BID-R2-CLOSE-HUMAN-AUTH-001）。

锁死 POST /api/jobs/{job_id}/review 的授权红线（不 mock 授权路径）：

- HRA-001 已认证 + 已绑定但【无 review.accept】→ 403
- HRA-002 未授权 accept → job 状态不变 + 无 Final + 无 ResultReview
- HRA-003 已授权 reviewer → 200 并按状态机进入终态
- HRA-004 已授权 reviewer 使用 server-derived identity
- HRA-005 forged reviewed_by 被忽略，记录真实 principal
- HRA-006 跨租户 reviewer → 拒绝（404，job 不变）
- HRA-007 anonymous → 401
- HRA-008 authenticated ordinary user（member，无 review.accept）→ 403
- HRA-009 duplicate accept → 既有幂等契约（400，终态不可重复确认）
- HRA-010 未授权 accept 无任何 final/knowledge 副作用

测试隔离（沿用 test_workspace.py 红线）：独立 :memory: SQLite + StaticPool +
dependency_overrides；真实登录 + 真实 Identity Bridge + 真实 RBAC，
不 mock require_password_current / assert_permission / human_review。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import tenant as tenant_service
import tender as tender_service
import solution as solution_service
import job as job_service
import seed as seed_mod
import main as app_main
from models import ResultReview
from auth import hash_password
from human_principal import make_human_principal
from models import User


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


def _make_tenant(db, code):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    return t


def _make_awaiting_job(db, tenant_id):
    """造 awaiting_review job + 方案树，返回 (job, sol, sec)。"""
    tdr = tender_service.create_tender(db, tenant_id, title="招标A")
    db.commit()
    sol = solution_service.create_solution(db, tenant_id, tdr.id, "方案A")
    ch = solution_service.add_chapter(db, tenant_id, sol.id, "第一章")
    sec = solution_service.add_section(db, tenant_id, ch.id, "第1节")
    job = job_service.create_job(db, tenant_id, "external_task",
                                 input_data={"solution_id": sol.id})
    job_service.transition_job(db, job.id, "running")
    job_service.transition_job(db, job.id, "awaiting_review")
    job_service.set_job_result(db, job.id, {"content": "最终版方案正文"})
    db.commit()
    return job, sol, sec


def _finals(db, tenant_id, sol_id, sec_id):
    return [v for v in solution_service.list_section_versions(
        db, tenant_id, sol_id, sec_id) if v.content_type == "final"]


def _review_records(db, tenant_id, job_id):
    return db.query(ResultReview).filter_by(
        tenant_id=tenant_id, job_id=job_id).all()


class TestHumanReviewAuthorization:

    # HRA-001 + HRA-002 + HRA-010
    def test_unauthorized_accept_403_no_side_effect(self, env):
        c, db = env
        auth = _login(c)
        t = _make_tenant(db, "hra1")
        # 已认证 + 已绑定身份桥，但【不授予 review.accept】
        make_human_principal(db, t, username="admin", bind=True, grant=False)
        db.commit()
        job, sol, sec = _make_awaiting_job(db, t.id)

        before = job_service.get_job(db, job.id).status
        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept",
                         "reviewed_by": "评审员"}, headers=auth)
        assert r.status_code == 403, r.text
        # HRA-002 状态不变
        assert job_service.get_job(db, job.id).status == before == "awaiting_review"
        # HRA-010 无 Final / 无 ResultReview 副作用
        assert len(_finals(db, t.id, sol.id, sec.id)) == 0
        assert len(_review_records(db, t.id, job.id)) == 0

    # HRA-003 + HRA-004
    def test_authorized_reviewer_200_server_derived(self, env):
        c, db = env
        auth = _login(c)
        t = _make_tenant(db, "hra3")
        _, tu = make_human_principal(db, t, username="admin", bind=True, grant=True)
        db.commit()
        job, sol, sec = _make_awaiting_job(db, t.id)

        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept",
                         "reviewed_by": "SHOULD_BE_IGNORED"}, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["decision"] == "accept"
        assert r.json()["final_version"] is not None
        # 状态机进入终态 completed
        assert job_service.get_job(db, job.id).status == "completed"
        # HRA-004 reviewer identity 由服务端 principal 推导，非客户端输入
        assert r.json()["reviewed_by"] != "SHOULD_BE_IGNORED"
        assert len(_finals(db, t.id, sol.id, sec.id)) == 1

    # HRA-005 forged reviewed_by 被忽略
    def test_forged_reviewed_by_ignored(self, env):
        c, db = env
        auth = _login(c)
        t = _make_tenant(db, "hra5")
        _, tu = make_human_principal(db, t, username="admin", bind=True, grant=True)
        db.commit()
        job, sol, sec = _make_awaiting_job(db, t.id)

        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept",
                         "reviewed_by": "ATTACKER_FORGED"}, headers=auth)
        assert r.status_code == 200, r.text
        # 最终 reviewer identity 必须是服务端推导（admin#t{id} 或 tenant_user#id），绝非伪造值
        assert "ATTACKER_FORGED" not in r.json()["reviewed_by"]
        rec = _review_records(db, t.id, job.id)
        assert len(rec) == 1
        assert "ATTACKER_FORGED" not in rec[0].reviewed_by

    # HRA-006 跨租户 reviewer 拒绝
    def test_cross_tenant_reviewer_denied(self, env):
        c, db = env
        auth = _login(c)
        ta = _make_tenant(db, "hraA")
        tb = _make_tenant(db, "hraB")
        # admin 只在租户 A 绑定 + 授权；job 属于租户 B
        make_human_principal(db, ta, username="admin", bind=True, grant=True)
        db.commit()
        job, sol, sec = _make_awaiting_job(db, tb.id)

        before = job_service.get_job(db, job.id).status
        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": tb.id, "decision": "accept",
                         "reviewed_by": "评审员"}, headers=auth)
        assert r.status_code in (403, 404), r.text
        assert job_service.get_job(db, job.id).status == before
        assert len(_finals(db, tb.id, sol.id, sec.id)) == 0
        assert len(_review_records(db, tb.id, job.id)) == 0

    # HRA-007 anonymous → 401
    def test_anonymous_denied_401(self, env):
        c, db = env
        t = _make_tenant(db, "hra7")
        make_human_principal(db, t, username="admin", bind=True, grant=True)
        db.commit()
        job, sol, sec = _make_awaiting_job(db, t.id)
        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept",
                         "reviewed_by": "评审员"})  # 无 Authorization 头
        assert r.status_code == 401, r.text
        assert len(_finals(db, t.id, sol.id, sec.id)) == 0

    # HRA-008 authenticated ordinary user 无 review.accept → 403
    def test_ordinary_member_without_permission_403(self, env):
        c, db = env
        # 建一个普通 member 用户（非 admin）
        ordinary = User(username="ordinary", name="ordinary", role="member",
                        password_hash=hash_password("123456"))
        db.add(ordinary)
        db.commit()
        auth = _login(c, username="ordinary", password="123456")
        t = _make_tenant(db, "hra8")
        # 绑定身份桥但不授权
        make_human_principal(db, t, username="ordinary", bind=True, grant=False)
        db.commit()
        job, sol, sec = _make_awaiting_job(db, t.id)

        r = c.post(f"/api/jobs/{job.id}/review",
                   json={"tenant_id": t.id, "decision": "accept",
                         "reviewed_by": "ordinary"}, headers=auth)
        assert r.status_code == 403, r.text
        assert job_service.get_job(db, job.id).status == "awaiting_review"
        assert len(_finals(db, t.id, sol.id, sec.id)) == 0
        assert len(_review_records(db, t.id, job.id)) == 0

    # HRA-009 duplicate accept 幂等
    def test_duplicate_accept_rejected(self, env):
        c, db = env
        auth = _login(c)
        t = _make_tenant(db, "hra9")
        make_human_principal(db, t, username="admin", bind=True, grant=True)
        db.commit()
        job, sol, sec = _make_awaiting_job(db, t.id)

        r1 = c.post(f"/api/jobs/{job.id}/review",
                    json={"tenant_id": t.id, "decision": "accept",
                          "reviewed_by": "评审员"}, headers=auth)
        assert r1.status_code == 200, r1.text
        # 终态 completed，重复 accept → 400（幂等：终态不可重复确认）
        r2 = c.post(f"/api/jobs/{job.id}/review",
                    json={"tenant_id": t.id, "decision": "accept",
                          "reviewed_by": "评审员"}, headers=auth)
        assert r2.status_code == 400, r2.text
        # 仍只有 1 条确认记录 + 1 个 final
        assert len(_review_records(db, t.id, job.id)) == 1
        assert len(_finals(db, t.id, sol.id, sec.id)) == 1
