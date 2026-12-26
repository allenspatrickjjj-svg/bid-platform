"""REPAIR-40 — AI 任务全链路关联端点测试。

链路必须通过真实外键 JOIN：job.tender_id / biz_project_id 是唯一入口，
不按 ID 相等猜测，也不接受客户端传入项目来扩大范围。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (AIJob, BizProject, DeliveryPackage, Quote, QuoteVersion,
                    Retrospective, Solution, Tender, TenderAnalysis,
                    TenderAnalysisVersion, TenantUser, User)


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _hdr(c, user="admin", pw="123456", tenant=1):
    r = c.post("/api/auth/login", json={"username": user, "password": pw})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": str(tenant)}


def _seed_chain(db, tenant=1, code="R40"):
    proj = BizProject(tenant_id=tenant, name="项目", code=code, status="active")
    db.add(proj); db.commit(); db.refresh(proj)
    tender = Tender(tenant_id=tenant, biz_project_id=proj.id,
                    code=code + "-T", title="招标", status="active")
    db.add(tender); db.commit(); db.refresh(tender)
    job = AIJob(tenant_id=tenant, job_type="tender_analysis", status="completed",
                biz_project_id=proj.id, tender_id=tender.id,
                result_json='{"ok":true}')
    db.add(job); db.commit(); db.refresh(job)

    analysis = TenderAnalysis(tenant_id=tenant, tender_id=tender.id)
    db.add(analysis); db.commit(); db.refresh(analysis)
    version = TenderAnalysisVersion(tenant_id=tenant, tender_analysis_id=analysis.id,
                                    version_no=1, status="CONFIRMED", created_by=1)
    db.add(version); db.commit()

    solution = Solution(tenant_id=tenant, tender_id=tender.id, name="方案")
    db.add(solution); db.commit()
    quote = Quote(tenant_id=tenant, tender_id=tender.id, created_by=1)
    db.add(quote); db.commit(); db.refresh(quote)
    qv = QuoteVersion(tenant_id=tenant, quote_id=quote.id, version_no=1, created_by=1)
    db.add(qv); db.commit()
    pkg = DeliveryPackage(tenant_id=tenant, biz_project_id=proj.id, title="交付包", created_by=1)
    db.add(pkg); db.commit()
    retro = Retrospective(tenant_id=tenant, biz_project_id=proj.id,
                          tender_id=tender.id, outcome="won", status="CONFIRMED")
    db.add(retro); db.commit()
    return proj, tender, job, version, solution, qv, pkg, retro


def test_chain_returns_all_real_links(env):
    c, db = env
    proj, tender, job, ver, solution, qv, pkg, retro = _seed_chain(db)
    r = c.get(f"/api/jobs/{job.id}/chain?tenant_id=1", headers=_hdr(c))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["project"]["id"] == proj.id and d["tender"]["id"] == tender.id
    assert [x["id"] for x in d["analysis_versions"]] == [ver.id]
    assert [x["id"] for x in d["solutions"]] == [solution.id]
    assert [x["id"] for x in d["quote_versions"]] == [qv.id]
    assert [x["id"] for x in d["delivery_packages"]] == [pkg.id]
    assert [x["id"] for x in d["retrospectives"]] == [retro.id]
    assert d["result_available"] is True
    # 重复读取幂等
    assert c.get(f"/api/jobs/{job.id}/chain?tenant_id=1",
                 headers=_hdr(c)).json() == d


def test_chain_without_tender_has_no_guessed_links(env):
    c, db = env
    job = AIJob(tenant_id=1, job_type="analysis.suggest", status="completed")
    db.add(job); db.commit(); db.refresh(job)
    d = c.get(f"/api/jobs/{job.id}/chain?tenant_id=1", headers=_hdr(c)).json()
    assert d["project_id"] is None and d["tender_id"] is None
    for key in ("analysis_versions", "solutions", "quote_versions",
                "delivery_packages", "retrospectives"):
        assert d[key] == []


def test_chain_cross_tenant_denied(env):
    c, db = env
    _, _, job, *_ = _seed_chain(db)
    import tenant as tenant_service
    t2 = tenant_service.create_tenant(db, "r40t2", "租户2")
    outsider = User(username="r40out", name="out", password_hash=hash_password("pw"))
    db.add(outsider); db.commit(); db.refresh(outsider)
    db.query(__import__("models").LegacyUserMembership).filter_by(
        user_id=outsider.id).delete()
    db.commit()
    db.add(__import__("models").LegacyUserMembership(
        user_id=outsider.id, tenant_id=t2.id, role_code="member"))
    db.commit()
    h = _hdr(c, "r40out", "pw", t2.id)
    r = c.get(f"/api/jobs/{job.id}/chain?tenant_id={t2.id}", headers=h)
    assert r.status_code in (403, 404), r.text
