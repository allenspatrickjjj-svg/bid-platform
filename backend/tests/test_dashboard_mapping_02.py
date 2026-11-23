"""MAPPING-02 — Dashboard 仅返回经显式桥关联的评分项。"""
from __future__ import annotations
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (Tenant, User, TenantUser, LegacyUserMembership, Membership,
                    Organization, Project, BizProject, ScoreItem,
                    CanonicalEntityLink)
from auth import hash_password
from identity_binding import bootstrap_principal
from rbac import create_role, assign_permission_to_role, ensure_system_rbac
from routers.projects import project_dashboard


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    ensure_system_rbac(db)      # 预置权限点
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t")
    db.add(t); db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="manager",
             password_hash=hash_password("x"))
    db.add(u); db.flush()
    db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
    db.commit()
    bootstrap_principal(db, user=u, tenant_id=t.id)
    principal = db.query(TenantUser).filter_by(username=f"legacy:{u.username}").one()
    org = Organization(tenant_id=t.id, code=f"O{uuid.uuid4().hex[:4]}", name="O")
    db.add(org); db.flush()
    role = create_role(db, t.id, f"r{uuid.uuid4().hex[:6]}", "R"); db.commit()
    assign_permission_to_role(db, role.id, "project.read"); db.commit()
    db.add(Membership(tenant_id=t.id, organization_id=org.id,
                      user_id=principal.id, role_code=role.code)); db.commit()
    yield db, t, u, principal
    db.close(); eng.dispose()


def _project(db, t, name="P"):
    bp = BizProject(tenant_id=t.id, code=name, name=name); db.add(bp); db.flush()
    lp = Project(tenant_id=t.id, name=f"L-{name}", tenderer="x", description="d")
    db.add(lp); db.flush()
    sc = ScoreItem(tenant_id=t.id, project_id=lp.id, category="技术", name="S",
                   max_score=10, target_score=8, current_score=5, strategy=None, version=0)
    db.add(sc); db.commit()
    return bp, lp, sc


def _link(db, t, lp, bp, voided=False):
    db.add(CanonicalEntityLink(
        tenant_id=t.id, legacy_type="project", legacy_id=lp.id,
        canonical_type="biz_project", canonical_id=bp.id,
        link_source="manual", evidence="test", created_by="test",
        created_at="2026-01-01", voided_at="2026-01-02" if voided else None))
    db.commit()


def test_mapped_project_returns_scores(env):
    db, t, u, _ = env
    bp, lp, sc = _project(db, t)
    _link(db, t, lp, bp)
    res = project_dashboard(bp.id, db=db, user=u)
    assert [s["id"] for s in res["scores"]] == [sc.id]
    assert res["scores"][0]["version"] == 0


def test_unmapped_project_returns_empty(env):
    db, t, u, _ = env
    bp, lp, sc = _project(db, t)
    assert project_dashboard(bp.id, db=db, user=u)["scores"] == []


def test_voided_link_is_ignored(env):
    db, t, u, _ = env
    bp, lp, sc = _project(db, t)
    _link(db, t, lp, bp, voided=True)
    assert project_dashboard(bp.id, db=db, user=u)["scores"] == []


def test_other_tenant_scores_not_returned(env):
    db, t, u, _ = env
    bp, lp, sc = _project(db, t)
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.flush()
    o_bp = BizProject(tenant_id=other.id, code="X", name="X"); db.add(o_bp); db.flush()
    o_lp = Project(tenant_id=other.id, name="OL", tenderer="y", description="d")
    db.add(o_lp); db.flush()
    db.add(ScoreItem(tenant_id=other.id, project_id=o_lp.id, category="技术", name="OS",
                     max_score=1, target_score=1, current_score=0, version=0))
    db.commit()
    # 把别的租户的 legacy 项目挂到本租户的 canonical 上（模拟错误建链尝试）
    _link(db, t, o_lp, bp)
    res = project_dashboard(bp.id, db=db, user=u)
    assert all(s["name"] != "OS" for s in res["scores"])   # 租户过滤生效


def test_scores_expose_strategy_and_version(env):
    db, t, u, _ = env
    bp, lp, sc = _project(db, t)
    _link(db, t, lp, bp)
    sc.strategy = "已应用策略"; sc.version = 3; db.commit()
    row = project_dashboard(bp.id, db=db, user=u)["scores"][0]
    assert row["strategy"] == "已应用策略" and row["version"] == 3
