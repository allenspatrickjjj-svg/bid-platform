"""BP-SEC-F2-13 — Workspace 写接口成功路径链（正向业务可用性回归）。

串成一条真实链路：chapter → section → content → mapping → review → simulate → rescore → process_result。
目的：证明 F2-11/F2-12 加闸后**合法用户仍能完整走通业务**（不是只会 403）。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (AIJob, LegacyUserMembership, Membership, Requirement, Solution,
                    SolutionChapter, SolutionSection, Tender, User)

PWD = "123456"


@pytest.fixture()
def client():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    db = S()
    rbac_service.ensure_system_rbac(db)
    u = User(username="probe", name="p", role="member",
             password_hash=hash_password(PWD), title="t")
    db.add(u); db.commit()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db, u
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close(); eng.dispose()


def _login(c):
    r = c.post("/api/auth/login", json={"username": "probe", "password": PWD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant(db, user, code="ch1"):
    t = tenant_service.create_tenant(db, code, f"T{code}")
    org = tenant_service.create_organization(db, t.id, f"o-{code}", "d"); db.commit()
    tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                role_code="member", tenant_user_id=tu.id)); db.commit()
    role = rbac_service.create_role(db, t.id, f"r-{code}", "方案编制")
    for p in ("solution.write", "project.read"):
        rbac_service.assign_permission_to_role(db, role.id, p)
    db.add(Membership(tenant_id=t.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code)); db.commit()
    return t


def _solution(db, tenant_id):
    td = Tender(tenant_id=tenant_id, title="T", code="CH-T")
    db.add(td); db.commit()
    s = Solution(tenant_id=tenant_id, tender_id=td.id, name="CH-S")
    db.add(s); db.commit(); db.refresh(s)
    return s


class TestWorkspaceSuccessChain:

    def test_full_chain(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u)
        s = _solution(db, t.id)
        H = {**auth, "X-Tenant-ID": str(t.id)}

        # 1) chapter
        r = c.post(f"/api/solutions/{s.id}/chapters", json={"tenant_id": t.id, "title": "第一章"}, headers=H)
        assert r.status_code == 200, r.text
        ch_id = r.json()["id"]

        # 2) section
        r = c.post(f"/api/chapters/{ch_id}/sections", json={"tenant_id": t.id, "title": "1.1"}, headers=H)
        assert r.status_code == 200, r.text
        sec_id = r.json()["id"]

        # 3) content（ai_draft 允许）
        r = c.post(f"/api/solutions/{s.id}/sections/{sec_id}/content",
                   json={"tenant_id": t.id, "content": "技术方案正文", "content_type": "ai_draft"}, headers=H)
        assert r.status_code == 200, r.text

        # 4) mapping（需要 requirement）
        req = Requirement(tenant_id=t.id, tender_id=s.tender_id, name="要求1",
                          category="technical", requirement_type="must")
        db.add(req); db.commit(); db.refresh(req)
        r = c.post(f"/api/solutions/{s.id}/mappings",
                   json={"tenant_id": t.id, "section_id": sec_id, "requirement_id": req.id}, headers=H)
        assert r.status_code == 200, r.text

        # 5) review（simulated，不调真实 AI）
        r = c.post(f"/api/solutions/{s.id}/review",
                   json={"tenant_id": t.id, "ai": False, "execution_mode": "simulated",
                         "summary": "链路验证"}, headers=H)
        assert r.status_code == 200, r.text
        review_id = r.json().get("id") or r.json().get("review_id")
        assert review_id, r.text

        # 6) simulate（带 review_id）
        r = c.post(f"/api/solutions/{s.id}/simulate",
                   json={"tenant_id": t.id, "review_id": review_id, "execution_mode": "simulated"}, headers=H)
        assert r.status_code == 200, r.text

        # 7) rescore
        r = c.post(f"/api/solutions/{s.id}/rescore",
                   json={"tenant_id": t.id, "review_id": review_id}, headers=H)
        assert r.status_code == 200, r.text

        # 8) process_result（result-ready job）
        job = AIJob(tenant_id=t.id, job_type="external_task", status="SUCCEEDED")
        db.add(job); db.commit(); db.refresh(job)
        job.result_json = json.dumps({"content": "外部执行结果正文，可用于评审。",
                                     "solution_id": s.id}, ensure_ascii=False)
        db.commit()
        r = c.post(f"/api/jobs/{job.id}/process", json={"tenant_id": t.id}, headers=H)
        body = r.json()
        assert body["review_id"] is not None, body
        assert body["simulation_id"] is not None, body
