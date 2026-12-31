"""REPAIR-47A-24（D3）—— audit transaction consistency for the D3 domains.

D3 changes the services (selection_service / quote_service / canonical_bridge /
canonical_cutover) so that they only ``flush`` and the endpoint performs the
single commit together with the audit row.  This file proves the property by
fault injection on the real HTTP endpoints (in-memory SQLite, one Session per
request, same fixture discipline as REPAIR-47A-23):

* success → exactly 1 business row + 1 audit row;
* audit failure → HTTP 500, 0 business rows, 0 audit rows (atomic rollback);
* retry after audit failure → still exactly 1 row (no duplicate write).

Covered routers: selection / pricing / canonical / commercial / sourcing.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

import main as app_main
import observability
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    AuditLog, CanonicalCutoverFlag, CanonicalProduct, CommercialTerm,
    LegacyUserMembership, Membership, Organization, Product, Project,
    ProductSelection, ProductSelectionVersion, Quote, QuoteVersion, Role,
    SelectionCandidate, Tender, TenantUser, User,
)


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

    # One Session per request (mirrors production get_db) — a shared Session
    # would turn a failed request's flushed rows into a later commit's payload.
    def _per_request_session():
        s = TmpSession()
        try:
            yield s
        finally:
            s.close()

    app_main.app.dependency_overrides[get_db] = _per_request_session
    with TestClient(app_main.app, raise_server_exceptions=False) as c:
        yield c, TmpSession
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _count(Session, model, **filters):
    s = Session()
    try:
        q = s.query(model)
        for key, value in filters.items():
            q = q.filter(getattr(model, key) == value)
        return q.count()
    finally:
        s.close()


def _login(client):
    r = client.post("/api/auth/login",
                    json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _setup(Session, code, perms):
    db = Session()
    try:
        tenant = tenant_service.create_tenant(db, code, f"租户{code}")
        principal = TenantUser(tenant_id=tenant.id, username=f"u-{code}",
                               name="u", password_hash=hash_password("pw"),
                               status="active")
        db.add(principal)
        db.commit()
        db.refresh(principal)

        admin = db.query(User).filter(User.username == "admin").first()
        membership = (db.query(LegacyUserMembership)
                      .filter(LegacyUserMembership.user_id == admin.id,
                              LegacyUserMembership.tenant_id == tenant.id)
                      .first())
        if membership is None:
            membership = LegacyUserMembership(user_id=admin.id,
                                              tenant_id=tenant.id, role_code="member")
            db.add(membership)
        membership.tenant_user_id = principal.id
        db.commit()

        org = Organization(tenant_id=tenant.id, code=f"org-{tenant.id}", name="org")
        db.add(org)
        db.commit()
        db.refresh(org)
        role = Role(tenant_id=tenant.id, code="r47a24", name="r47a24",
                    is_system=False)
        db.add(role)
        db.commit()
        db.refresh(role)
        for perm in perms:
            rbac_service.assign_permission_to_role(db, role.id, perm)
        db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                          user_id=principal.id, role_code="r47a24"))
        db.commit()

        tender = Tender(tenant_id=tenant.id, title="A24 测试招标")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        return tenant.id, tender.id
    finally:
        db.close()


def _headers(c, tenant_id):
    return {**_login(c), "X-Tenant-ID": str(tenant_id)}


def _boom_audit(monkeypatch):
    def _raise(*_a, **_k):
        raise RuntimeError("audit store unavailable")
    monkeypatch.setattr(observability, "record_audit", _raise)


# ----------------------------------------------------------------------
# §1 allowlist-shaped endpoints (router commit then audit moved to one commit)
# ----------------------------------------------------------------------
SIMPLE_CASES: dict[str, dict] = {
    "selection_ensure": {
        "method": "post",
        "path": "/api/selections",
        "body": lambda ctx: {"tenant_id": ctx["tenant_id"],
                             "tender_id": ctx["tender_id"]},
        "perm": "selection.write",
        "model": ProductSelection,
        "entity_type": "selection",
        "action": "create",
    },
    "pricing_ensure_quote": {
        "method": "post",
        "path": lambda ctx: f"/api/pricing/tenders/{ctx['tender_id']}/quote",
        "body": lambda ctx: {"tenant_id": ctx["tenant_id"]},
        "perm": "quote.write",
        "model": Quote,
        "entity_type": "quote",
        "action": "create",
    },
    "canonical_create_product": {
        "method": "post",
        "path": "/api/canonical/products",
        "body": lambda ctx: {"tenant_id": ctx["tenant_id"], "name": "D3 产品"},
        "perm": "product.write",
        "model": CanonicalProduct,
        "entity_type": "canonical_product",
        "action": "create",
    },
    "canonical_cutover": {
        "method": "put",
        "path": "/api/canonical/cutover/biz_project",
        "body": lambda ctx: {"tenant_id": ctx["tenant_id"], "enabled": True},
        "perm": "bridge.manage",
        "model": CanonicalCutoverFlag,
        "entity_type": "canonical_entity_link",
        "action": "cutover",
    },
    "commercial_upsert_term": {
        "method": "post",
        "path": "/api/commercial/terms",
        "body": lambda ctx: {"tenant_id": ctx["tenant_id"],
                             "tender_id": ctx["tender_id"],
                             "name": "付款条款", "payment": "30%",
                             "delivery": "30 天", "warranty": "1 年"},
        "perm": "commercial.write",
        "model": CommercialTerm,
        "entity_type": "commercial",
        "action": "save",
    },
}


def _call(c, case, ctx, headers):
    path = case["path"]
    if callable(path):
        path = path(ctx)
    fn = getattr(c, case["method"])
    return fn(path, json=case["body"](ctx), headers=headers)


@pytest.mark.parametrize("name", sorted(SIMPLE_CASES))
class TestSimpleEndpointAuditTransaction:
    def _ctx(self, Session, tag, case):
        tenant_id, tender_id = _setup(Session, tag, (case["perm"],))
        return {"tenant_id": tenant_id, "tender_id": tender_id}

    def test_success_single_business_and_audit(self, client, name):
        c, Session = client
        case = SIMPLE_CASES[name]
        ctx = self._ctx(Session, f"d3-{name}-ok", case)
        r = _call(c, case, ctx, _headers(c, ctx["tenant_id"]))
        assert r.status_code == 200, r.text
        assert _count(Session, case["model"]) == 1
        audits = _count(Session, AuditLog, entity_type=case["entity_type"],
                        action=case["action"])
        assert audits == 1, f"success path must write exactly 1 audit, got {audits}"

    def test_audit_failure_rolls_back_business(self, client, name, monkeypatch):
        c, Session = client
        case = SIMPLE_CASES[name]
        ctx = self._ctx(Session, f"d3-{name}-fail", case)
        headers = _headers(c, ctx["tenant_id"])
        _boom_audit(monkeypatch)
        r = _call(c, case, ctx, headers)
        assert r.status_code == 500, f"audit failure must fail, got {r.status_code}: {r.text}"
        assert _count(Session, case["model"]) == 0, (
            "business row committed before audit failure → retry would duplicate")
        assert _count(Session, AuditLog) == 0

    def test_retry_after_audit_failure_single_row(self, client, name, monkeypatch):
        c, Session = client
        case = SIMPLE_CASES[name]
        ctx = self._ctx(Session, f"d3-{name}-retry", case)
        headers = _headers(c, ctx["tenant_id"])
        real_record_audit = observability.record_audit
        _boom_audit(monkeypatch)
        for _ in range(2):
            assert _call(c, case, ctx, headers).status_code == 500
        assert _count(Session, case["model"]) == 0

        monkeypatch.setattr(observability, "record_audit", real_record_audit)
        r = _call(c, case, ctx, headers)
        assert r.status_code == 200, r.text
        assert _count(Session, case["model"]) == 1
        assert _count(Session, AuditLog, entity_type=case["entity_type"],
                      action=case["action"]) == 1


# ----------------------------------------------------------------------
# §2 service-layer commit → flush paths
# ----------------------------------------------------------------------
class TestServiceFlushToEndpointCommit:
    def test_selection_submit_audit_failure_keeps_draft(self, client, monkeypatch):
        c, Session = client
        tenant_id, tender_id = _setup(Session, "d3-sel-submit", ("selection.write",))
        headers = _headers(c, tenant_id)
        r = c.post("/api/selections",
                   json={"tenant_id": tenant_id, "tender_id": tender_id},
                   headers=headers)
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        r = c.post(f"/api/selections/{sid}/versions",
                   json={"tenant_id": tenant_id}, headers=headers)
        assert r.status_code == 200, r.text
        vid = r.json()["id"]

        real_record_audit = observability.record_audit
        _boom_audit(monkeypatch)
        r = c.post(f"/api/selection-versions/{vid}/submit",
                   json={"tenant_id": tenant_id}, headers=headers)
        assert r.status_code == 500, f"expected 500, got {r.status_code}: {r.text}"
        s = Session()
        try:
            assert s.query(ProductSelectionVersion).filter_by(id=vid).one().status == "DRAFT", (
                "service flush + audit failure must roll back the DRAFT→REVIEWING transition")
        finally:
            s.close()
        assert _count(Session, AuditLog, entity_type="selection", action="submit") == 0

        monkeypatch.setattr(observability, "record_audit", real_record_audit)
        r = c.post(f"/api/selection-versions/{vid}/submit",
                   json={"tenant_id": tenant_id}, headers=headers)
        assert r.status_code == 200, r.text
        s = Session()
        try:
            assert s.query(ProductSelectionVersion).filter_by(id=vid).one().status == "REVIEWING"
        finally:
            s.close()
        assert _count(Session, AuditLog, entity_type="selection", action="submit",
                      entity_id=vid) == 1

    def test_pricing_create_version_audit_failure_writes_nothing(self, client, monkeypatch):
        c, Session = client
        tenant_id, tender_id = _setup(Session, "d3-quote-ver", ("quote.write",))
        headers = _headers(c, tenant_id)
        r = c.post(f"/api/pricing/tenders/{tender_id}/quote",
                   json={"tenant_id": tenant_id}, headers=headers)
        assert r.status_code == 200, r.text

        real_record_audit = observability.record_audit
        _boom_audit(monkeypatch)
        r = c.post(f"/api/pricing/tenders/{tender_id}/quote-versions",
                   json={"tenant_id": tenant_id}, headers=headers)
        assert r.status_code == 500, f"expected 500, got {r.status_code}: {r.text}"
        assert _count(Session, QuoteVersion) == 0, (
            "quote_service.create_draft_version must not commit before audit")

        monkeypatch.setattr(observability, "record_audit", real_record_audit)
        r = c.post(f"/api/pricing/tenders/{tender_id}/quote-versions",
                   json={"tenant_id": tenant_id}, headers=headers)
        assert r.status_code == 200, r.text
        assert _count(Session, QuoteVersion) == 1
        assert _count(Session, AuditLog, entity_type="quote_version",
                      action="create") == 1

    def test_sourcing_bridge_audit_failure_rolls_back_candidate_and_canonical(
            self, client, monkeypatch):
        c, Session = client
        tenant_id, tender_id = _setup(Session, "d3-sourcing", ("selection.write",))
        headers = _headers(c, tenant_id)

        db = Session()
        try:
            proj = Project(tenant_id=tenant_id, name="D3 寻源项目")
            db.add(proj)
            db.commit()
            db.refresh(proj)
            prod = Product(tenant_id=tenant_id, project_id=proj.id, name="D3 设备",
                           brand="D3Brand", model="M1")
            db.add(prod)
            db.commit()
            db.refresh(prod)
            project_id, product_id = proj.id, prod.id
        finally:
            db.close()

        r = c.post("/api/selections",
                   json={"tenant_id": tenant_id, "tender_id": tender_id},
                   headers=headers)
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        r = c.post(f"/api/selections/{sid}/versions",
                   json={"tenant_id": tenant_id}, headers=headers)
        assert r.status_code == 200, r.text
        vid = r.json()["id"]

        real_record_audit = observability.record_audit
        _boom_audit(monkeypatch)
        r = c.post(f"/api/sourcing/projects/{project_id}/selection-bridge",
                   json={"product_id": product_id, "selection_version_id": vid},
                   headers=headers)
        assert r.status_code == 500, f"expected 500, got {r.status_code}: {r.text}"
        assert _count(Session, SelectionCandidate) == 0, (
            "sourcing bridge must not commit the candidate before audit")
        assert _count(Session, CanonicalProduct) == 0, (
            "canonical product created by _canonical_for must roll back with the audit")

        monkeypatch.setattr(observability, "record_audit", real_record_audit)
        r = c.post(f"/api/sourcing/projects/{project_id}/selection-bridge",
                   json={"product_id": product_id, "selection_version_id": vid},
                   headers=headers)
        assert r.status_code == 200, r.text
        assert _count(Session, SelectionCandidate) == 1
        assert _count(Session, CanonicalProduct) == 1
        assert _count(Session, AuditLog, entity_type="selection_candidate",
                      action="create") == 1
