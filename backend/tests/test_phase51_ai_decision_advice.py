"""Phase 51 — D-03：AI 投标与否**建议** + 人工否决留痕。

授权依据 `docs/authorization-decisions-v1.2.md` D-03，三条约束逐条验证：
① 建议必带来源（capability / job / 时间 / 依据字段）；
② 人工否决记 `action=veto_ai_suggestion`（含 ai / human 两值）；
③ 建议本身**不写 BidDecision、不派发、不写 Final**（决策唯一入口仍是 /decision）。
另验证：能力不可用诚实拒绝；模型输出不可解析时**不伪造结论**；跨租户建议 404。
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
from models import (AIJob, AuditLog, BizProject, LegacyUserMembership,
                    Membership, Organization, Role, TenantUser, User)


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


def _setup_actor(api_env, code="p51", perms=("project.read", "bid.decision")):
    """已认证 admin + 真主体（TenantUser）+ 指定权限（复刻 Phase 40 装配）。"""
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


def _biz_project(db, tenant_id, name="项目A"):
    row = BizProject(tenant_id=tenant_id, name=name, code=f"P-{name}",
                     status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class FakeService:
    def __init__(self, available=True, text=None, raises=None):
        self.available = available
        self.text = text if text is not None else json.dumps(
            {"suggestion": "bid", "confidence": "medium",
             "basis": ["项目处于活跃状态"], "risks": ["信息不足"],
             "missing_info": ["预算未提供"]}, ensure_ascii=False)
        self.raises = raises
        self.calls = 0

    def is_available(self, capability):
        return self.available

    def generate(self, capability, **kwargs):
        self.calls += 1
        if self.raises:
            raise self.raises
        return self.text


def _patch_service(monkeypatch, svc):
    import ai.service as ai_service_mod
    monkeypatch.setattr(ai_service_mod, "get_service", lambda: svc, raising=False)


class TestSuggestionIsNotDecision:

    def test_suggestion_has_source_and_writes_no_decision(self, api_env, monkeypatch):
        client, db, tenant, headers = _setup_actor(api_env, "p51a")
        bp = _biz_project(db, tenant.id)
        svc = FakeService()
        _patch_service(monkeypatch, svc)

        r = client.post(f"/api/v11/projects/{bp.id}/decision/suggestion",
                        headers=headers, json={"tenant_id": tenant.id})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["suggestion"] == "bid"
        assert body["is_decision"] is False
        assert body["requires_human_confirmation"] is True
        src = body["source"]
        assert src["kind"] == "ai_suggestion"
        assert src["capability"] and src["job_id"] and src["generated_at"]
        assert src["basis_fields"], "必须标注建议依据了哪些字段"

        job = db.query(AIJob).filter_by(id=src["job_id"]).first()
        assert job.job_type == "decision.suggest"
        assert job.status == "awaiting_review", "建议只停在待人工复核"

        # 约束③：建议不产生决策
        from models import BidDecision
        assert db.query(BidDecision).count() == 0, "AI 建议绝不能写 BidDecision"

        actions = {a.action for a in db.query(AuditLog).filter_by(tenant_id=tenant.id)}
        assert "ai_suggestion" in actions

    def test_unavailable_capability_is_honest_refusal(self, api_env, monkeypatch):
        client, db, tenant, headers = _setup_actor(api_env, "p51b")
        bp = _biz_project(db, tenant.id)
        _patch_service(monkeypatch, FakeService(available=False))
        r = client.post(f"/api/v11/projects/{bp.id}/decision/suggestion",
                        headers=headers, json={"tenant_id": tenant.id})
        assert r.status_code == 422
        assert "不可用" in r.text
        assert db.query(AIJob).count() == 0, "诚实拒绝时不产生建议记录"

    def test_unparseable_output_does_not_fabricate_conclusion(self, api_env, monkeypatch):
        client, db, tenant, headers = _setup_actor(api_env, "p51c")
        bp = _biz_project(db, tenant.id)
        _patch_service(monkeypatch, FakeService(text="我觉得可以投，但说不清。"))
        r = client.post(f"/api/v11/projects/{bp.id}/decision/suggestion",
                        headers=headers, json={"tenant_id": tenant.id})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["suggestion"] is None, "解析失败不得猜一个结论"
        assert body["parse_state"] != "ok"
        assert body["raw"], "原文应保留供人工阅读"

    def test_generate_failure_marks_job_failed(self, api_env, monkeypatch):
        client, db, tenant, headers = _setup_actor(api_env, "p51d")
        bp = _biz_project(db, tenant.id)
        _patch_service(monkeypatch, FakeService(raises=RuntimeError("provider 500")))
        r = client.post(f"/api/v11/projects/{bp.id}/decision/suggestion",
                        headers=headers, json={"tenant_id": tenant.id})
        assert r.status_code == 502
        job = db.query(AIJob).filter_by(tenant_id=tenant.id).first()
        assert job is not None and job.status == "failed"


class TestHumanVeto:

    def _suggest(self, client, db, tenant, headers, bp):
        r = client.post(f"/api/v11/projects/{bp.id}/decision/suggestion",
                        headers=headers, json={"tenant_id": tenant.id})
        assert r.status_code == 200, r.text
        return r.json()["source"]["job_id"]

    def test_veto_records_both_values(self, api_env, monkeypatch):
        client, db, tenant, headers = _setup_actor(api_env, "p51e")
        bp = _biz_project(db, tenant.id)
        _patch_service(monkeypatch, FakeService())          # AI 建议 bid
        sid = self._suggest(client, db, tenant, headers, bp)

        r = client.post(f"/api/v11/projects/{bp.id}/decision", headers=headers,
                        json={"tenant_id": tenant.id, "decision": "no_bid",
                              "reason": "资源不足", "ai_suggestion_id": sid})
        assert r.status_code == 200, r.text
        assert r.json()["ai_agreed"] is False

        rows = (db.query(AuditLog)
                .filter_by(tenant_id=tenant.id, action="veto_ai_suggestion").all())
        assert len(rows) == 1
        detail = rows[0].detail or ""
        assert "ai=bid" in detail and "human=no_bid" in detail
        assert f"suggestion_job={sid}" in detail

    def test_agreement_does_not_record_veto(self, api_env, monkeypatch):
        client, db, tenant, headers = _setup_actor(api_env, "p51f")
        bp = _biz_project(db, tenant.id)
        _patch_service(monkeypatch, FakeService())          # AI 建议 bid
        sid = self._suggest(client, db, tenant, headers, bp)

        r = client.post(f"/api/v11/projects/{bp.id}/decision", headers=headers,
                        json={"tenant_id": tenant.id, "decision": "bid",
                              "reason": "同意", "ai_suggestion_id": sid})
        assert r.status_code == 200, r.text
        assert r.json()["ai_agreed"] is True
        assert db.query(AuditLog).filter_by(
            tenant_id=tenant.id, action="veto_ai_suggestion").count() == 0
        decided = [a for a in db.query(AuditLog).filter_by(
            tenant_id=tenant.id, action="decide").all()]
        assert any(f"agreed=True" in (a.detail or "") for a in decided)

    def test_foreign_suggestion_is_rejected(self, api_env, monkeypatch):
        client, db, tenant_a, h_a = _setup_actor(api_env, "p51g")
        bp_a = _biz_project(db, tenant_a.id, "A项目")
        _patch_service(monkeypatch, FakeService())
        sid = self._suggest(client, db, tenant_a, h_a, bp_a)

        # 另一个租户的决策者使用 A 租户的建议 → 必须 404（建议按租户隔离）
        _c2, _db2, tenant_b, h_b = _setup_actor(api_env, "p51h")
        bp_b = _biz_project(db, tenant_b.id, "B项目")
        r = client.post(f"/api/v11/projects/{bp_b.id}/decision", headers=h_b,
                        json={"tenant_id": tenant_b.id, "decision": "bid",
                              "reason": "x", "ai_suggestion_id": sid})
        assert r.status_code == 404, r.text
