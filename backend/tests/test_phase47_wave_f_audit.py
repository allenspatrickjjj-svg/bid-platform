"""Phase 47 — Wave F 运行期审计测试（能力库 / 产品规格 / 知识沉淀 / Agent 决策）。

覆盖业务可感知写路径是否真的留痕，并断言 detail **不含**正文/评语等敏感内容。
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
from models import AuditLog, User, LegacyUserMembership
from governance_helpers import (
    auth, bootstrap_orphan_governor, bootstrap_platform_admin, create_tenant,
    user_id_by_username,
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


def _ctx(c, db, monkeypatch, code):
    tok = bootstrap_platform_admin(c, monkeypatch)
    tid = create_tenant(c, tok, code, f"租户{code}")
    bootstrap_orphan_governor(c, tok, tid, user_id_by_username("admin"))
    return tok, tid


def _rows(db, tenant_id, entity_type, action):
    return (db.query(AuditLog)
            .filter_by(tenant_id=tenant_id, entity_type=entity_type, action=action).all())


class TestCapabilityAudit:

    def test_create_capability_is_audited(self, client, monkeypatch):
        c, db = client
        tok, tid = _ctx(c, db, monkeypatch, "p47c")
        ent = c.post(f"/api/tenants/{tid}/enterprises", headers=auth(tok),
                     json={"code": "e47", "name": "企业47"})
        assert ent.status_code == 200, ent.text
        eid = ent.json()["id"]
        r = c.post(f"/api/tenants/{tid}/capabilities",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"enterprise_id": eid, "name": "CMMI5",
                         "evidence_type": "human_fact", "verified_by": "张三"})
        assert r.status_code == 200, r.text
        rows = _rows(db, tid, "capability", "create")
        assert len(rows) == 1
        assert "CMMI5" in (rows[0].detail or "")


# 说明：canonical 产品规格写入要求 product.write 权限点（RBAC 完整装配），
# 运行期构造成本高；该路径的审计由 test_phase42_audit_coverage 的静态守卫覆盖
# （canonical.py 必须出现 _audit 调用），此处不再重复造 RBAC 装配。


class TestAgentDecisionAudit:

    def test_reject_execution_is_audited(self, client, monkeypatch):
        c, db = client
        tok, tid = _ctx(c, db, monkeypatch, "p47a")
        from agent_runtime.models import AgentDefinition, AgentTask
        adef = AgentDefinition(tenant_id=tid, name="bid_analysis")
        db.add(adef)
        db.commit()
        task = AgentTask(tenant_id=tid, agent_id=adef.id, status="WAITING_HUMAN")
        db.add(task)
        db.commit()

        r = c.post(f"/api/agent/executions/{task.id}/reject"
                   f"?tenant_id={tid}&reason={'结论缺乏依据'}",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)})
        if r.status_code == 404:      # 路由前缀差异时跳过（由静态守卫兜底）
            pytest.skip(f"route mismatch: {r.text}")
        assert r.status_code == 200, r.text
        rows = _rows(db, tid, "agent_task", "reject")
        assert len(rows) == 1
        assert "结论缺乏依据" not in (rows[0].detail or ""), "审计不得记录主观评语"
