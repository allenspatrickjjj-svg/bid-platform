"""BS-04 — 项目双平面映射：canonical → legacy 解析。"""
from __future__ import annotations
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, Membership, Organization, Project,
                    BizProject, CanonicalEntityLink, Product, LegacyUserMembership)
from auth import hash_password
from identity_binding import bootstrap_principal
from rbac import create_role, assign_permission_to_role, ensure_system_rbac
from routers.sourcing import create_candidate_product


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
    for perm in ("project.read", "project.write", "sourcing.write"):
        assign_permission_to_role(db, role.id, perm)
    db.commit()
    db.add(Membership(tenant_id=t.id, organization_id=org.id, user_id=pr.id,
                      role_code=role.code)); db.commit()

    legacy = Project(tenant_id=t.id, name="L", tenderer="x", description="d")
    db.add(legacy); db.flush()
    biz = BizProject(tenant_id=t.id, name="C", code=f"C{uuid.uuid4().hex[:4]}")
    db.add(biz); db.commit()
    yield db, t, u, legacy, biz
    db.close(); eng.dispose()


def _link(db, t, legacy, biz, tenant_id=None):
    db.add(CanonicalEntityLink(
        tenant_id=tenant_id or t.id, legacy_type="project", legacy_id=legacy.id,
        canonical_type="biz_project", canonical_id=biz.id,
        link_source="manual", evidence="test", created_by="system",
        created_at="now"))
    db.commit()


def test_canonical_resolves_to_legacy(env):
    db, t, u, legacy, biz = env
    _link(db, t, legacy, biz)
    out = create_candidate_product(biz.id, {"name": "交换机", "brand": "H3C"},
                                   tenant_id=t.id, user=u, db=db)
    row = db.query(Product).filter_by(id=out["id"]).one()
    assert row.project_id == legacy.id          # 落库用 legacy id


def test_unbridged_canonical_rejected(env):
    db, t, u, legacy, biz = env
    with pytest.raises(HTTPException) as ei:
        create_candidate_product(biz.id, {"name": "x"}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    assert ei.value.detail["code"] == "PROJECT_NOT_BRIDGED"


def test_legacy_project_works_without_link(env):
    """纯 legacy id（无同号 canonical）可直接承载产品；同号时要求映射。"""
    db, t, u, legacy, biz = env
    lone = Project(id=7777, tenant_id=t.id, name="L2", tenderer="x", description="d")
    db.add(lone); db.commit()
    out = create_candidate_product(lone.id, {"name": "y"}, tenant_id=t.id, user=u, db=db)
    assert db.query(Product).filter_by(id=out["id"]).one().project_id == lone.id


def test_same_id_requires_explicit_mapping(env):
    """legacy 与 canonical 同号且无映射 → 必须 409，绝不按 id 猜。"""
    db, t, u, legacy, biz = env
    assert legacy.id == biz.id
    with pytest.raises(HTTPException) as ei:
        create_candidate_product(legacy.id, {"name": "z"}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_cross_tenant_canonical_rejected(env):
    db, t, u, legacy, biz = env
    _link(db, t, legacy, biz)
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        create_candidate_product(biz.id, {"name": "x"}, tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_unknown_project_404(env):
    db, t, u, legacy, biz = env
    with pytest.raises(HTTPException) as ei:
        create_candidate_product(999999, {"name": "x"}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 404
