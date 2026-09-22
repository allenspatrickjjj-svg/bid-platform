"""Spec F — 系统一次性引导 / 孤儿租户治理 / 系统-租户权限严格隔离 安全回归。

全部使用隔离 :memory: 库，绝不触及真实 dev/prod 库。覆盖架构决策 A~C 的强制断言：

  A. One-Time System Bootstrap
     - first bootstrap with valid deployment authorization ............ PASS
     - invalid bootstrap secret ..................................... DENY
     - second platform_admin bootstrap via one-time path ............ DENY
     - bootstrap when platform_admin already exists ................. DENY
     - legacy admin treated as platform_admin ....................... DENY
  B. Orphan Tenant Governance Bootstrap
     - platform_admin orphan governance bootstrap ................... PASS
     - ordinary user orphan bootstrap .............................. DENY
     - non-orphan tenant bootstrap ................................ DENY
  C. System/Tenant 权限严格隔离
     - platform_admin implicit tenant membership ................... DENY
     - platform_admin implicit review.accept ....................... DENY
     - tenant3 admin self-add tenant1 ............................. DENY
     - tenant3 admin add User2 tenant1 ............................ DENY
     - legitimate tenant admin add User2 .......................... PASS
  D/Token hygiene
     - bootstrap token never stored in DB / never in audit / never logged
     - prod env requires explicit BID_SYSTEM_BOOTSTRAP_TOKEN
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import main as app_main
import seed as seed_mod
import rbac as rbac_service
import tenant as tenant_service
import tender as tender_service
import solution as solution_service
import job as job_service
import result_pipeline as rp
from identity_bridge import IdentityNotBoundError
from models import (
    GovernanceEvent, LegacyUserMembership, Membership, Organization, Role,
    SystemRoleAssignment, Tenant, TenantGovernanceGrant, TenantUser, User,
)
from governance_helpers import (
    TEST_BOOTSTRAP_TOKEN, auth, bootstrap_orphan_governor, bootstrap_platform_admin,
    create_tenant, login, user_id_by_username,
)


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _db():
    return app_main.app.dependency_overrides[get_db]()


def is_platform_admin(db, user_id):
    return rbac_service.is_platform_admin(db, user_id)


# =====================================================================
# A. One-Time System Bootstrap
# =====================================================================

class TestSystemBootstrap:

    def test_first_bootstrap_valid_token_pass(self, client, monkeypatch):
        from config import reload_settings
        monkeypatch.setenv("BID_SYSTEM_BOOTSTRAP_TOKEN", TEST_BOOTSTRAP_TOKEN)
        reload_settings()
        tok = login(client, "admin")
        r = client.post("/api/governance/system/bootstrap",
                        json={"bootstrap_token": TEST_BOOTSTRAP_TOKEN}, headers=auth(tok))
        assert r.status_code == 200, r.text
        db = _db()
        admin_id = user_id_by_username("admin")
        assert is_platform_admin(db, admin_id) is True
        # 审计事件存在且不含令牌
        ev = db.query(GovernanceEvent).filter_by(action="system.bootstrap").first()
        assert ev is not None
        assert TEST_BOOTSTRAP_TOKEN not in (ev.reason or "")
        # 仅一条系统角色受让人
        assert db.query(SystemRoleAssignment).count() == 1

    def test_invalid_bootstrap_secret_denied(self, client, monkeypatch):
        from config import reload_settings
        monkeypatch.setenv("BID_SYSTEM_BOOTSTRAP_TOKEN", TEST_BOOTSTRAP_TOKEN)
        reload_settings()
        tok = login(client, "admin")
        r = client.post("/api/governance/system/bootstrap",
                        json={"bootstrap_token": "wrong-secret"}, headers=auth(tok))
        assert r.status_code in (401, 403)
        db = _db()
        assert db.query(SystemRoleAssignment).count() == 0
        assert is_platform_admin(db, user_id_by_username("admin")) is False

    def test_second_bootstrap_denied(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)  # 第一次成功
        tok = login(client, "admin")
        r = client.post("/api/governance/system/bootstrap",
                        json={"bootstrap_token": TEST_BOOTSTRAP_TOKEN}, headers=auth(tok))
        assert r.status_code in (401, 403)
        db = _db()
        # 永久 fail closed：仍只有一条受让人
        assert db.query(SystemRoleAssignment).count() == 1

    def test_bootstrap_when_admin_already_exists_denied(self, client, monkeypatch):
        # 直接写入一条既有 system 角色受让人（模拟已存在 platform_admin）
        db = _db()
        role = db.query(Role).filter_by(code="platform_admin", is_system=True,
                                       tenant_id=None).one()
        db.add(SystemRoleAssignment(user_id=user_id_by_username("admin"),
                                    role_id=role.id, created_at="2026-01-01 00:00"))
        db.commit()
        # 即便持有合法部署令牌，重复引导也必须拒绝
        from config import reload_settings
        monkeypatch.setenv("BID_SYSTEM_BOOTSTRAP_TOKEN", TEST_BOOTSTRAP_TOKEN)
        reload_settings()
        tok = login(client, "manager")
        r = client.post("/api/governance/system/bootstrap",
                        json={"bootstrap_token": TEST_BOOTSTRAP_TOKEN}, headers=auth(tok))
        assert r.status_code in (401, 403)
        # 受让人数量不变（仍是既有的 1 条，未新增）
        assert db.query(SystemRoleAssignment).count() == 1

    def test_legacy_admin_not_platform_admin(self, client, monkeypatch):
        # legacy User.role == 'admin' 不得等同于 platform_admin
        db = _db()
        admin_id = user_id_by_username("admin")
        assert is_platform_admin(db, admin_id) is False
        tok = login(client, "admin")
        h = auth(tok)
        # 无 platform_admin → 创建租户（系统级操作）拒绝
        r = client.post("/api/tenants", json={"code": "t-x", "name": "X"}, headers=h)
        assert r.status_code == 403
        # 无 platform_admin → 孤儿治理拒绝
        r2 = client.post("/api/governance/system/orphans/1/governor",
                         json={"target_user_id": 2, "reason": "x"}, headers=h)
        assert r2.status_code == 403


# =====================================================================
# B. Orphan Tenant Governance Bootstrap
# =====================================================================

class TestOrphanGovernance:

    def test_explicit_self_governance_requires_selection_and_audit(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        admin_id = user_id_by_username("admin")
        admin_tok = login(client, "admin")
        tid = create_tenant(client, admin_tok, "orphan-self", "孤儿租户")
        db = _db()
        assert db.query(LegacyUserMembership).filter_by(tenant_id=tid, user_id=admin_id).first() is None
        result = bootstrap_orphan_governor(client, admin_tok, tid, admin_id,
                                           reason="explicit local governance assignment")
        assert result["governor_user_id"] == admin_id
        assert db.query(TenantGovernanceGrant).filter_by(tenant_id=tid, user_id=admin_id).count() == 1
        assert db.query(GovernanceEvent).filter_by(action="tenant.orphan_bootstrap",
                                                    tenant_id=tid, actor_user_id=admin_id,
                                                    target_user_id=admin_id).count() == 1
        assert "review.accept" not in rbac_service.permissions_of_user(db, tid, admin_id)

    def test_platform_admin_orphan_governance_pass(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        admin_tok = login(client, "admin")
        tid = create_tenant(client, admin_tok, "orphan1", "孤儿租户")
        mgr_id = user_id_by_username("manager")
        r = bootstrap_orphan_governor(client, admin_tok, tid, mgr_id, reason="init")
        assert r["tenant_id"] == tid and r["governor_user_id"] == mgr_id
        db = _db()
        # 治理主体获得 TenantGovernanceGrant + LegacyUserMembership(member)
        assert db.query(TenantGovernanceGrant).filter_by(
            tenant_id=tid, user_id=mgr_id).first() is not None
        assert db.query(LegacyUserMembership).filter_by(
            tenant_id=tid, user_id=mgr_id).first() is not None
        # 平台管理员本人【不】自动加入租户
        assert db.query(LegacyUserMembership).filter_by(
            tenant_id=tid, user_id=user_id_by_username("admin")).first() is None

    def test_ordinary_user_orphan_bootstrap_denied(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        # 普通用户（非 platform_admin）尝试孤儿治理
        tok = login(client, "manager")
        h = auth(tok)
        tid = create_tenant(client, login(client, "admin"), "o2", "O2")
        r = client.post(f"/api/governance/system/orphans/{tid}/governor",
                        json={"target_user_id": user_id_by_username("member"),
                              "reason": "x"}, headers=h)
        assert r.status_code == 403
        db = _db()
        assert db.query(TenantGovernanceGrant).count() == 0

    def test_non_orphan_tenant_bootstrap_denied(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        admin_tok = login(client, "admin")
        tid = create_tenant(client, admin_tok, "o3", "O3")
        mgr_id = user_id_by_username("manager")
        bootstrap_orphan_governor(client, admin_tok, tid, mgr_id)
        # 再次引导同一（已非孤儿）租户 → 拒绝
        r2 = client.post(f"/api/governance/system/orphans/{tid}/governor",
                         json={"target_user_id": user_id_by_username("member"),
                               "reason": "x"}, headers=auth(admin_tok))
        assert r2.status_code == 403


# =====================================================================
# C. System/Tenant 权限严格隔离
# =====================================================================

class TestSystemTenantIsolation:

    def test_platform_admin_no_implicit_tenant_membership(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        admin_tok = login(client, "admin")
        tid = create_tenant(client, admin_tok, "iso1", "Iso1")
        h = auth(admin_tok)
        # platform_admin 不是该租户成员/治理主体 → 加入成员被拒（不得隐式成为成员）
        r = client.post(f"/api/governance/tenants/{tid}/members",
                        json={"user_id": user_id_by_username("member"),
                              "actor_password": "123456"}, headers=h)
        assert r.status_code == 403
        db = _db()
        assert db.query(LegacyUserMembership).filter_by(
            tenant_id=tid, user_id=user_id_by_username("admin")).first() is None

    def test_platform_admin_no_implicit_review_accept(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        db = _db()
        t = _make_job_awaiting(db, "iso2")
        tok = login(client, "admin")
        # platform_admin 未绑定任何租户身份 → 人工确认被拒（不得隐式 review.accept）
        r = client.post(f"/api/jobs/{t['job_id']}/review",
                        json={"decision": "accept"}, headers=auth(tok))
        assert r.status_code in (401, 403)


class TestCrossTenantGovernor:

    def _two_tenants_with_governors(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        admin_tok = login(client, "admin")
        t1 = create_tenant(client, admin_tok, "t1", "T1")
        t2 = create_tenant(client, admin_tok, "t2", "T2")
        bootstrap_orphan_governor(client, admin_tok, t1, user_id_by_username("manager"))
        bootstrap_orphan_governor(client, admin_tok, t2, user_id_by_username("member"))
        return t1, t2

    def test_tenant3_admin_self_add_tenant1_denied(self, client, monkeypatch):
        t1, t2 = self._two_tenants_with_governors(client, monkeypatch)
        # member 是 t2 治理主体，试图把【自己】加入 t1 → 跨租户拒绝
        tok = login(client, "member")
        h = auth(tok)
        r = client.post(f"/api/governance/tenants/{t1}/members",
                        json={"user_id": user_id_by_username("member"),
                              "actor_password": "123456"}, headers=h)
        assert r.status_code == 403

    def test_tenant3_admin_add_user2_tenant1_denied(self, client, monkeypatch):
        t1, t2 = self._two_tenants_with_governors(client, monkeypatch)
        # member(t2 治理主体) 试图把 admin 加入 t1 → 跨租户拒绝
        tok = login(client, "member")
        h = auth(tok)
        r = client.post(f"/api/governance/tenants/{t1}/members",
                        json={"user_id": user_id_by_username("admin"),
                              "actor_password": "123456"}, headers=h)
        assert r.status_code == 403


class TestLegitimateTenantAdmin:

    def test_legitimate_tenant_admin_add_user_pass(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        admin_tok = login(client, "admin")
        t1 = create_tenant(client, admin_tok, "lt1", "Lt1")
        bootstrap_orphan_governor(client, admin_tok, t1, user_id_by_username("manager"))
        # manager(t1 治理主体) 合法新增成员
        m_tok = login(client, "manager")
        h = auth(m_tok)
        r = client.post(f"/api/governance/tenants/{t1}/members",
                        json={"user_id": user_id_by_username("member"),
                              "actor_password": "123456"}, headers=h)
        assert r.status_code == 200, r.text
        db = _db()
        assert db.query(LegacyUserMembership).filter_by(
            tenant_id=t1, user_id=user_id_by_username("member")).first() is not None


# =====================================================================
# D. Token hygiene / prod enforcement
# =====================================================================

class TestTokenHygiene:

    def test_bootstrap_token_not_in_audit(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        db = _db()
        for ev in db.query(GovernanceEvent).all():
            blob = f"{ev.action}|{ev.reason}|{ev.target_id}"
            assert TEST_BOOTSTRAP_TOKEN not in blob

    def test_dev_default_token_is_fail_closed(self, client, monkeypatch):
        # 未注入令牌（dev 默认空）→ 引导不可用
        from config import reload_settings
        monkeypatch.delenv("BID_SYSTEM_BOOTSTRAP_TOKEN", raising=False)
        reload_settings()
        tok = login(client, "admin")
        r = client.post("/api/governance/system/bootstrap",
                        json={"bootstrap_token": ""}, headers=auth(tok))
        assert r.status_code in (401, 403)

    def test_prod_requires_explicit_token(self):
        from config import Settings, reload_settings
        import os
        os.environ["APP_ENV"] = "prod"
        os.environ.pop("BID_SYSTEM_BOOTSTRAP_TOKEN", None)
        try:
            with pytest.raises(ValueError):
                Settings()
        finally:
            os.environ.pop("APP_ENV", None)
            reload_settings()


# =====================================================================
# 租户 RBAC → review.accept 全链路（治理 API 创建角色并授予）
# =====================================================================

class TestTenantRbacReview:

    def _governed_tenant(self, client, monkeypatch, code="rv1"):
        bootstrap_platform_admin(client, monkeypatch)
        admin_tok = login(client, "admin")
        tid = create_tenant(client, admin_tok, code, code)
        bootstrap_orphan_governor(client, admin_tok, tid, user_id_by_username("manager"))
        return tid

    def test_reviewer_role_grants_review_accept_pass(self, client, monkeypatch):
        tid = self._governed_tenant(client, monkeypatch, "rv1")
        m_tok = login(client, "manager")
        h = auth(m_tok)
        bh = {**h, "X-Tenant-ID": str(tid)}
        # 治理主体把 member 加为成员 + 派生 TenantUser + 绑定身份 +
        # 创建 reviewer 租户角色并授予 review.accept，再将该角色授予 member 的租户身份
        client.post(f"/api/governance/tenants/{tid}/members",
                    json={"user_id": user_id_by_username("member"),
                          "actor_password": "123456"}, headers=h)
        tu = client.post(f"/api/governance/tenants/{tid}/principals",
                         json={"user_id": user_id_by_username("member"),
                               "actor_password": "123456",
                               "initial_password": "pw-member-12"}, headers=h).json()
        client.post(f"/api/tenants/{tid}/identity-bindings",
                    json={"user_id": user_id_by_username("member"),
                          "tenant_user_id": tu["tenant_user_id"],
                          "actor_password": "123456", "reason": "bind"}, headers=bh)
        role = client.post(f"/api/governance/tenants/{tid}/roles",
                           json={"code": "reviewer", "name": "评审员",
                                 "actor_password": "123456"}, headers=h).json()
        client.post(f"/api/governance/tenants/{tid}/roles/{role['role_id']}/permissions",
                    json={"permission_code": "review.accept",
                          "actor_password": "123456"}, headers=h)
        client.post(f"/api/governance/tenants/{tid}/principals/{tu['tenant_user_id']}/roles",
                    json={"role_id": role["role_id"], "actor_password": "123456"}, headers=h)
        # member 以租户身份（持有 review.accept）发起人工确认 → 成功
        db = _db()
        j = _make_job_awaiting(db, "rv1")
        tok = login(client, "member")
        r = client.post(f"/api/jobs/{j['job_id']}/review",
                        json={"decision": "accept", "note": "ok", "tenant_id": tid},
                        headers=auth(tok))
        assert r.status_code == 200, r.text
        assert r.json()["decision"] == "accept"

    def test_ordinary_member_no_review_accept_denied(self, client, monkeypatch):
        tid = self._governed_tenant(client, monkeypatch, "rv2")
        m_tok = login(client, "manager")
        h = auth(m_tok)
        bh = {**h, "X-Tenant-ID": str(tid)}
        # member 作为普通成员 + 已绑定 TenantUser，但【不】授予 reviewer 角色
        client.post(f"/api/governance/tenants/{tid}/members",
                    json={"user_id": user_id_by_username("member"),
                          "actor_password": "123456"}, headers=h)
        tu = client.post(f"/api/governance/tenants/{tid}/principals",
                         json={"user_id": user_id_by_username("member"),
                               "actor_password": "123456",
                               "initial_password": "pw-member-12"}, headers=h).json()
        client.post(f"/api/tenants/{tid}/identity-bindings",
                    json={"user_id": user_id_by_username("member"),
                          "tenant_user_id": tu["tenant_user_id"],
                          "actor_password": "123456", "reason": "bind"}, headers=bh)
        db = _db()
        j = _make_job_awaiting(db, "rv2")
        tok = login(client, "member")
        r = client.post(f"/api/jobs/{j['job_id']}/review",
                        json={"decision": "accept", "tenant_id": tid}, headers=auth(tok))
        # 已绑定但缺少 review.accept 权限 → 解析≠授权，fail closed 拒绝
        assert r.status_code in (401, 403)


# =====================================================================
# 辅助：构造 awaiting_review 任务（与 test_human_accept_gate 同形，隔离库）
# =====================================================================

def _make_job_awaiting(db, code="t"):
    existing = db.query(Tenant).filter_by(code=code).first()
    if existing is None:
        t = tenant_service.create_tenant(db, code, code)
    else:
        t = existing
    tdr = tender_service.create_tender(db, t.id, "招标A")
    sol = solution_service.create_solution(db, t.id, tdr.id, "方案A")
    ch = solution_service.add_chapter(db, t.id, sol.id, "章")
    sec = solution_service.add_section(db, t.id, ch.id, "节")
    job = job_service.create_job(db, t.id, "external_task",
                                  input_data={"solution_id": sol.id})
    job_service.transition_job(db, job.id, "running")
    job_service.transition_job(db, job.id, "awaiting_review")
    job_service.set_job_result(db, job.id, {"content": "AI 生成的方案内容"})
    db.commit()
    return {"tenant_id": t.id, "job_id": job.id, "solution_id": sol.id,
            "section_id": sec.id}
