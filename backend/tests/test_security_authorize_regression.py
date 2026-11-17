"""BP-SEC-TEST-05 — ProposalGenerationOrchestrator._authorize 授权契约回归。

被测契约（backend/proposal_generation_orchestrator.py:168）：
  - 已绑定主体（principal_id 非空）→ 只按真实 RBAC 判定 has_permission；
  - 未绑定主体 → 按 legacy_role 落在该操作的 fallback_roles 白名单；
  - 拒绝时写审计（flush，不 commit）并抛 PermissionDeniedError；
  - 授权失败不产生任何业务数据写入。

隔离：独立 :memory: SQLite + StaticPool，不碰真实库。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rbac as rbac_service
import tenant as tenant_service
from database import Base
from models import AuditLog, Membership, TenantUser, User
from proposal_generation_orchestrator import (OrchestratorAuthorizationContext,
                                              ProposalGenerationOrchestrator, PermissionDeniedError)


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


def _tenant(db, code="t1"):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    return t


def _principal(db, tenant_id, username="pu"):
    tu = tenant_service.create_tenant_user(db, tenant_id, username, "pw", name=username)
    db.commit()
    return tu


def _grant(db, tenant_id, tu, perms):
    org = tenant_service.create_organization(db, tenant_id, f"org-{tu.id}", "部门")
    db.commit()
    role = rbac_service.create_role(db, tenant_id, f"r{tu.id}", "测试角色")
    for p in perms:
        rbac_service.assign_permission_to_role(db, role.id, p)
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    db.commit()
    return role


def _orch(db, tenant_id, principal_id, legacy_role=None, legacy_user_id=1):
    ctx = OrchestratorAuthorizationContext(
        tenant_id=tenant_id, legacy_user_id=legacy_user_id, principal_id=principal_id,
        actor_username="tester", legacy_role=legacy_role, correlation_id="cid-test")
    return ProposalGenerationOrchestrator(db, ctx)


def _audit_count(db):
    return db.query(AuditLog).count()


class TestAuthorizeBoundPrincipal:

    def test_bound_with_permission_allowed(self, db):
        t = _tenant(db, "a1")
        tu = _principal(db, t.id, "a1u")
        _grant(db, t.id, tu, {"bid.proposal_generation.create"})
        orch = _orch(db, t.id, tu.id)
        before = _audit_count(db)

        orch._authorize("create")          # 不抛异常

        assert _audit_count(db) == before   # 成功路径不写拒绝审计

    def test_bound_empty_permissions_denied(self, db):
        t = _tenant(db, "a2")
        tu = _principal(db, t.id, "a2u")
        _grant(db, t.id, tu, set())
        orch = _orch(db, t.id, tu.id)
        before = _audit_count(db)

        with pytest.raises(PermissionDeniedError):
            orch._authorize("create")

        rows = db.query(AuditLog).filter(
            AuditLog.action == "proposal_generation.authorization_denied").all()
        assert len(rows) == 1
        assert _audit_count(db) == before + 1

    def test_bound_missing_target_permission_denied(self, db):
        t = _tenant(db, "a3")
        tu = _principal(db, t.id, "a3u")
        _grant(db, t.id, tu, {"bid.proposal_generation.read"})
        orch = _orch(db, t.id, tu.id)

        with pytest.raises(PermissionDeniedError):
            orch._authorize("create")

    def test_bound_principal_of_other_tenant_denied(self, db):
        """principal 属于别的租户 → has_permission 查不到 → 拒绝（跨租户 fail closed）。"""
        t1 = _tenant(db, "a4a")
        t2 = _tenant(db, "a4b")
        tu2 = _principal(db, t2.id, "a4u")
        _grant(db, t2.id, tu2, {"bid.proposal_generation.create"})
        orch = _orch(db, t1.id, tu2.id)

        with pytest.raises(PermissionDeniedError):
            orch._authorize("create")

    def test_nonexistent_principal_id_denied(self, db):
        t = _tenant(db, "a5")
        orch = _orch(db, t.id, 999999)
        with pytest.raises(PermissionDeniedError):
            orch._authorize("create")

    def test_bound_principal_ignores_legacy_role(self, db):
        """已绑定主体即使 legacy_role=admin，也只看 RBAC（不得回退放行）。"""
        t = _tenant(db, "a6")
        tu = _principal(db, t.id, "a6u")
        _grant(db, t.id, tu, set())
        orch = _orch(db, t.id, tu.id, legacy_role="admin")

        with pytest.raises(PermissionDeniedError):
            orch._authorize("create")


class TestAuthorizeLegacyPlane:

    def test_unbound_admin_allowed_for_admin_operation(self, db):
        t = _tenant(db, "b1")
        _orch(db, t.id, None, legacy_role="admin")._authorize("admin")

    def test_unbound_manager_denied_for_admin_only_operation(self, db):
        t = _tenant(db, "b2")
        with pytest.raises(PermissionDeniedError):
            _orch(db, t.id, None, legacy_role="manager")._authorize("admin")

    def test_unbound_manager_allowed_for_create(self, db):
        t = _tenant(db, "b3")
        _orch(db, t.id, None, legacy_role="manager")._authorize("create")

    def test_unbound_member_denied(self, db):
        t = _tenant(db, "b4")
        with pytest.raises(PermissionDeniedError):
            _orch(db, t.id, None, legacy_role="member")._authorize("create")

    def test_unbound_no_role_denied(self, db):
        t = _tenant(db, "b5")
        with pytest.raises(PermissionDeniedError):
            _orch(db, t.id, None, legacy_role=None)._authorize("create")


class TestAuthorizeSideEffects:

    def test_denial_does_not_touch_business_tables(self, db):
        from models import BizProject
        t = _tenant(db, "c1")
        tu = _principal(db, t.id, "c1u")
        _grant(db, t.id, tu, set())
        before = db.query(BizProject).count()

        with pytest.raises(PermissionDeniedError):
            _orch(db, t.id, tu.id)._authorize("execute")

        assert db.query(BizProject).count() == before
        # 审计走 flush，此会话未 commit：回滚后不应残留业务数据
        db.rollback()
        assert db.query(BizProject).count() == before
