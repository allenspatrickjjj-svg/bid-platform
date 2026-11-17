"""BP-SEC-POLICY-09（D4）— generate_from_capabilities 的租户与权限闸回归。

修复前：handler 用可选认证 + 客户端 tenant_id 直传；服务层只比"资源租户 == 客户端租户"。
修复后：会话租户解析 + strategy.write + 服务/审计统一使用解析值。
"""
from __future__ import annotations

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
from models import (Enterprise, EnterpriseCapability, LegacyUserMembership, Membership,
                    Strength, Tender, TenderStrategy, User)

PWD = "123456"


@pytest.fixture()
def client():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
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


def _tenant(db, user=None, code="s1", perms=None):
    t = tenant_service.create_tenant(db, code, f"T{code}")
    org = tenant_service.create_organization(db, t.id, f"o-{code}", "d"); db.commit()
    if user is not None:
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id)); db.commit()
        if perms is not None:
            role = rbac_service.create_role(db, t.id, f"r-{code}", "r")
            for p in perms:
                rbac_service.assign_permission_to_role(db, role.id, p)
            db.add(Membership(tenant_id=t.id, organization_id=org.id,
                              user_id=tu.id, role_code=role.code)); db.commit()
    return t


def _strategy(db, tenant_id):
    td = Tender(tenant_id=tenant_id, title="T", code="S-T")
    db.add(td); db.commit()
    st = TenderStrategy(tenant_id=tenant_id, tender_id=td.id, name="策略")
    db.add(st); db.commit(); db.refresh(st)
    return st


def _strengths(db):
    return db.query(Strength).count()


class TestGenerateFromCapabilities:

    def test_empty_permissions_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "g1", perms=set()); st = _strategy(db, t.id)
        before = _strengths(db)
        r = c.post(f"/api/strategies/{st.id}/swot/from-capabilities",
                   json={"tenant_id": t.id}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _strengths(db) == before

    def test_unrelated_permission_403(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "g2", perms={"ai.generate"}); st = _strategy(db, t.id)
        before = _strengths(db)
        r = c.post(f"/api/strategies/{st.id}/swot/from-capabilities",
                   json={"tenant_id": t.id}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _strengths(db) == before

    def test_non_member_404(self, client):
        c, db, u = client
        auth = _login(c); t1 = _tenant(db, u, "g3", perms={"strategy.write"})
        t9 = _tenant(db, None, "g4"); st = _strategy(db, t9.id)
        before = _strengths(db)
        r = c.post(f"/api/strategies/{st.id}/swot/from-capabilities",
                   json={"tenant_id": t9.id}, headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _strengths(db) == before

    def test_forged_tenant_404(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "g5", perms={"strategy.write"}); st = _strategy(db, t.id)
        before = _strengths(db)
        r = c.post(f"/api/strategies/{st.id}/swot/from-capabilities",
                   json={"tenant_id": 999999}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 404, r.text
        assert _strengths(db) == before

    def test_bound_legacy_admin_cannot_bypass(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "g6", perms=set()); st = _strategy(db, t.id)
        u.role = "admin"; db.commit()
        before = _strengths(db)
        r = c.post(f"/api/strategies/{st.id}/swot/from-capabilities",
                   json={"tenant_id": t.id}, headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _strengths(db) == before

    def test_strategy_write_allowed(self, client):
        c, db, u = client
        auth = _login(c); t = _tenant(db, u, "g7", perms={"strategy.write"})
        st = _strategy(db, t.id)
        ent = Enterprise(tenant_id=t.id, code="E1", name="E1"); db.add(ent); db.commit()
        db.add(EnterpriseCapability(tenant_id=t.id, enterprise_id=ent.id,
                                    name="一级资质", evidence_type="human_fact",
                                    verified_by="张三")); db.commit()
        before = _strengths(db)
        r = c.post(f"/api/strategies/{st.id}/swot/from-capabilities",
                   json={"tenant_id": t.id, "enterprise_id": ent.id},
                   headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert _strengths(db) == before + 1
        row = db.query(Strength).filter_by(strategy_id=st.id).first()
        assert row is not None and row.tenant_id == t.id
