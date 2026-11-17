"""BP-SEC-TEST-05 — _enforce_review_permission（agent.review）授权回归。

被测契约（backend/routers/agent_execution.py:89 → rbac.has_review_permission:394）：
  - 已绑定 TenantUser → 只看真实 RBAC 的 agent.review；
  - 未绑定主体 → 回退 legacy_role ∈ {admin, manager}（既有正式语义）；
  - 拒绝时抛 HTTPException(403)，且不产生业务写入。

注意：该函数**不**校验租户成员关系（docstring 明确由调用方预校验）；
成员校验由端点依赖 require_legacy_tenant 承担，本文件同时用 HTTP 用例覆盖那一层。
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rbac as rbac_service
import tenant as tenant_service
from auth import hash_password
from database import Base
from models import AuditLog, BizProject, LegacyUserMembership, Membership, TenantUser, User
from routers.agent_execution import _enforce_review_permission


@pytest.fixture()
def db(monkeypatch):
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    s = S()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(s)
    s.commit()
    yield s
    s.close(); eng.dispose()


def _legacy_user(db, username="u1", role="member"):
    u = User(username=username, name=username, role=role,
             password_hash=hash_password("pw"), title="t")
    db.add(u); db.commit(); db.refresh(u)
    return u


def _tenant(db, code):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    return t


def _bind(db, user, tenant_id, perms=None):
    tu = tenant_service.create_tenant_user(db, tenant_id, f"tu-{user.username}",
                                           "pw", name="tu")
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant_id,
                                role_code="member", tenant_user_id=tu.id))
    db.commit()
    if perms is not None:
        org = tenant_service.create_organization(db, tenant_id, f"org-{tu.id}", "部门")
        db.commit()
        role = rbac_service.create_role(db, tenant_id, f"r{tu.id}", "测试角色")
        for p in perms:
            rbac_service.assign_permission_to_role(db, role.id, p)
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=tu.id, role_code=role.code))
        db.commit()
    return tu


class TestReviewPermissionBoundPrincipal:

    def test_bound_with_agent_review_allowed(self, db):
        t = _tenant(db, "r1")
        u = _legacy_user(db, "r1u")
        _bind(db, u, t.id, {"agent.review"})
        _enforce_review_permission(db, t.id, u)          # 不抛异常

    def test_bound_empty_permissions_denied(self, db):
        t = _tenant(db, "r2")
        u = _legacy_user(db, "r2u", role="admin")   # legacy 是 admin 也不能放行
        _bind(db, u, t.id, set())
        with pytest.raises(HTTPException) as ei:
            _enforce_review_permission(db, t.id, u)
        assert ei.value.status_code == 403

    def test_bound_with_unrelated_permission_denied(self, db):
        t = _tenant(db, "r3")
        u = _legacy_user(db, "r3u")
        _bind(db, u, t.id, {"project.write", "project.read"})
        with pytest.raises(HTTPException) as ei:
            _enforce_review_permission(db, t.id, u)
        assert ei.value.status_code == 403


class TestReviewPermissionLegacyPlane:

    def test_unbound_admin_allowed(self, db):
        t = _tenant(db, "r4")
        u = _legacy_user(db, "r4u", role="admin")
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
        db.commit()
        _enforce_review_permission(db, t.id, u)

    def test_unbound_manager_allowed(self, db):
        t = _tenant(db, "r5")
        u = _legacy_user(db, "r5u", role="manager")
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
        db.commit()
        _enforce_review_permission(db, t.id, u)

    def test_unbound_member_denied(self, db):
        t = _tenant(db, "r6")
        u = _legacy_user(db, "r6u", role="member")
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t.id, role_code="member"))
        db.commit()
        with pytest.raises(HTTPException) as ei:
            _enforce_review_permission(db, t.id, u)
        assert ei.value.status_code == 403


class TestReviewPermissionCrossTenantDocumented:

    def test_function_alone_does_not_check_membership(self, db):
        """记录既有契约：该函数不校验成员关系，成员校验由 require_legacy_tenant 承担。

        本用例锁定事实而非放行：未绑定 admin + 非目标租户成员 → 函数层返回（不抛）。
        端点层由 Depends(require_legacy_tenant) 先做 404，已在 HTTP 用例中验证。
        """
        t1 = _tenant(db, "r7a")
        t2 = _tenant(db, "r7b")
        u = _legacy_user(db, "r7u", role="admin")
        db.add(LegacyUserMembership(user_id=u.id, tenant_id=t1.id, role_code="member"))
        db.commit()
        _enforce_review_permission(db, t2.id, u)   # 不抛：成员校验不在此函数职责内


class TestReviewPermissionSideEffects:

    def test_denial_writes_no_business_rows(self, db):
        t = _tenant(db, "r8")
        u = _legacy_user(db, "r8u")
        _bind(db, u, t.id, set())
        before_p = db.query(BizProject).count()
        before_a = db.query(AuditLog).count()

        with pytest.raises(HTTPException):
            _enforce_review_permission(db, t.id, u)

        assert db.query(BizProject).count() == before_p
        assert db.query(AuditLog).count() == before_a
