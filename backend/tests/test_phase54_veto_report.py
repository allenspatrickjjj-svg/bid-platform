"""Phase 54 — D-03 增量：AI 建议 vs 人工决策的**分歧率报表**（只读聚合）。

授权依据 `docs/authorization-decisions-v1.2.md` D-03（veto 可追溯）。
报表只读既有审计事件（ai_suggestion / decide(ai_suggestion=) /
veto_ai_suggestion），不新建表、不写任何状态：

- veto_rate 分母 = 「引用了 AI 建议的人工决策数」（decide 审计带 ai_suggestion=），
  未引用建议的决策不参与，避免稀释；
- 分母为 0 时 veto_rate 诚实返回 None（不伪造 0%）；
- 按项目聚合 + veto 明细（含 ai/human 双值，可追溯）；
- 严格租户隔离（跨租户只见本租户）；要求 bid.decision 主体，否则 403；
- 指定 project_id 时项目跨租户 → 404。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (LegacyUserMembership, Membership, Organization, Role,
                    TenantUser, User)


@pytest.fixture()
def api_env(monkeypatch):
    eng = create_engine("sqlite:///:memory:",
                        connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    session = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(session)
    app_main.app.dependency_overrides[get_db] = lambda: session
    with TestClient(app_main.app) as client:
        yield client, session
    app_main.app.dependency_overrides.pop(get_db, None)
    session.close()
    eng.dispose()


def _setup_actor(api_env, code, perms=("project.read", "bid.decision")):
    client, db = api_env
    auth = client.post("/api/auth/login",
                       json={"username": "admin", "password": "123456"}).json()
    tenant = tenant_service.create_tenant(db, code, code.upper())
    principal = TenantUser(tenant_id=tenant.id, username=f"{code}#u", name="U",
                           password_hash=hash_password("pw"), status="active")
    db.add(principal)
    db.commit()
    db.refresh(principal)
    user = db.query(User).filter_by(username="admin").first()
    role = Role(tenant_id=tenant.id, code=f"{code}-ops", name=code, is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for perm in set(perms):
        rbac_service.assign_permission_to_role(db, role.id, perm)
    org = Organization(tenant_id=tenant.id, code=f"{code}-org", name=code)
    db.add(org)
    db.commit()
    db.refresh(org)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                      user_id=principal.id, role_code=role.code))
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id,
                                tenant_user_id=principal.id, role_code="member"))
    db.commit()
    headers = {"Authorization": f"Bearer {auth['token']}",
               "X-Tenant-ID": str(tenant.id)}
    return client, db, tenant, headers


def _biz_project(db, tenant_id, name):
    from models import BizProject
    row = BizProject(tenant_id=tenant_id, name=name, code=f"P-{name}",
                     status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class _FakeService:
    """恒返回 suggestion=bid 的确定性 AI 服务。"""
    def __init__(self):
        self.calls = 0

    def is_available(self, capability):
        return True

    def generate(self, capability, **kwargs):
        self.calls += 1
        return json.dumps(
            {"suggestion": "bid", "confidence": "medium",
             "basis": ["项目活跃"], "risks": ["信息不全"],
             "missing_info": ["预算"]}, ensure_ascii=False)


@pytest.fixture()
def patch_ai(monkeypatch):
    import ai.service as ai_service_mod
    svc = _FakeService()
    monkeypatch.setattr(ai_service_mod, "get_service", lambda: svc, raising=False)
    return svc


def _suggest(client, headers, tenant, bp):
    r = client.post(f"/api/v11/projects/{bp.id}/decision/suggestion",
                    headers=headers, json={"tenant_id": tenant.id})
    assert r.status_code == 200, r.text
    return r.json()["source"]["job_id"]


def _decide(client, headers, tenant, bp, decision, sid):
    r = client.post(f"/api/v11/projects/{bp.id}/decision", headers=headers,
                    json={"tenant_id": tenant.id, "decision": decision,
                          "reason": "x", "ai_suggestion_id": sid})
    assert r.status_code == 200, r.text
    return r.json()


REPORT = "/api/v11/decision-veto-report"


class TestVetoReport:

    def test_rate_uses_referenced_decisions_as_denominator(self, api_env, patch_ai):
        client, db, tenant, headers = _setup_actor(api_env, "p54a")
        p1 = _biz_project(db, tenant.id, "甲")

        # P1：两次引用建议的决策 —— 一次否决(no_bid vs bid)，一次同意(bid vs bid)
        s1 = _suggest(client, headers, tenant, p1)
        assert _decide(client, headers, tenant, p1, "no_bid", s1)["ai_agreed"] is False
        s2 = _suggest(client, headers, tenant, p1)
        assert _decide(client, headers, tenant, p1, "bid", s2)["ai_agreed"] is True

        r = client.get(REPORT, headers=headers, params={"tenant_id": tenant.id})
        assert r.status_code == 200, r.text
        rep = r.json()
        assert rep["suggestions"] == 2
        assert rep["referenced_decisions"] == 2
        assert rep["vetoes"] == 1
        assert rep["veto_rate"] == 0.5
        # 明细含 ai/human 双值，可追溯
        assert len(rep["veto_events"]) == 1
        ev = rep["veto_events"][0]
        assert ev["ai_suggestion"] == "bid"
        assert ev["human_decision"] == "no_bid"
        assert ev["project_id"] == p1.id

    def test_unreferenced_decision_not_counted_in_denominator(self, api_env, patch_ai):
        client, db, tenant, headers = _setup_actor(api_env, "p54b")
        p1 = _biz_project(db, tenant.id, "乙")
        sid = _suggest(client, headers, tenant, p1)
        # 引用建议的否决决策 ×1
        _decide(client, headers, tenant, p1, "no_bid", sid)
        # 一条**不带** ai_suggestion_id 的人工决策 → 不进分母
        r = client.post(f"/api/v11/projects/{p1.id}/decision", headers=headers,
                        json={"tenant_id": tenant.id, "decision": "bid",
                              "reason": "独立判断"})
        assert r.status_code == 200
        rep = client.get(REPORT, headers=headers,
                         params={"tenant_id": tenant.id}).json()
        assert rep["referenced_decisions"] == 1
        assert rep["vetoes"] == 1
        assert rep["veto_rate"] == 1.0

    def test_zero_denominator_returns_none_not_fake_zero(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p54c")
        rep = client.get(REPORT, headers=headers,
                         params={"tenant_id": tenant.id}).json()
        assert rep["suggestions"] == 0
        assert rep["referenced_decisions"] == 0
        assert rep["veto_rate"] is None, "无引用决策时不得伪造 0%"

    def test_by_project_aggregation_and_filter(self, api_env, patch_ai):
        client, db, tenant, headers = _setup_actor(api_env, "p54d")
        p1 = _biz_project(db, tenant.id, "丙")
        p2 = _biz_project(db, tenant.id, "丁")
        # P1：1 次建议 + 1 次否决
        s1 = _suggest(client, headers, tenant, p1)
        _decide(client, headers, tenant, p1, "no_bid", s1)
        # P2：仅 1 次建议，无决策（项目级分母 0 → None）
        _suggest(client, headers, tenant, p2)

        rep = client.get(REPORT, headers=headers,
                         params={"tenant_id": tenant.id}).json()
        assert rep["suggestions"] == 2 and rep["vetoes"] == 1
        by = {b["project_id"]: b for b in rep["by_project"]}
        assert by[p1.id]["veto_rate"] == 1.0
        assert by[p2.id]["suggestions"] == 1
        assert by[p2.id]["referenced_decisions"] == 0
        assert by[p2.id]["veto_rate"] is None

        # project 过滤：只见 P1
        rep1 = client.get(REPORT, headers=headers,
                          params={"tenant_id": tenant.id, "project_id": p1.id}).json()
        assert rep1["suggestions"] == 1 and rep1["vetoes"] == 1
        assert {b["project_id"] for b in rep1["by_project"]} == {p1.id}

    def test_tenant_isolation(self, api_env, patch_ai):
        client, db, t_a, h_a = _setup_actor(api_env, "p54e")
        pa = _biz_project(db, t_a.id, "戊")
        s = _suggest(client, h_a, t_a, pa)
        _decide(client, h_a, t_a, pa, "no_bid", s)

        # 第二个租户：报表只见自己（空），且查 A 的项目 → 404
        _c2, _db2, t_b, h_b = _setup_actor(api_env, "p54f")
        rep_b = client.get(REPORT, headers=h_b,
                           params={"tenant_id": t_b.id}).json()
        assert rep_b["suggestions"] == 0 and rep_b["vetoes"] == 0
        r = client.get(REPORT, headers=h_b,
                       params={"tenant_id": t_b.id, "project_id": pa.id})
        assert r.status_code == 404

    def test_requires_bid_decision_permission(self, api_env):
        # 只有只读 project.read，无 bid.decision → 403
        client, db, tenant, headers = _setup_actor(
            api_env, "p54g", perms=("project.read",))
        r = client.get(REPORT, headers=headers,
                       params={"tenant_id": tenant.id})
        assert r.status_code == 403
