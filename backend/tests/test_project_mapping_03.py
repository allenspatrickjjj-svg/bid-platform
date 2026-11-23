"""MAPPING-03 — 项目映射管理 API（候选/建链/冲突/撤销/隔离）。"""
from __future__ import annotations
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, LegacyUserMembership, Membership,
                    Organization, Project, BizProject, ScoreItem, CanonicalEntityLink)
from auth import hash_password
from identity_binding import bootstrap_principal
from rbac import create_role, assign_permission_to_role, ensure_system_rbac
from routers.project_mapping import candidates, create as create_ep, links as links_ep, void as void_ep
from routers.projects import project_dashboard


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
    org = Organization(tenant_id=t.id, code=f"O{uuid.uuid4().hex[:4]}", name="O"); db.add(org); db.flush()
    role = create_role(db, t.id, f"r{uuid.uuid4().hex[:6]}", "R"); db.commit()
    for perm in ("project.read", "bridge.manage"):
        assign_permission_to_role(db, role.id, perm)
    db.commit()
    db.add(Membership(tenant_id=t.id, organization_id=org.id, user_id=pr.id, role_code=role.code)); db.commit()
    yield db, t, u, role
    db.close(); eng.dispose()


def _pair(db, t, name="P"):
    bp = BizProject(tenant_id=t.id, code=name, name=name); db.add(bp); db.flush()
    lp = Project(tenant_id=t.id, name=f"L-{name}", tenderer="x", description="d")
    db.add(lp); db.flush()
    sc = ScoreItem(tenant_id=t.id, project_id=lp.id, category="技术", name="S",
                   max_score=10, target_score=8, current_score=5, version=0)
    db.add(sc); db.commit()
    return bp, lp, sc


def test_candidates_list_unlinked(env):
    db, t, u, _ = env
    bp, lp, _ = _pair(db, t)
    res = candidates(tenant_id=t.id, user=u, db=db)
    assert res["canonical"][0]["linked_legacy_id"] is None
    assert res["legacy"][0]["score_items"] == 1


def test_create_link_and_dashboard_visible(env):
    db, t, u, _ = env
    bp, lp, sc = _pair(db, t)
    out = create_ep({"canonical_id": bp.id, "legacy_id": lp.id, "evidence": "人工核对"}, tenant_id=t.id, user=u, db=db)
    assert out["canonical_id"] == bp.id
    assert [s["id"] for s in project_dashboard(bp.id, db=db, user=u)["scores"]] == [sc.id]


def test_missing_evidence_rejected(env):
    db, t, u, _ = env
    bp, lp, _ = _pair(db, t)
    with pytest.raises(HTTPException) as ei:
        create_ep({"canonical_id": bp.id, "legacy_id": lp.id}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 400


def test_cross_tenant_link_rejected(env):
    db, t, u, _ = env
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.flush()
    o_lp = Project(tenant_id=other.id, name="OL", tenderer="y", description="d"); db.add(o_lp); db.flush()
    bp, _, _ = _pair(db, t)
    with pytest.raises(HTTPException) as ei:
        create_ep({"canonical_id": bp.id, "legacy_id": o_lp.id, "evidence": "x"}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code in (403, 409)


def test_duplicate_link_conflict(env):
    db, t, u, _ = env
    bp, lp, _ = _pair(db, t)
    create_ep({"canonical_id": bp.id, "legacy_id": lp.id, "evidence": "e1"}, tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        create_ep({"canonical_id": bp.id, "legacy_id": lp.id, "evidence": "e2"}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_without_bridge_manage_forbidden(env):
    db, t, u, role = env
    from rbac import revoke_permission_from_role
    bp, lp, _ = _pair(db, t)
    revoke_permission_from_role(db, role.id, "bridge.manage"); db.commit()
    with pytest.raises(HTTPException) as ei:
        create_ep({"canonical_id": bp.id, "legacy_id": lp.id, "evidence": "x"}, tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 403


def test_void_link_hides_scores(env):
    db, t, u, _ = env
    bp, lp, _ = _pair(db, t)
    out = create_ep({"canonical_id": bp.id, "legacy_id": lp.id, "evidence": "e"}, tenant_id=t.id, user=u, db=db)
    assert project_dashboard(bp.id, db=db, user=u)["scores"]
    void_ep(out["id"], {"reason": "错绑"}, tenant_id=t.id, user=u, db=db)
    db.expire_all()
    assert project_dashboard(bp.id, db=db, user=u)["scores"] == []
    row = db.query(CanonicalEntityLink).filter_by(id=out["id"]).one()
    assert row.voided_at is not None            # 软失效，行保留


def test_links_listing_shows_source_and_creator(env):
    db, t, u, _ = env
    bp, lp, _ = _pair(db, t)
    create_ep({"canonical_id": bp.id, "legacy_id": lp.id, "evidence": "核对无误"}, tenant_id=t.id, user=u, db=db)
    rows = links_ep(tenant_id=t.id, user=u, db=db)["links"]
    assert rows and rows[0]["link_source"] == "manual"
