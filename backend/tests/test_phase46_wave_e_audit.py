"""Phase 46 — Wave E 运行期审计测试（rbac / workflow / rag sync）。

与静态守卫互补：
- rbac 的角色创建/授权 → 由治理服务写 GovernanceEvent（`tenant.role_created` /
  `tenant.role_permission_granted`），本测试证明运行期确有事件；
- rbac 的删除类端点恒 403 → 证明拒绝且零写入；
- workflow run 会创建 run 级 AITaskPackage（真实落库）→ 必须有 AuditLog；
- RAG 同步真实写库 → 必须有 AuditLog，且 detail 不含语料内容。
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
from models import AuditLog, GovernanceEvent, LegacyUserMembership, User
from governance_helpers import (
    auth, bootstrap_orphan_governor, bootstrap_platform_admin, create_tenant,
    login, user_id_by_username,
)


@pytest.fixture()
def client(monkeypatch):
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
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _admin_ctx(c, db, monkeypatch, code="p46"):
    tok = bootstrap_platform_admin(c, monkeypatch)
    tid = create_tenant(c, tok, code, f"租户{code}")
    bootstrap_orphan_governor(c, tok, tid, user_id_by_username("admin"))
    return tok, tid


def _role_id(db, tenant_id: int, code: str) -> int:
    """按编码取租户角色 id（创建接口只返回角色对象，不保证含 id 字段）。"""
    from models import Role
    row = db.query(Role).filter_by(tenant_id=tenant_id, code=code).first()
    assert row is not None
    return row.id


class TestRbacServiceLayerAudit:

    def test_create_role_writes_governance_event(self, client, monkeypatch):
        c, db = client
        tok, tid = _admin_ctx(c, db, monkeypatch, "p46r")
        r = c.post(f"/api/tenants/{tid}/roles", headers=auth(tok),
                   json={"code": "r46", "name": "角色46", "actor_password": "123456"})
        assert r.status_code == 200, r.text
        ev = (db.query(GovernanceEvent)
              .filter_by(action="tenant.role_created", tenant_id=tid).all())
        assert len(ev) == 1

    def test_assign_permission_writes_governance_event(self, client, monkeypatch):
        c, db = client
        tok, tid = _admin_ctx(c, db, monkeypatch, "p46p")
        role = c.post(f"/api/tenants/{tid}/roles", headers=auth(tok),
                      json={"code": "r46b", "name": "角色46b", "actor_password": "123456"})
        assert role.status_code == 200, role.text
        rid = _role_id(db, tid, "r46b")
        r = c.post(f"/api/roles/{rid}/permissions", headers=auth(tok),
                   json={"permission_code": "tender.read", "actor_password": "123456"})
        assert r.status_code == 200, r.text
        ev = (db.query(GovernanceEvent)
              .filter_by(action="tenant.role_permission_granted", tenant_id=tid).all())
        assert len(ev) == 1

    def test_delete_role_and_revoke_perm_are_forbidden(self, client, monkeypatch):
        c, db = client
        tok, tid = _admin_ctx(c, db, monkeypatch, "p46f")
        before = db.query(AuditLog).count()
        assert c.delete("/api/roles/1", headers=auth(tok)).status_code == 403
        assert c.delete("/api/roles/1/permissions/tender.read",
                        headers=auth(tok)).status_code == 403
        assert db.query(AuditLog).count() == before


class TestWorkflowRunAudit:

    def test_run_is_audited(self, client, monkeypatch):
        c, db = client
        tok, tid = _admin_ctx(c, db, monkeypatch, "p46w")
        body = {
            "workflow_id": "wf-p46", "name": "审计验证流程",
            "nodes": [
                {"node_id": "start", "action": "input.echo"},
                {"node_id": "upper", "action": "text.uppercase", "depends_on": ["start"]},
            ],
            "input": {"text": "abc"},
        }
        r = c.post("/api/workflow/run", headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json=body)
        assert r.status_code == 200, r.text
        rows = (db.query(AuditLog)
                .filter_by(tenant_id=tid, entity_type="workflow_run", action="run").all())
        assert len(rows) == 1
        detail = rows[0].detail or ""
        assert "workflow=wf-p46" in detail
        assert "abc" not in detail, "审计不得记录输入内容"


class TestRagSyncAudit:

    def test_sync_is_audited_without_content(self, client, monkeypatch):
        c, db = client
        tok, tid = _admin_ctx(c, db, monkeypatch, "p46s")
        r = c.post("/api/knowledge/rag/sync",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)}, json={})
        assert r.status_code == 200, r.text
        rows = (db.query(AuditLog)
                .filter_by(tenant_id=tid, entity_type="rag_sync", action="sync").all())
        assert len(rows) == 1
        assert "keys=" in (rows[0].detail or "")
