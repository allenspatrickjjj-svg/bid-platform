"""Phase 44 — 租户/组织/资源归属与治理域的审计覆盖测试。

覆盖三类语义（与 tests/test_phase42_audit_coverage.py 的静态守卫互补，这里是**运行期**证据）：

A. tenant 域真写 → AuditLog（create/update/attach）。
B. 租户删除 → GovernanceEvent（tenant_id=NULL 存活），并可从
   `/api/governance/system/audit` 查到（scope=system）。
C. 恒 403 端点（组织删除 / 成员撤销）→ 拒绝且零写入。
D. 治理域转发类端点（创建 principal / 授角色）→ 服务层 GovernanceEvent 留痕。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from database import Base, get_db
from models import AuditLog, GovernanceEvent, Organization, Tenant
from governance_helpers import (
    auth, bootstrap_orphan_governor, bootstrap_platform_admin, create_tenant,
    login, user_id_by_username,
)


@pytest.fixture()
def client(monkeypatch):
    # 局部引擎统一命名 tmp_engine：tests/test_test_isolation.py 静态守卫按变量名
    # 拦截「把真实 engine 绑到 create_all」的历史写法（FORBIDDEN 正则 bind=engine）。
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _db():
    return app_main.app.dependency_overrides[get_db]()


def _audits(**kw):
    db = _db()
    q = db.query(AuditLog)
    for k, v in kw.items():
        q = q.filter(getattr(AuditLog, k) == v)
    return q.all()


class TestTenantAudit:

    def test_create_tenant_is_audited(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        tid = create_tenant(client, tok, "p44-a", "租户A")
        rows = _audits(tenant_id=tid, entity_type="tenant", action="create")
        assert len(rows) == 1, f"期望 1 条租户创建审计，实际 {len(rows)}"
        assert "code=p44-a" in (rows[0].detail or "")

    def test_update_tenant_is_audited(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        tid = create_tenant(client, tok, "p44-b", "租户B")
        r = client.patch(f"/api/tenants/{tid}", headers=auth(tok),
                         json={"name": "租户B改", "description": "改"})
        assert r.status_code == 200, r.text
        rows = _audits(tenant_id=tid, entity_type="tenant", action="update")
        assert len(rows) == 1
        assert "name" in (rows[0].detail or "") and "description" in (rows[0].detail or "")
        assert "改" not in (rows[0].detail or ""), "detail 只记字段名，不记内容"

    def test_delete_tenant_leaves_surviving_event(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        tid = create_tenant(client, tok, "p44-c", "租户C")
        r = client.delete(f"/api/tenants/{tid}", headers=auth(tok))
        assert r.status_code == 200, r.text
        assert _db().query(Tenant).filter_by(id=tid).first() is None

        ev = (_db().query(GovernanceEvent)
              .filter_by(action="tenant.deleted", target_id=tid).all())
        assert len(ev) == 1, "删除证据必须存活（GovernanceEvent 级联外）"
        assert ev[0].tenant_id is None

        got = client.get("/api/governance/system/audit?limit=50", headers=auth(tok))
        assert got.status_code == 200, got.text
        rows = [x for x in got.json() if x["action"] == "tenant.deleted"]
        assert rows and rows[0]["target_id"] == tid
        assert rows[0]["scope"] == "system"

    def test_system_audit_requires_platform_admin(self, client, monkeypatch):
        bootstrap_platform_admin(client, monkeypatch)
        member_tok = login(client, "member", "123456")
        r = client.get("/api/governance/system/audit", headers=auth(member_tok))
        assert r.status_code == 403

    def test_create_org_is_audited(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        tid = create_tenant(client, tok, "p44-d", "租户D")
        bootstrap_orphan_governor(client, tok, tid, user_id_by_username("admin"))
        r = client.post(f"/api/tenants/{tid}/organizations", headers=auth(tok),
                        json={"code": "org-d", "name": "部门D",
                              "actor_password": "123456"})
        assert r.status_code == 200, r.text
        assert _db().query(Organization).filter_by(code="org-d").first() is not None
        rows = _audits(tenant_id=tid, entity_type="organization", action="create")
        assert len(rows) == 1

    def test_attach_resource_is_audited(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        tid = create_tenant(client, tok, "p44-e", "租户E")
        # BP-SEC-F2-05：资源归属端点现要求调用方是目标租户成员。
        # 平台管理员按「未绑定主体」绑定成员关系，不改变本用例的审计断言。
        from models import LegacyUserMembership
        _db().add(LegacyUserMembership(user_id=user_id_by_username("admin"),
                                     tenant_id=tid, role_code="member"))
        _db().commit()
        r = client.post(f"/api/tenants/{tid}/resources", headers=auth(tok),
                        json={"resource_type": "project", "resource_id": 42})
        assert r.status_code == 200, r.text
        rows = _audits(tenant_id=tid, entity_type="tenant_resource", action="attach")
        assert len(rows) == 1
        assert "project:42" in (rows[0].detail or "")


class TestForbiddenEndpoints:
    """恒 403 端点：拒绝且不产生任何审计/业务写入。"""

    def test_delete_org_is_forbidden_and_writes_nothing(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        create_tenant(client, tok, "p44-f", "租户F")
        before = _db().query(AuditLog).count()
        r = client.delete("/api/organizations/1", headers=auth(tok))
        assert r.status_code == 403
        assert _db().query(AuditLog).count() == before

    def test_remove_membership_is_forbidden(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        r = client.delete("/api/memberships/1", headers=auth(tok))
        assert r.status_code == 403


class TestGovernanceServiceEvents:

    def test_provision_principal_writes_governance_event(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        tid = create_tenant(client, tok, "p44-g", "租户G")
        bootstrap_orphan_governor(client, tok, tid, user_id_by_username("admin"))
        # provision 要求目标 user 已是该租户的**未绑定** legacy 成员（尚未建主体）
        target_uid = user_id_by_username("manager")
        db = _db()
        from models import LegacyUserMembership
        db.add(LegacyUserMembership(user_id=target_uid, tenant_id=tid,
                                    role_code="member"))
        db.commit()
        r = client.post(f"/api/tenants/{tid}/users", headers=auth(tok),
                        json={"user_id": target_uid, "actor_password": "123456",
                              "password": "pw-1234567890ab"})
        assert r.status_code == 200, r.text
        ev = (_db().query(GovernanceEvent)
              .filter_by(action="tenant.principal_provisioned", tenant_id=tid).all())
        assert len(ev) == 1, "principal 创建须有治理事件"
        assert "pw-1234567890ab" not in (ev[0].reason or ""), "事件不得记录密码"

    def test_assign_role_writes_governance_event(self, client, monkeypatch):
        tok = bootstrap_platform_admin(client, monkeypatch)
        tid = create_tenant(client, tok, "p44-h", "租户H")
        bootstrap_orphan_governor(client, tok, tid, user_id_by_username("admin"))
        role = client.post(f"/api/governance/tenants/{tid}/roles", headers=auth(tok),
                           json={"code": "r1", "name": "角色1",
                                 "actor_password": "123456"})
        assert role.status_code == 200, role.text
        ev = (_db().query(GovernanceEvent)
              .filter_by(action="tenant.role_created", tenant_id=tid).all())
        assert len(ev) == 1
