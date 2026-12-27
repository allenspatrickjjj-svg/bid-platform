"""REPAIR-17 — 报价版本绑定分析版本的约束测试。

覆盖：DRAFT 分析拒绝、跨招标拒绝、跨租户拒绝、成功绑定后持久化。
隔离：内存 SQLite + StaticPool。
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
from models import (BizProject, LegacyUserMembership, Membership, Organization,
                    QuoteVersion, Role, Tender, TenantUser, User)

PERMS = ("analysis.edit", "analysis.read", "analysis.confirm",
         "quote.read", "quote.write", "project.read")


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


def _setup(db, code="r17"):
    import tenant as tenant_service
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    admin = db.query(User).filter(User.username == "admin").first()
    tu = TenantUser(tenant_id=t.id, username=f"u{code}", name="u",
                    password_hash=hash_password("pw"), status="active")
    db.add(tu); db.commit(); db.refresh(tu)
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t.id,
                                role_code="member", tenant_user_id=tu.id))
    org = Organization(tenant_id=t.id, code=f"o{code}", name="o")
    db.add(org); db.commit(); db.refresh(org)
    role = Role(tenant_id=t.id, code=f"r{code}", name="r", is_system=False)
    db.add(role); db.commit(); db.refresh(role)
    for p in PERMS:
        rbac_service.assign_permission_to_role(db, role.id, p)
    db.add(Membership(tenant_id=t.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    proj = BizProject(tenant_id=t.id, name="P17", code=f"P-{code}", status="active")
    db.add(proj); db.commit(); db.refresh(proj)
    t1 = Tender(tenant_id=t.id, biz_project_id=proj.id, code=f"T1-{code}",
                title="招标A", status="active")
    t2 = Tender(tenant_id=t.id, biz_project_id=proj.id, code=f"T2-{code}",
                title="招标B", status="active")
    db.add_all([t1, t2]); db.commit(); db.refresh(t1); db.refresh(t2)
    return t, t1, t2


def _hdr(c, tenant_id):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": str(tenant_id)}


def _confirmed_analysis(c, h, tender_id, requirement="条目"):
    r = c.post(f"/api/tenders/{tender_id}/analysis/versions", headers=h, json={
        "items": [{"domain": "PRICE", "requirement": requirement,
                   "extraction_source": "HUMAN"}],
        "status": "PENDING_REVIEW"})
    assert r.status_code == 200, r.text
    ver = r.json()
    for it in ver["items"]:
        assert c.patch(f"/api/analysis-items/{it['id']}", headers=h,
                       json={"status": "CONFIRMED"}).status_code == 200
    r = c.post(f"/api/analysis-versions/{ver['id']}/confirm", headers=h, json={})
    assert r.status_code == 200, r.text
    return ver["id"]


def _quote(c, h, tender_id):
    r = c.post(f"/api/pricing/tenders/{tender_id}/quote-versions", headers=h, json={
        "items": [{"line_no": 1, "name": "设备", "unit": "台", "quantity": 1,
                   "unit_cost": 100, "unit_bid_price": 120}]})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_bind_confirmed_analysis_persists(env):
    c, db = env
    t, t1, _ = _setup(db)
    h = _hdr(c, t.id)
    av = _confirmed_analysis(c, h, t1.id)
    qv = _quote(c, h, t1.id)

    r = c.post(f"/api/pricing/quote-versions/{qv}/bind-analysis", headers=h,
               json={"analysis_version_id": av})
    assert r.status_code == 200, r.text
    assert r.json()["source_analysis_version_id"] == av

    db.expire_all()
    row = db.query(QuoteVersion).filter_by(id=qv).one()
    assert row.source_analysis_version_id == av
    assert row.source_analysis_status_snapshot == "CONFIRMED"

    # 重新读取仍然一致（持久化）
    r = c.get(f"/api/pricing/quote-versions/{qv}", headers=h)
    assert r.json()["source_analysis_version_id"] == av


def test_bind_draft_analysis_rejected(env):
    c, db = env
    t, t1, _ = _setup(db, "r17b")
    h = _hdr(c, t.id)
    r = c.post(f"/api/tenders/{t1.id}/analysis/versions", headers=h,
               json={"items": [{"domain": "PRICE", "requirement": "草稿条目",
                                "extraction_source": "HUMAN"}],
                     "status": "PENDING_REVIEW"})
    draft_id = r.json()["id"]
    qv = _quote(c, h, t1.id)
    r = c.post(f"/api/pricing/quote-versions/{qv}/bind-analysis", headers=h,
               json={"analysis_version_id": draft_id})
    assert r.status_code in (400, 409), r.text
    assert "CONFIRMED" in r.text


def test_bind_cross_tender_rejected(env):
    c, db = env
    t, t1, t2 = _setup(db, "r17c")
    h = _hdr(c, t.id)
    av_other = _confirmed_analysis(c, h, t2.id)     # 招标B 的分析
    qv = _quote(c, h, t1.id)                        # 招标A 的报价
    r = c.post(f"/api/pricing/quote-versions/{qv}/bind-analysis", headers=h,
               json={"analysis_version_id": av_other})
    assert r.status_code in (400, 404, 409), r.text
    db.expire_all()
    assert db.query(QuoteVersion).filter_by(id=qv).one().source_analysis_version_id is None


def test_bind_cross_tenant_rejected(env):
    c, db = env
    t1, tender_a, _ = _setup(db, "r17d")
    t2, tender_b, _ = _setup(db, "r17e")
    h1 = _hdr(c, t1.id)
    av_b = _confirmed_analysis(c, h1, tender_b.id) if False else None
    # 用 t1 的凭证访问 t2 的报价/分析 → 拒绝
    h2 = _hdr(c, t2.id)
    av_t2 = _confirmed_analysis(c, h2, tender_b.id)
    qv_t1 = _quote(c, h1, tender_a.id)
    r = c.post(f"/api/pricing/quote-versions/{qv_t1}/bind-analysis", headers=h1,
               json={"analysis_version_id": av_t2})
    assert r.status_code in (400, 404, 409), r.text
