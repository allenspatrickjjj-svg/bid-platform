"""Phase 34.5 — 报价写切换（quote = 单一 canonical cutover 权威）。

强制覆盖（冻结不变量）：

    legacy cost write after quote cutover → 409   (QUOTE_DUAL_WRITE=0)
    quote dual-write = 0（切后 legacy cost_quotes 零新写）
    quote 域为唯一权威：legacy 成本引用 quote 域（无独立 cost 写开关）
    cross-tenant legacy cost write → 404
    canonical quote write → PASS（切后仍可用）

隔离纪律：内存 SQLite + StaticPool + dependency_overrides，不触碰真实库。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import canonical_cutover as cutover
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    CostQuote, LegacyUserMembership, Membership, Organization, Product, Project,
    Role, Tender, TenantUser, User,
)
import main as app_main

ALL_PERMS = ("quote.read", "quote.write", "quote.review", "quote.lock",
             "quote.snapshot")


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


def _join(db, tenant_id, principal, codes=(), role_code="quote-cutover"):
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
    if codes:
        org = Organization(tenant_id=tenant_id,
                           code=f"org-{tenant_id}-{principal.id}", name="org")
        db.add(org)
        db.commit()
        db.refresh(org)
        role = Role(tenant_id=tenant_id, code=role_code, name=role_code, is_system=False)
        db.add(role)
        db.commit()
        db.refresh(role)
        for code in codes:
            rbac_service.assign_permission_to_role(db, role.id, code)
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=principal.id, role_code=role_code))
    db.commit()


def _project(db, tenant_id, name="项目X"):
    p = Project(tenant_id=tenant_id, name=name)
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _setup(client, db):
    auth = _login(client)
    t = _tenant(db, "t-cutover")
    principal = _principal(db, t.id, "principal-cutover")
    _join(db, t.id, principal, ALL_PERMS)
    tender = Tender(tenant_id=t.id, title="招标X", tenderer="业主", status="analyzing")
    db.add(tender)
    db.commit()
    db.refresh(tender)
    return auth, t, principal, tender


# ----------------------------------------------------------------------

class TestQuoteCutoverDomain:

    def test_quote_is_a_first_class_domain(self):
        assert "quote" in cutover.DOMAINS

    def test_legacy_cost_references_quote_domain(self):
        """D4：legacy 成本引用 quote 域，不存在独立 cost 写开关。"""
        assert cutover.CRUD_ENTITY_DOMAIN.get("cost") == "quote"
        assert "cost" not in cutover.DOMAINS


class TestLegacyCostWriteGate:

    def test_legacy_cost_write_allowed_before_cutover(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _project(db, t.id)
        r = c.put(f"/api/projects/{p.id}/cost",
                  json={"current_quote": 123.0}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text

    def test_legacy_cost_write_409_after_cutover(self, client):
        """QUOTE_DUAL_WRITE=0：切到 canonical 报价写权威后 legacy 成本写 409。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _project(db, t.id)
        cutover.set_enabled(db, t.id, "quote", True, updated_by="tester")
        r = c.put(f"/api/projects/{p.id}/cost",
                  json={"current_quote": 456.0}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text
        assert r.json().get("error_code") == cutover.LEGACY_WRITE_DISABLED

    def test_no_new_legacy_cost_rows_after_cutover(self, client):
        """切后 cost_quotes 零新写（写闸在事务前拦截）。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _project(db, t.id)
        cutover.set_enabled(db, t.id, "quote", True, updated_by="tester")
        before = db.query(CostQuote).filter(CostQuote.tenant_id == t.id).count()
        r = c.put(f"/api/projects/{p.id}/cost",
                  json={"current_quote": 789.0}, headers=_hdr(auth, t.id))
        assert r.status_code == 409
        after = db.query(CostQuote).filter(CostQuote.tenant_id == t.id).count()
        assert after == before

    def test_cutover_is_reversible(self, client):
        """回退 = 开关 OFF，legacy 写恢复（不需要数据修复）。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _project(db, t.id)
        # set_enabled 内部会 commit → ORM 实例过期，先捕获主键再用（避免 Detached/Expired）
        pid = p.id
        cutover.set_enabled(db, t.id, "quote", True, updated_by="tester")
        assert c.put(f"/api/projects/{pid}/cost", json={"current_quote": 1.0},
                     headers=_hdr(auth, t.id)).status_code == 409
        cutover.set_enabled(db, t.id, "quote", False, updated_by="tester")
        r = c.put(f"/api/projects/{pid}/cost", json={"current_quote": 2.0},
                  headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text

    def test_canonical_quote_write_still_works_after_cutover(self, client):
        """canonical 报价写不受影响（单写侧）。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        cutover.set_enabled(db, t.id, "quote", True, updated_by="tester")
        r = c.post(f"/api/pricing/tenders/{tender.id}/quote-versions",
                   json={"tax_mode": "EXCLUSIVE", "items": [
                       {"name": "设备", "quantity": "2", "unit_cost": "10",
                        "pricing_mode": "MANUAL", "unit_bid_price": "15"}]},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "DRAFT"


class TestLegacyCostTenancy:

    def test_cross_tenant_legacy_cost_write_denied(self, client):
        """此前缺失租户守卫：任意写用户可改任意项目成本；现为 404。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        other = _tenant(db, "t-cost-other")
        op = _project(db, other.id, name="他人项目")
        r = c.put(f"/api/projects/{op.id}/cost", json={"current_quote": 1.0},
                  headers=_hdr(auth, t.id))
        assert r.status_code == 404, r.text

    def test_own_tenant_project_cost_visible(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _project(db, t.id)
        prod = Product(tenant_id=t.id, project_id=p.id, name="p1",
                       cost_price=10, bid_price=15, quantity=2)
        db.add(prod)
        db.commit()
        r = c.put(f"/api/projects/{p.id}/cost", json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        # 自动汇总：成本 20 / 报价 30
        body = r.json()
        assert float(body["estimated_cost"]) == 20.0
        assert float(body["current_quote"]) == 30.0
