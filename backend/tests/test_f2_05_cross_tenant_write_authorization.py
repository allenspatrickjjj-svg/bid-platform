"""BP-SEC-F2-05 — F-06-01 / F-06-02 跨租户写入授权专项测试。

缺陷（BP-SEC-TEST-06 实测）：
  POST /tenants/{tid}/resources     —— 无租户解析，非成员可向任意租户写归属
  POST /tenants/{tid}/capabilities  —— 可选认证 + 不校验 enterprise 归属

修复后契约：
  - 必须是目标租户成员（非成员 404，不泄露存在性）；
  - capability 另需 enterprise_id 属于同一租户；
  - 拒绝时数据库零新增，合法时真实持久化。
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
from models import (Enterprise, EnterpriseCapability, LegacyUserMembership,
                    ResourceOwnership, User)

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


def _tenant(db, user=None, code="t1"):
    t = tenant_service.create_tenant(db, code, f"T{code}")
    tenant_service.create_organization(db, t.id, f"o-{code}", "d")
    db.commit()
    if user is not None:
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
        db.commit()
    return t


def _enterprise(db, tenant_id, code="e1"):
    e = Enterprise(tenant_id=tenant_id, code=code, name=f"E{code}")
    db.add(e); db.commit(); db.refresh(e)
    return e


class TestF0601ResourceAttach:

    def test_non_member_cannot_attach(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "r1")
        t2 = _tenant(db, None, "r2")
        before = db.query(ResourceOwnership).count()

        r = c.post(f"/api/tenants/{t2.id}/resources",
                   json={"resource_type": "project", "resource_id": 770001},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert db.query(ResourceOwnership).count() == before
        assert db.query(ResourceOwnership).filter_by(tenant_id=t2.id).count() == 0

    def test_member_can_attach_to_own_tenant(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "r3")
        before = db.query(ResourceOwnership).count()

        r = c.post(f"/api/tenants/{t1.id}/resources",
                   json={"resource_type": "project", "resource_id": 770002},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 200, r.text
        assert db.query(ResourceOwnership).count() == before + 1
        row = db.query(ResourceOwnership).filter_by(resource_id=770002).first()
        assert row is not None and row.tenant_id == t1.id

    def test_forged_nonexistent_tenant_rejected(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "r4")
        before = db.query(ResourceOwnership).count()

        r = c.post("/api/tenants/999999/resources",
                   json={"resource_type": "project", "resource_id": 770003},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert db.query(ResourceOwnership).count() == before


class TestF0602Capability:

    def test_non_member_cannot_create(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "c1")
        t2 = _tenant(db, None, "c2")
        ent2 = _enterprise(db, t2.id, "e-c2")
        before = db.query(EnterpriseCapability).count()

        r = c.post(f"/api/tenants/{t2.id}/capabilities",
                   json={"enterprise_id": ent2.id, "name": "cap", "verified_by": "x"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert db.query(EnterpriseCapability).count() == before

    def test_cross_tenant_enterprise_id_rejected(self, client):
        """是目标租户成员，但传入**别的租户**的 enterprise_id → 拒绝且零新增。"""
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "c3")
        t2 = _tenant(db, None, "c4")
        ent_other = _enterprise(db, t2.id, "e-other")
        before = db.query(EnterpriseCapability).count()

        r = c.post(f"/api/tenants/{t1.id}/capabilities",
                   json={"enterprise_id": ent_other.id, "name": "cap", "verified_by": "x"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert db.query(EnterpriseCapability).count() == before

    def test_member_can_create_with_own_enterprise(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "c5")
        ent = _enterprise(db, t1.id, "e-c5")
        before = db.query(EnterpriseCapability).count()

        r = c.post(f"/api/tenants/{t1.id}/capabilities",
                   json={"enterprise_id": ent.id, "name": "cap-ok", "verified_by": "张三"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 200, r.text
        assert db.query(EnterpriseCapability).count() == before + 1
        row = db.query(EnterpriseCapability).filter_by(name="cap-ok").first()
        assert row is not None
        assert row.tenant_id == t1.id and row.enterprise_id == ent.id

    def test_missing_enterprise_id_rejected(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "c6")
        before = db.query(EnterpriseCapability).count()

        r = c.post(f"/api/tenants/{t1.id}/capabilities",
                   json={"name": "cap", "verified_by": "x"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code in (400, 422), r.text
        assert db.query(EnterpriseCapability).count() == before
