"""BP-SEC-F2-08 — 开标结果删除授权专项测试（bid.result）。

修复前：任何租户成员（含空权限集）可删除本租户开标记录。
修复后：删除前必须持有 `bid.result`；租户/资源过滤保持不变。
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
from models import (BidOpeningRecord, LegacyUserMembership, Membership, User)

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


def _tenant(db, user=None, code="t1", perms=None):
    t = tenant_service.create_tenant(db, code, f"T{code}")
    org = tenant_service.create_organization(db, t.id, f"o-{code}", "d")
    db.commit()
    if user is not None:
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
        db.commit()
        if perms is not None:
            role = rbac_service.create_role(db, t.id, f"r-{code}", "测试角色")
            for p in perms:
                rbac_service.assign_permission_to_role(db, role.id, p)
            db.add(Membership(tenant_id=t.id, organization_id=org.id,
                              user_id=tu.id, role_code=role.code))
            db.commit()
    return t


def _record(db, tenant_id, project_id=1):
    r = BidOpeningRecord(tenant_id=tenant_id, project_id=project_id,
                         competitor_name="对手A", quote_amount=100.0, is_self=False)
    db.add(r); db.commit(); db.refresh(r)
    return r


def _exists(db, rid):
    return db.query(BidOpeningRecord).filter_by(id=rid).first() is not None


class TestDeleteOpeningRecordAuthorization:

    def test_member_with_empty_permissions_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "o1", perms=set())
        rec = _record(db, t.id)

        r = c.delete(f"/api/projects/{rec.project_id}/opening-records/{rec.id}",
                     headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _exists(db, rec.id)

    def test_member_with_project_write_only_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "o2", perms={"project.write", "project.read"})
        rec = _record(db, t.id)

        r = c.delete(f"/api/projects/{rec.project_id}/opening-records/{rec.id}",
                     headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _exists(db, rec.id)

    def test_non_member_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "o3", perms={"bid.result"})
        t2 = _tenant(db, None, "o4")
        rec = _record(db, t2.id)

        r = c.delete(f"/api/projects/{rec.project_id}/opening-records/{rec.id}",
                     headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _exists(db, rec.id)

    def test_cross_tenant_project_id_rejected(self, client):
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "o5", perms={"bid.result"})
        t2 = _tenant(db, None, "o6")
        rec = _record(db, t2.id, project_id=999)

        r = c.delete(f"/api/projects/{rec.project_id}/opening-records/{rec.id}",
                     headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _exists(db, rec.id)

    def test_cross_tenant_record_id_rejected(self, client):
        """用本租户 project_id 拼他租户 record_id → 记录不属于本租户，拒绝。"""
        c, db, u = client
        auth = _login(c)
        t1 = _tenant(db, u, "o7", perms={"bid.result"})
        t2 = _tenant(db, None, "o8")
        mine = _record(db, t1.id, project_id=77)
        other = _record(db, t2.id, project_id=77)

        r = c.delete(f"/api/projects/77/opening-records/{other.id}",
                     headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code == 404, r.text
        assert _exists(db, other.id) and _exists(db, mine.id)

    def test_member_with_bid_result_can_delete(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "o9", perms={"bid.result"})
        rec = _record(db, t.id)
        rid = rec.id

        r = c.delete(f"/api/projects/{rec.project_id}/opening-records/{rid}",
                     headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert not _exists(db, rid)

    def test_bound_principal_ignores_legacy_admin_role(self, client):
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, u, "o10", perms=set())
        rec = _record(db, t.id)
        u.role = "admin"; db.commit()

        r = c.delete(f"/api/projects/{rec.project_id}/opening-records/{rec.id}",
                     headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 403, r.text
        assert _exists(db, rec.id)

    def test_unbound_legacy_admin_compat(self, client):
        """回归保护：未绑定 legacy admin 沿用既有回退语义。"""
        c, db, u = client
        auth = _login(c)
        t = _tenant(db, None, "o11")
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
        u.role = "admin"; db.commit()
        rec = _record(db, t.id)
        rid = rec.id

        r = c.delete(f"/api/projects/{rec.project_id}/opening-records/{rid}",
                     headers={**auth, "X-Tenant-ID": str(t.id)})
        assert r.status_code == 200, r.text
        assert not _exists(db, rid)
