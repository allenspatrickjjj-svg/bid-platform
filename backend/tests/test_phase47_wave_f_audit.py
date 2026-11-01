"""Phase 47 — Wave F 运行期审计测试（能力库 / 产品规格 / 知识沉淀 / Agent 决策）。

覆盖业务可感知写路径是否真的留痕，并断言 detail **不含**正文/评语等敏感内容。
"""
from __future__ import annotations

import uuid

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
        from auth import hash_password
        from agent_runtime.models import AgentDefinition, AgentTask
        tok, tid = _ctx(c, db, monkeypatch, "p47a")
        # reject 端点以 get_tenant_id()（当前用户的首个 LegacyUserMembership）服务端
        # 推导租户（fail-closed，不信任客户端 tenant_id）。种子账号 admin/manager/
        # member 均由 seed 预建 legacy-default 租户成员关系；无同批 membership 的新
        # User 还会被 before_flush 守卫补插默认租户成员——任何种子用户的推导都落到
        # 默认租户，与夹具租户错位 404（历史条件性 skip 根因，已实证）。
        # 故造一个「仅绑属于 tid」的成员账号（user 与 membership 同批落库以避开
        # 守卫）使推导确定；多成员推导歧义属产品侧已知未决项，另行立项。
        # 路由为静态注册，缺路由必须硬失败而非静默跳过，故移除条件性 skip 守卫
        # （审计存在性另有静态守卫 test_phase42_audit_coverage 兜底）。
        # C-5.7：reject 端点新增强制 agent.review 权限点（legacy admin/manager
        # 回退）；member 无审批权会 403，故审批者角色改为 manager（保留「驳回
        # 动作被审计」的测试意图）。
        rejecter = User(username="p47rejecter", name="驳回员", role="manager",
                        title="测试驳回员", password_hash=hash_password("123456"))
        db.add(rejecter)
        db.add(LegacyUserMembership(user=rejecter, tenant_id=tid, role_code="member"))
        db.commit()
        actor_tok = login(c, "p47rejecter")

        adef = AgentDefinition(tenant_id=tid, name="bid_analysis")
        db.add(adef)
        db.commit()
        task = AgentTask(tenant_id=tid, agent_id=adef.id, status="WAITING_HUMAN",
                         request_id=str(uuid.uuid4()))
        db.add(task)
        db.commit()

        r = c.post(f"/api/agent/executions/{task.id}/reject"
                   f"?tenant_id={tid}&reason={'结论缺乏依据'}",
                   headers={**auth(actor_tok), "X-Tenant-ID": str(tid)})
        assert r.status_code == 200, r.text
        rows = _rows(db, tid, "agent_task", "reject")
        assert len(rows) == 1
        assert "结论缺乏依据" not in (rows[0].detail or ""), "审计不得记录主观评语"
