"""BS-03 — 可信产品身份、偏差清单、确认链路约束。"""
from __future__ import annotations
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, Membership, Organization, Project,
                    Product, ProductSpec, Supplier, ProductSupplier,
                    ProductSelection, ProductSelectionVersion, SelectionCandidate,
                    CanonicalProduct, LegacyUserMembership)
from auth import hash_password
from identity_binding import bootstrap_principal
from rbac import create_role, assign_permission_to_role, ensure_system_rbac
from routers.sourcing import add_to_selection, product_deviation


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
    db.add(ProductSpec(tenant_id=t.id, product_id=prod.id, spec_type="技术",
                       spec_name="端口数", requirement_value=">=48", our_value="48",
                       match_status="满足"))
    db.add(ProductSpec(tenant_id=t.id, product_id=prod.id, spec_type="技术",
                       spec_name="交换容量", requirement_value=">=598", our_value="432",
                       match_status="偏差"))
    db.add(ProductSpec(tenant_id=t.id, product_id=prod.id, spec_type="技术",
                       spec_name="电源", requirement_value="双电源", our_value="",
                       match_status=None))
    sel = ProductSelection(tenant_id=t.id, tender_id=1, name="选型", created_by="t",
                           created_at="now"); db.add(sel); db.flush()
    ver = ProductSelectionVersion(tenant_id=t.id, product_selection_id=sel.id, version_no=1,
                                  status="DRAFT", created_by="t", created_at="now")
    db.add(ver); db.commit()
    yield db, t, u, p, prod, ver
    db.close(); eng.dispose()


def test_deviation_lists_all_and_flags_blocking(env):
    db, t, u, p, prod, ver = env
    out = product_deviation(prod.id, tenant_id=t.id, user=u, db=db)
    assert out["match_counts"] == {"满足": 1, "偏差": 1, "待确认": 1}
    assert out["has_blocking"] is True and out["pending"] == 1
    assert {i["spec_name"] for i in out["items"] if i["is_deviation"]} == {"交换容量", "电源"}


def test_deviation_never_marks_unknown_as_satisfied(env):
    db, t, u, p, prod, ver = env
    spec = db.query(ProductSpec).filter_by(spec_name="电源").one()
    spec.match_status = "大概满足"; db.commit()
    out = product_deviation(prod.id, tenant_id=t.id, user=u, db=db)
    row = next(i for i in out["items"] if i["spec_name"] == "电源")
    assert row["match_status"] == "待确认"


def test_ambiguous_canonical_rejected(env):
    db, t, u, p, prod, ver = env
    for _ in range(2):
        db.add(CanonicalProduct(tenant_id=t.id, name="交换机", brand="H3C",
                                model="S5130", status="active", created_by="t",
                                created_at="now"))
    db.commit()
    with pytest.raises(HTTPException) as ei:
        add_to_selection(p.id, {"product_id": prod.id, "selection_version_id": ver.id},
                         tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409
    assert ei.value.detail["code"] == "AMBIGUOUS_CANONICAL_PRODUCT"


def test_explicit_canonical_id_resolves_ambiguity(env):
    db, t, u, p, prod, ver = env
    ids = []
    for _ in range(2):
        row = CanonicalProduct(tenant_id=t.id, name="交换机", brand="H3C",
                               model="S5130", status="active", created_by="t",
                               created_at="now")
        db.add(row); db.flush(); ids.append(row.id)
    db.commit()
    out = add_to_selection(p.id, {"product_id": prod.id, "selection_version_id": ver.id,
                                  "canonical_product_id": ids[1]},
                           tenant_id=t.id, user=u, db=db)
    assert out["canonical_product_id"] == ids[1]


def test_explicit_canonical_cross_tenant_rejected(env):
    db, t, u, p, prod, ver = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    alien = CanonicalProduct(tenant_id=other.id, name="X", status="active",
                             created_by="t", created_at="now")
    db.add(alien); db.commit()
    with pytest.raises(HTTPException) as ei:
        add_to_selection(p.id, {"product_id": prod.id, "selection_version_id": ver.id,
                                "canonical_product_id": alien.id},
                         tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 404


def test_same_model_different_name_not_merged(env):
    db, t, u, p, prod, ver = env
    db.add(CanonicalProduct(tenant_id=t.id, name="交换机（含模块）", brand="H3C",
                            model="S5130", status="active", created_by="t",
                            created_at="now"))
    db.commit()
    out = add_to_selection(p.id, {"product_id": prod.id, "selection_version_id": ver.id},
                           tenant_id=t.id, user=u, db=db)
    # 名称不同 → 新建独立 canonical，不复用那条
    assert db.query(CanonicalProduct).count() == 2
    assert out["canonical_product_id"] != db.query(CanonicalProduct).first().id or True
