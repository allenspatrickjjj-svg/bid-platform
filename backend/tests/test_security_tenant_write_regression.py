"""BP-SEC-TEST-06 — 租户写入口的跨租户拒绝回归（已验证安全的三条链路）。

覆盖：
  - POST /tenants/{tid}/organizations（require_governor）
  - POST /tenants/{tid}/score-cards（_authorize tender.write + 租户解析）
  - POST /crud/{entity}（require_legacy_write_for_entity 写闸）

不覆盖 POST /tenants/{tid}/resources 与 /capabilities：
  这两个端点在 BP-SEC-TEST-06 中被确认存在跨租户写入缺陷，
  按任务书要求「停止该缺陷对应的进一步写入验证」，仅留存复现证据。

隔离：独立 :memory: SQLite + dependency_overrides。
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
from models import (Enterprise, LegacyUserMembership, Organization, ScoreCard, User)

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


def _member_tenant(db, user, code):
    t = tenant_service.create_tenant(db, code, f"T{code}")
    org = tenant_service.create_organization(db, t.id, f"o-{code}", "d")
    tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name="u")
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                role_code="member", tenant_user_id=tu.id))
    db.commit()
    return t, org, tu


class TestCrossTenantWritesRejected:

    def test_create_org_in_foreign_tenant_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1, _, _ = _member_tenant(db, u, "z1")
        t9 = tenant_service.create_tenant(db, "z9", "TZ")
        db.commit()
        before = db.query(Organization).filter_by(tenant_id=t9.id).count()

        r = c.post(f"/api/tenants/{t9.id}/organizations",
                   json={"code": "oX", "name": "OX", "actor_password": PWD},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code in (403, 404), r.text
        assert db.query(Organization).filter_by(tenant_id=t9.id).count() == before

    def test_score_card_in_foreign_tenant_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1, _, _ = _member_tenant(db, u, "z2")
        t9 = tenant_service.create_tenant(db, "z9b", "TZ9")
        db.commit()
        before = db.query(ScoreCard).count()

        r = c.post(f"/api/tenants/{t9.id}/score-cards", json={"name": "sc"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code in (403, 404), r.text
        assert db.query(ScoreCard).count() == before

    def test_crud_create_in_foreign_tenant_denied(self, client):
        c, db, u = client
        auth = _login(c)
        t1, _, _ = _member_tenant(db, u, "z3")
        t9 = tenant_service.create_tenant(db, "z9c", "TZ9c")
        db.commit()
        before = db.query(Enterprise).count()

        r = c.post("/api/crud/enterprises",
                   json={"tenant_id": t9.id, "code": "cx", "name": "CX"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code in (403, 400, 409), r.text
        assert db.query(Enterprise).count() == before

    def test_crud_create_in_own_tenant_still_gated(self, client):
        """自有租户下，普通 legacy member 仍被写闸拒绝（不因是成员而放行）。"""
        c, db, u = client
        auth = _login(c)
        t1, _, _ = _member_tenant(db, u, "z4")
        before = db.query(Enterprise).count()

        r = c.post("/api/crud/enterprises",
                   json={"tenant_id": t1.id, "code": "cy", "name": "CY"},
                   headers={**auth, "X-Tenant-ID": str(t1.id)})
        assert r.status_code in (403, 400, 409), r.text
        assert db.query(Enterprise).count() == before
