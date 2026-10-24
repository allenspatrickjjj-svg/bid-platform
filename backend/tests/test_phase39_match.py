"""Phase 39.3 — 指标自动比对（product_match 接线）测试。

覆盖：
- 确定性比对复用 Phase 35 evaluate_match（不复制第二份比较逻辑）；
- 只认显式关联（canonical_product_specs.requirement_id ↔ requirements.id），
  未关联规格不猜；
- advisory 语义：不写 product_requirement_matches；
- AI advisory 降级诚实（engine=simulated + note）；
- tenant 守卫与 HTTP 面（401/403/404/400）+ AI 调用审计。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import match_service as svc
import models
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    LegacyUserMembership, Membership, Organization, Role, TenantUser, User,
)


@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:",
                        connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    s = S()
    try:
        yield s
    finally:
        s.close()
        eng.dispose()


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


# ----------------------------------------------------------------------
# Phase 35 图谱构造
# ----------------------------------------------------------------------

def _graph(db, tenant_code="m39", actual_value="2400"):
    t = tenant_service.create_tenant(db, tenant_code, tenant_code.upper())
    tender = models.Tender(tenant_id=t.id, code=f"MT-{tenant_code}",
                          title="比对招标", bid_deadline="2026-11-05 09:00")
    db.add(tender)
    db.commit()
    db.refresh(tender)

    requirement = models.Requirement(tenant_id=t.id, tender_id=tender.id,
                                     name="主频", category="technical")
    db.add(requirement)
    db.commit()
    db.refresh(requirement)

    product = models.CanonicalProduct(tenant_id=t.id, name="核心交换机",
                                      brand="H3C", model="S5500",
                                      created_by="user:1",
                                      created_at="2026-10-24 09:00")
    db.add(product)
    db.commit()
    db.refresh(product)

    spec = models.CanonicalProductSpec(
        tenant_id=t.id, product_id=product.id, requirement_id=requirement.id,
        spec_type="技术", spec_name="主频",
        requirement_value="≥ 2000 MHz", our_value=actual_value)
    # 未关联规格（不应被比对采纳）
    unlinked = models.CanonicalProductSpec(
        tenant_id=t.id, product_id=product.id, requirement_id=None,
        spec_type="技术", spec_name="冗余电源", requirement_value="双电源",
        our_value="双电源")
    db.add_all([spec, unlinked])
    db.commit()
    db.refresh(spec)

    selection = models.ProductSelection(tenant_id=t.id, tender_id=tender.id,
                                        name="比对选型", created_by="user:1",
                                        created_at="2026-10-24 09:00")
    db.add(selection)
    db.commit()
    db.refresh(selection)

    version = models.ProductSelectionVersion(
        tenant_id=t.id, product_selection_id=selection.id, version_no=1,
        status="DRAFT", created_by="user:1", created_at="2026-10-24 09:00")
    db.add(version)
    db.commit()
    db.refresh(version)

    sel_req = models.SelectionRequirement(
        tenant_id=t.id, selection_version_id=version.id,
        tender_requirement_id=requirement.id,
        normalized_requirement="主频 ≥ 2000MHz", required_value="2000",
        unit="mhz", operator=">=", enforcement="HARD", category="技术")
    candidate = models.SelectionCandidate(
        tenant_id=t.id, selection_version_id=version.id,
        canonical_product_id=product.id, source="sourcing",
        product_name="核心交换机", brand="H3C", model="S5500",
        created_by="user:1", created_at="2026-10-24 09:00")
    db.add_all([sel_req, candidate])
    db.commit()
    db.refresh(sel_req)
    db.refresh(candidate)
    return {"tenant": t, "tender": tender, "version": version,
            "requirement": requirement, "sel_req": sel_req,
            "candidate": candidate, "product": product, "spec": spec}


def _setup_actor(api_env, code="m39api"):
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
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id,
                                tenant_user_id=principal.id, role_code="member"))
    role = Role(tenant_id=tenant.id, code=f"{code}-ops", name=code, is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for perm in ("selection.read",):
        rbac_service.assign_permission_to_role(db, role.id, perm)
    org = Organization(tenant_id=tenant.id, code=f"{code}-org", name=code)
    db.add(org)
    db.commit()
    db.refresh(org)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                      user_id=principal.id, role_code=role.code))
    db.commit()
    headers = {"Authorization": f"Bearer {auth['token']}",
               "X-Tenant-ID": str(tenant.id)}
    return client, db, tenant, headers


# ======================================================================
# 服务层
# ======================================================================

class TestEvaluate:

    def test_compliant_case(self, db):
        g = _graph(db, "m39a", actual_value="2400")
        out = svc.evaluate_version(db, g["tenant"].id, g["version"].id)
        assert out["requirements"] == 1 and out["candidates"] == 1
        assert out["pairs"] == 1 and out["advisory_only"] is True
        item = out["items"][0]
        assert item["compliance_status"] == "COMPLIANT"
        assert item["deviation"] is None
        assert item["linked"] is True
        assert item["actual_value"] == "2400"
        assert out["counts"]["COMPLIANT"] == 1

    def test_below_requirement_flags_deviation(self, db):
        g = _graph(db, "m39b", actual_value="1800")
        out = svc.evaluate_version(db, g["tenant"].id, g["version"].id)
        item = out["items"][0]
        assert item["compliance_status"] == "UNKNOWN"   # 引擎保守：严重性交人工
        assert "1800" in (item["deviation"] or "")
        assert "未达要求" in item["suggestion"]

    def test_missing_actual_is_unknown_with_action(self, db):
        g = _graph(db, "m39c", actual_value="")
        out = svc.evaluate_version(db, g["tenant"].id, g["version"].id)
        item = out["items"][0]
        assert item["compliance_status"] == "UNKNOWN"
        assert "缺失" in (item["deviation"] or "")
        assert "补充" in item["suggestion"]

    def test_unlinked_spec_not_guessed(self, db):
        g = _graph(db, "m39d", actual_value="2400")
        svc.evaluate_version(db, g["tenant"].id, g["version"].id)
        # 把需求与 legacy requirement 的显式链断开 → 不再比对任何规格
        g["sel_req"].tender_requirement_id = None
        db.commit()
        out = svc.evaluate_version(db, g["tenant"].id, g["version"].id)
        item = out["items"][0]
        assert item["linked"] is False
        assert item["spec_id"] is None
        assert "未建立" in (item["deviation"] or "")

    def test_advisory_does_not_write_matches(self, db):
        g = _graph(db, "m39e", actual_value="2400")
        svc.evaluate_version(db, g["tenant"].id, g["version"].id)
        count = db.query(models.ProductRequirementMatch).count()
        assert count == 0, "自动比对不得写正式匹配结论"

    def test_cross_tenant_denied(self, db):
        g = _graph(db, "m39f")
        other = tenant_service.create_tenant(db, "m39f2", "M39F2")
        with pytest.raises(svc.MatchTenancyError):
            svc.evaluate_version(db, other.id, g["version"].id)

    def test_resolve_version_for_tender(self, db):
        """寻源/时间控制台只知招标 → 自动定位该招标最新选型版本。"""
        g = _graph(db, "m39r", actual_value="2400")
        resolved = svc.resolve_version_for_tender(
            db, g["tenant"].id, g["tender"].id)
        assert resolved == g["version"].id

        # 再建 v2：应解析到版本号更大的版本
        v2 = models.ProductSelectionVersion(
            tenant_id=g["tenant"].id,
            product_selection_id=g["version"].product_selection_id,
            version_no=2, status="DRAFT", created_by="user:1",
            created_at="2026-10-24 10:00")
        db.add(v2)
        db.commit()
        db.refresh(v2)
        assert svc.resolve_version_for_tender(
            db, g["tenant"].id, g["tender"].id) == v2.id

    def test_resolve_version_missing_raises_404(self, db):
        t = tenant_service.create_tenant(db, "m39r2", "M39R2")
        tender = models.Tender(tenant_id=t.id, code="NO-SEL", title="无选型",
                              bid_deadline="2026-11-05 09:00")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        with pytest.raises(svc.MatchNotFoundError):
            svc.resolve_version_for_tender(db, t.id, tender.id)


class TestAiAssist:

    def test_fallback_is_honest(self, db):
        g = _graph(db, "m39g", actual_value="1800")
        out = svc.ai_assist(db, g["tenant"].id, version_id=g["version"].id,
                            requirement_id=g["sel_req"].id,
                            candidate_id=g["candidate"].id)
        assert out["engine"] == "simulated"
        assert "回退" in out["note"] or "规则化" in out["note"]
        assert out["deterministic_status"] == "UNKNOWN"
        assert out["suggestion"]["verdict"] == "DEVIATION"
        assert out["suggestion"]["actions"]
        assert out["advisory_only"] is True

    def test_missing_pair_404(self, db):
        g = _graph(db, "m39h")
        with pytest.raises(svc.MatchNotFoundError):
            svc.ai_assist(db, g["tenant"].id, version_id=g["version"].id,
                          requirement_id=999999,
                          candidate_id=g["candidate"].id)


# ======================================================================
# HTTP 面
# ======================================================================

class TestMatchApi:

    def test_requires_auth(self, api_env):
        client, _ = api_env
        assert client.post("/api/matches/evaluate", json={}).status_code in (401, 403)

    def test_evaluate_endpoint(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env)
        g = _graph(db, "m39apigraph", actual_value="2400")
        # 用同一租户：把 actor 租户改为图谱租户不现实，改图谱 tenant_id 对齐
        g["version"].tenant_id = tenant.id
        g["sel_req"].tenant_id = tenant.id
        g["candidate"].tenant_id = tenant.id
        g["spec"].tenant_id = tenant.id
        g["product"].tenant_id = tenant.id
        db.commit()

        r = client.post("/api/matches/evaluate", headers=headers,
                        json={"selection_version_id": g["version"].id})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["advisory_only"] is True
        assert body["pairs"] == 1
        assert body["items"][0]["compliance_status"] == "COMPLIANT"

    def test_ai_assist_endpoint_and_audit(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="m39api2")
        g = _graph(db, "m39api2g", actual_value="1800")
        for key in ("version", "sel_req", "candidate", "spec", "product"):
            g[key].tenant_id = tenant.id
        db.commit()

        r = client.post("/api/matches/ai-assist", headers=headers, json={
            "selection_version_id": g["version"].id,
            "requirement_id": g["sel_req"].id,
            "candidate_id": g["candidate"].id,
        })
        assert r.status_code == 200, r.text
        assert r.json()["engine"] in ("llm", "simulated")
        rows = db.execute(text(
            "SELECT action FROM audit_logs WHERE tenant_id=:t AND "
            "entity_type='product_match'"), {"t": tenant.id}).fetchall()
        assert any(r0[0] == "ai_assist" for r0 in rows), rows

    def test_permission_denied(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="m39noro")
        db.query(Role).filter(Role.tenant_id == tenant.id).delete()
        db.commit()
        r = client.post("/api/matches/evaluate", headers=headers,
                        json={"selection_version_id": 1})
        assert r.status_code == 403

    def test_cross_tenant_and_bad_payload(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="m39x")
        g = _graph(db, "m39other")     # 另一个租户的版本
        r = client.post("/api/matches/evaluate", headers=headers,
                        json={"selection_version_id": g["version"].id})
        assert r.status_code == 404
        assert client.post("/api/matches/evaluate", headers=headers,
                           json={"selection_version_id": "abc"}).status_code == 400
        assert client.post("/api/matches/evaluate", headers=headers,
                           json=["x"]).status_code == 400
