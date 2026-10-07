"""Phase 37 — Commercial Terms 安全/生命周期矩阵。

强制覆盖（R1 §9–§20 完整 LIVE 业务流不变量）：

    37.1  tenant 隔离         cross-tenant commercial term → DENY (404)
    37.1  forged actor       无 commercial.* 权限 → DENY (403)；client 声明的 actor 被忽略
    37.2  lifecycle          save(DRAFT) → submit(SUBMITTED) → approve(APPROVED)
    37.2  approved immutable APPROVED 后任何内容变更 DENIED (409)
    37.3  server approver    approved_by 由服务端身份派生（AI 不得直接批准），请求体 actor 被忽略
    37.3  digest             条款内容摘要存在且 APPROVED 后不可变

隔离纪律：内存 SQLite + StaticPool + dependency_overrides，不触碰真实库。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (
    LegacyUserMembership, Membership, Organization, Role, Tender, TenantUser, User,
)
import main as app_main

ALL_PERMS = ("commercial.read", "commercial.write")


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
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _hdr(auth, tenant_id):
    return {**auth, "X-Tenant-ID": str(tenant_id)}


def _tenant(db, code):
    import tenant as tenant_service
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _principal(db, tenant_id, username):
    row = TenantUser(tenant_id=tenant_id, username=username, name=username,
                     password_hash=hash_password("pw"), status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _admin(db):
    return db.query(User).filter(User.username == "admin").first()


def _join(db, tenant_id, principal, codes=()):
    admin = _admin(db)
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id,
                          LegacyUserMembership.tenant_id == tenant_id)
                  .first())
    if membership is None:
        membership = LegacyUserMembership(user_id=admin.id, tenant_id=tenant_id,
                                          role_code="member")
        db.add(membership)
    membership.tenant_user_id = principal.id
    db.commit()
    role_code = "commercial-ops"
    org = Organization(tenant_id=tenant_id,
                       code=f"org-{tenant_id}-{principal.id}", name="org")
    db.add(org)
    db.commit()
    db.refresh(org)
    role = Role(tenant_id=tenant_id, code=role_code, name=role_code,
                is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in codes:
        rbac_service.assign_permission_to_role(db, role.id, code)
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=principal.id, role_code=role_code))
    db.commit()


def _tender(db, tenant_id, title="招标X"):
    t = Tender(tenant_id=tenant_id, title=title, tenderer="业主", status="analyzing")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _setup(client, db, codes=ALL_PERMS):
    auth = _login(client)
    t = _tenant(db, "t-com")
    principal = _principal(db, t.id, "principal-com")
    _join(db, t.id, principal, codes)
    tender = _tender(db, t.id)
    return auth, t, principal, tender


def _save(client, auth, tenant, tender, **fields):
    body = {"tenant_id": tenant.id, "tender_id": tender.id, **fields}
    r = client.post("/api/commercial/terms", json=body,
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _get(client, auth, tenant, tender):
    r = client.get("/api/commercial/terms",
                   params={"tenant_id": tenant.id, "tender_id": tender.id},
                   headers=_hdr(auth, tenant.id))
    return r


def _submit(client, auth, tenant, term_id):
    r = client.post(f"/api/commercial/terms/{term_id}/submit",
                    params={"tenant_id": tenant.id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _approve(client, auth, tenant, term_id):
    r = client.post(f"/api/commercial/terms/{term_id}/approve",
                    params={"tenant_id": tenant.id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


# ----------------------------------------------------------------------
# 37.1 — tenant 隔离 + forged actor
# ----------------------------------------------------------------------

class TestTenantIsolationAndAuth:

    def test_cross_tenant_term_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        _save(c, auth, t, tender)
        # 第二租户主体请求第一租户资源 → 404（不泄露存在性）
        t2 = _tenant(db, "t-com2")
        p2 = _principal(db, t2.id, "principal-com2")
        _join(db, t2.id, p2, ALL_PERMS)
        r = _get(c, auth, t2, tender)
        assert r.status_code == 404, r.text

    def test_forged_actor_lacking_write_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db, codes=("commercial.read",))
        # 只有 read，尝试写 → 403
        r = c.post("/api/commercial/terms",
                   json={"tenant_id": t.id, "tender_id": tender.id,
                         "payment": "x"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text

    def test_forged_actor_lacking_read_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db, codes=("commercial.write",))
        # 只有 write，无 read → 读 404 之前先 403
        r = _get(c, auth, t, tender)
        assert r.status_code == 403, r.text


# ----------------------------------------------------------------------
# 37.2 — lifecycle + approved immutability
# ----------------------------------------------------------------------

class TestLifecycle:

    def test_save_submit_approve_happy_path(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        term = _save(c, auth, t, tender, payment="预付30%",
                     delivery="30天", warranty="2年", risk="无", note="标准")
        assert term["status"] == "DRAFT"
        assert term["created_by"] == "admin"
        assert term["digest"] is not None
        tid = term["id"]
        sub = _submit(c, auth, t, tid)
        assert sub["status"] == "SUBMITTED"
        ap = _approve(c, auth, t, tid)
        assert ap["status"] == "APPROVED"
        assert ap["approved_by"] == "admin"
        assert ap["approved_at"] is not None

    def test_approve_requires_submitted(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        term = _save(c, auth, t, tender)
        # DRAFT 直接批准 → 409（须先提交）
        r = c.post(f"/api/commercial/terms/{term['id']}/approve",
                   params={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text

    def test_approved_mutation_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        term = _save(c, auth, t, tender)
        _submit(c, auth, t, term["id"])
        _approve(c, auth, t, term["id"])
        # APPROVED 后再次保存 → 409
        r = c.post("/api/commercial/terms",
                   json={"tenant_id": t.id, "tender_id": tender.id,
                         "payment": "变更后付款"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text

    def test_double_submit_idempotent(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        term = _save(c, auth, t, tender)
        _submit(c, auth, t, term["id"])
        again = _submit(c, auth, t, term["id"])
        assert again["status"] == "SUBMITTED"


# ----------------------------------------------------------------------
# 37.3 — server-derived approver + client actor ignored + digest
# ----------------------------------------------------------------------

class TestServerAuthority:

    def test_approved_by_server_derived_not_request_body(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        term = _save(c, auth, t, tender)
        _submit(c, auth, t, term["id"])
        # 即便请求体携带伪造 approved_by，也必须被服务端身份覆盖
        r = c.post(f"/api/commercial/terms/{term['id']}/approve",
                   params={"tenant_id": t.id},
                   json={"approved_by": "ATTACKER"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["approved_by"] == "admin"

    def test_digest_present_and_reproducible(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        term = _save(c, auth, t, tender, payment="预付30%", delivery="30天")
        assert term["digest"] is not None
        # 相同内容保存 → digest 一致（可复算）
        again = _save(c, auth, t, tender, payment="预付30%", delivery="30天")
        assert again["digest"] == term["digest"]
        # 改动内容 → digest 变化
        changed = _save(c, auth, t, tender, payment="预付50%", delivery="30天")
        assert changed["digest"] != term["digest"]
