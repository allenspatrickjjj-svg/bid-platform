"""V1.0-13 — AI 任务（Job）REST API 测试。

覆盖：列出租户 Job（状态/类型过滤）、Job 详情、结果（Recommendation）读取；
跨租户 404；未登录 401。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import tenant as tenant_service
import job as job_service
import main as app_main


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
    # BP-SEC-POLICY-12：读端点现要求调用方是目标租户成员（未绑定主体走既有回退）。
    from models import LegacyUserMembership, User
    _admin = db.query(User).filter_by(username="admin").first()
    if _admin is not None and not db.query(LegacyUserMembership).filter_by(
            user_id=_admin.id, tenant_id=t.id).first():
        db.add(LegacyUserMembership(user_id=_admin.id, tenant_id=t.id, role_code="member"))
        db.commit()
    return t


class TestJobApi:

    def test_list_get_result(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        job = job_service.create_job(db, t.id, "external_task",
                                     input_data={"solution_id": 1})
        job_service.transition_job(db, job.id, "running")
        job_service.transition_job(db, job.id, "awaiting_review")
        job_service.set_job_result(db, job.id, {"content": "AI 推荐正文"})

        r = c.get(f"/api/tenants/{t.id}/jobs", headers=auth)
        assert r.status_code == 200, r.text
        assert len(r.json()) == 1
        assert r.json()[0]["status"] == "awaiting_review"
        assert r.json()[0]["result"] == {"content": "AI 推荐正文"}

        # 按状态过滤
        r = c.get(f"/api/tenants/{t.id}/jobs?status=awaiting_review", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1
        r = c.get(f"/api/tenants/{t.id}/jobs?status=completed", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 0

        # 详情 + 结果
        r = c.get(f"/api/jobs/{job.id}?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and r.json()["id"] == job.id
        r = c.get(f"/api/jobs/{job.id}/result?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200
        assert r.json()["result"]["content"] == "AI 推荐正文"

    def test_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "ja")
        t2 = _make_tenant(db, "jb")
        job = job_service.create_job(db, t1.id, "external_task")
        r = c.get(f"/api/jobs/{job.id}?tenant_id={t2.id}", headers=auth)
        assert r.status_code == 404

    def test_unauth_401(self, client):
        c, db = client
        t = _make_tenant(db)
        assert c.get(f"/api/tenants/{t.id}/jobs").status_code == 401