"""BS-02 — 寻源产品 → SelectionCandidate 桥接。"""
from __future__ import annotations
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, Membership, Organization, Project,
                    Product, ProductSelection, ProductSelectionVersion, Supplier,
                    ProductSupplier, SelectionCandidate, CanonicalProduct,
                    LegacyUserMembership)
from auth import hash_password
from identity_binding import bootstrap_principal
from rbac import create_role, assign_permission_to_role, ensure_system_rbac, \
    revoke_permission_from_role
from routers.sourcing import add_to_selection


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S(); ensure_system_rbac(db)
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t"); db.add(t); db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="manager",
             password_hash=hash_password("x")); db.add(u); db.flush()
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member")); db.commit()
    bootstrap_principal(db, user=u, tenant_id=t.id)
    pr = db.query(TenantUser).filter_by(username=f"legacy:{u.username}").one()
    org = Organization(tenant_id=t.id, code=f"O{uuid.uuid4().hex[:4]}", name="O")
    db.add(org); db.flush()
    role = create_role(db, t.id, f"r{uuid.uuid4().hex[:6]}", "R"); db.commit()
    for perm in ("project.read", "project.write", "selection.write"):
        assign_permission_to_role(db, role.id, perm)
    db.commit()
    db.add(Membership(tenant_id=t.id, organization_id=org.id, user_id=pr.id,
                      role_code=role.code)); db.commit()

    p = Project(tenant_id=t.id, name="P", tenderer="x", description="d"); db.add(p); db.flush()
    prod = Product(tenant_id=t.id, project_id=p.id, name="交换机", brand="H3C",
                   model="S5130"); db.add(prod); db.flush()
    sup = Supplier(tenant_id=t.id, name="S1", status="ACTIVE",
                   created_by="t", created_at="now"); db.add(sup); db.flush()
    db.add(ProductSupplier(tenant_id=t.id, product_id=prod.id, supplier_id=sup.id,
                           created_at="now"))
    sel = ProductSelection(tenant_id=t.id, tender_id=1, name="选型",
                           created_by="t", created_at="now")
    db.add(sel); db.flush()
    ver = ProductSelectionVersion(tenant_id=t.id, product_selection_id=sel.id,
                                  version_no=1, status="DRAFT", created_by="t",
                                  created_at="now")
    db.add(ver); db.commit()
    yield db, t, u, p, prod, sup, ver, role
    db.close(); eng.dispose()


def _call(db, t, u, p, prod, ver, **kw):
    body = {"product_id": prod.id, "selection_version_id": ver.id}
    body.update(kw)
    return add_to_selection(p.id, body, tenant_id=t.id, user=u, db=db)


def test_bridge_creates_candidate_and_is_idempotent(env):
    db, t, u, p, prod, sup, ver, role = env
    first = _call(db, t, u, p, prod, ver, supplier_id=sup.id)
    assert first["idempotent"] is False
    again = _call(db, t, u, p, prod, ver, supplier_id=sup.id)
    assert again["idempotent"] is True
    assert again["candidate_id"] == first["candidate_id"]
    row = db.query(SelectionCandidate).filter_by(id=first["candidate_id"]).one()
    assert row.source == "sourcing" and row.brand == "H3C" and row.model == "S5130"


def test_bridge_reuses_canonical_for_same_model(env):
    db, t, u, p, prod, sup, ver, role = env
    out = _call(db, t, u, p, prod, ver)
    canon = db.query(CanonicalProduct).filter_by(id=out["canonical_product_id"]).one()
    assert canon.brand == "H3C" and canon.model == "S5130"
    assert db.query(CanonicalProduct).count() == 1


def test_bridge_rejects_product_from_other_project(env):
    db, t, u, p, prod, sup, ver, role = env
    other = Project(tenant_id=t.id, name="P2", tenderer="x", description="d")
    db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        add_to_selection(other.id, {"product_id": prod.id,
                                    "selection_version_id": ver.id},
                         tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_bridge_rejects_cross_tenant_product(env):
    db, t, u, p, prod, sup, ver, role = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        add_to_selection(p.id, {"product_id": prod.id, "selection_version_id": ver.id},
                         tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_bridge_rejects_unlinked_supplier(env):
    db, t, u, p, prod, sup, ver, role = env
    s2 = Supplier(tenant_id=t.id, name="S2", status="ACTIVE",
                  created_by="t", created_at="now"); db.add(s2); db.commit()
    with pytest.raises(HTTPException) as ei:
        _call(db, t, u, p, prod, ver, supplier_id=s2.id)
    assert ei.value.status_code == 409


def test_bridge_rejects_inactive_supplier(env):
    db, t, u, p, prod, sup, ver, role = env
    sup.status = "INACTIVE"; db.commit()
    with pytest.raises(HTTPException) as ei:
        _call(db, t, u, p, prod, ver, supplier_id=sup.id)
    assert ei.value.status_code == 409


def test_bridge_rejects_non_draft_version(env):
    db, t, u, p, prod, sup, ver, role = env
    ver.status = "CONFIRMED"; db.commit()
    with pytest.raises(HTTPException) as ei:
        _call(db, t, u, p, prod, ver)
    assert ei.value.status_code == 409


def test_bridge_requires_selection_write(env):
    db, t, u, p, prod, sup, ver, role = env
    revoke_permission_from_role(db, role.id, "selection.write"); db.commit()
    with pytest.raises(HTTPException) as ei:
        _call(db, t, u, p, prod, ver)
    assert ei.value.status_code == 403
