"""REPAIR-16 — 分析条目评审 → 版本确认 链路测试。

验证：PENDING_REVIEW 条目必须先逐条评审（CONFIRMED/REJECTED），
否则版本确认 409；评审完成后确认 200。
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
                    Role, Tender, TenantUser, User)

PERMS = ("analysis.edit", "analysis.read", "analysis.confirm", "project.read")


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


def _setup(db):
    import tenant as tenant_service
    t = tenant_service.create_tenant(db, "r16", "租户r16")
    admin = db.query(User).filter(User.username == "admin").first()
    tu = TenantUser(tenant_id=t.id, username="u16", name="u",
                    password_hash=hash_password("pw"), status="active")
    db.add(tu); db.commit(); db.refresh(tu)
    lum = LegacyUserMembership(user_id=admin.id, tenant_id=t.id,
                               role_code="member", tenant_user_id=tu.id)
    db.add(lum)
    org = Organization(tenant_id=t.id, code="o16", name="o")
    db.add(org); db.commit(); db.refresh(org)
    role = Role(tenant_id=t.id, code="r16", name="r", is_system=False)
    db.add(role); db.commit(); db.refresh(role)
    for p in PERMS:
        rbac_service.assign_permission_to_role(db, role.id, p)
    db.add(Membership(tenant_id=t.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    proj = BizProject(tenant_id=t.id, name="P16", code="R16-P", status="active")
    db.add(proj); db.commit(); db.refresh(proj)
    tender = Tender(tenant_id=t.id, biz_project_id=proj.id,
                    code="R16-T", title="R16 招标", status="active")
    db.add(tender); db.commit(); db.refresh(tender)
    return t, tender


def _hdr(c, tenant_id):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": str(tenant_id)}


def test_review_items_then_confirm(env):
    c, db = env
    t, tender = _setup(db)
    h = _hdr(c, t.id)

    r = c.post(f"/api/tenders/{tender.id}/analysis/versions", headers=h, json={
        "items": [
            {"domain": "TECHNICAL", "requirement": "支持堆叠", "extraction_source": "HUMAN"},
            {"domain": "BUSINESS", "requirement": "三年业绩", "extraction_source": "HUMAN"}],
        "status": "PENDING_REVIEW"})
    assert r.status_code == 200, r.text
    ver = r.json()
    ids = [it["id"] for it in ver["items"]]
    assert len(ids) == 2

    # 未评审 → 确认必须 409
    r = c.post(f"/api/analysis-versions/{ver['id']}/confirm", headers=h, json={})
    assert r.status_code == 409, r.text
    assert "PENDING_REVIEW" in r.text

    # 逐条评审通过
    for iid in ids:
        r = c.patch(f"/api/analysis-items/{iid}", headers=h, json={"status": "CONFIRMED"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "CONFIRMED"

    # 评审完成 → 确认 200
    r = c.post(f"/api/analysis-versions/{ver['id']}/confirm", headers=h, json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CONFIRMED"


def test_rejected_item_also_unblocks(env):
    c, db = env
    t, tender = _setup(db)
    h = _hdr(c, t.id)
    r = c.post(f"/api/tenders/{tender.id}/analysis/versions", headers=h, json={
        "items": [{"domain": "TECHNICAL", "requirement": "条目A", "extraction_source": "HUMAN"}],
        "status": "PENDING_REVIEW"})
    ver = r.json()
    iid = ver["items"][0]["id"]
    assert c.patch(f"/api/analysis-items/{iid}", headers=h,
                   json={"status": "REJECTED"}).status_code == 200
    r = c.post(f"/api/analysis-versions/{ver['id']}/confirm", headers=h, json={})
    assert r.status_code == 200, r.text
