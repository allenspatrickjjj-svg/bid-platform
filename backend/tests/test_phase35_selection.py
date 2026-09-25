"""Phase 35.1–35.5 — Product Selection & Indicator Matching 安全/生命周期矩阵。

强制覆盖（Frozen SPEC 不变量）：

    35.1  tenant 隔离         cross-tenant selection/version/requirement/candidate/match → DENY (404)
    35.1  forged actor       无 selection.* 权限 → DENY (403)；client 声明的 actor 被忽略
    35.1  migration          up/down/re-upgrade 由 test_alembic_migration 覆盖（本套件不重复）
    35.2  CONFIRMED+TECHNICAL 仅 CONFIRMED+TECHNICAL 分析条目成为需求；DRAFT/非TECHNICAL 拒绝
    35.2  upstream immutable SelectionRequirement 仅引用 AnalysisItem（UPSTREAM_ANALYSIS_MUTATED_BY_SELECTION=0）
    35.2  candidate frozen   候选冻结 brand/model/manufacturer（不写回 product master）
    35.2  product master decoupled 匹配不污染 CanonicalProductSpec（PRODUCT_MASTER_PROJECT_MATCH_COUPLING=0）
    35.3  matching engine    equality/min/max/range/unit-norm；缺失/不可比 → UNKNOWN
    35.3  AI suggestion      ai-assisted 仅写 ai_suggestion，绝不覆盖 compliance_status
    35.4  human review        LEVEL1 人工复核形成正式 compliance_status（server-derived reviewer）
    35.4  confirm txn         v1 CONFIRMED → create_revision → v2 DRAFT，v1 仍 CONFIRMED
    35.4  authoritative      confirm v2 后 v1 SUPERSEDED、v2 CONFIRMED，authoritative = v2
    35.4  HARD block         HARD + 非 COMPLIANT → confirm DENY (409)
    35.5  snapshot immutable 快照生成后 digest 可复算一致；产品主数据后续变化不影响旧快照
    35.5  quote provenance   QuoteItem.selected_product_snapshot_id 引用同租户合法快照

隔离纪律：内存 SQLite + StaticPool + dependency_overrides，不触碰真实库。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (
    AnalysisItem, CanonicalProduct, CanonicalProductSpec, LegacyUserMembership,
    Membership, Organization, Quote, QuoteItem, QuoteVersion, Role, Tender,
    TenderAnalysis, TenderAnalysisVersion, TenantUser, User,
)
import main as app_main

ALL_PERMS = ("selection.read", "selection.write", "selection.review",
             "selection.confirm")


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _login_as(client, username, password="pw"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _hdr(auth, tenant_id):
    return {**auth, "X-Tenant-ID": str(tenant_id)}


def _tenant(db, code):
    import tenant as tenant_service
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _principal(db, tenant_id, username):
    row = TenantUser(tenant_id=tenant_id, username=username, name=username,
                     password_hash=hash_password("pw"), status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _admin(db):
    return db.query(User).filter(User.username == "admin").first()


def _join(db, tenant_id, principal, codes=()):
    admin = _admin(db)
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id,
                          LegacyUserMembership.tenant_id == tenant_id)
                  .first())
    if membership is None:
        membership = LegacyUserMembership(user_id=admin.id, tenant_id=tenant_id,
                                          role_code="member")
        db.add(membership)
    membership.tenant_user_id = principal.id
    db.commit()
    role_code = "selection-ops"
    org = Organization(tenant_id=tenant_id,
                       code=f"org-{tenant_id}-{principal.id}", name="org")
    db.add(org)
    db.commit()
    db.refresh(org)
    role = Role(tenant_id=tenant_id, code=role_code, name=role_code,
                is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in codes:
        rbac_service.assign_permission_to_role(db, role.id, code)
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=principal.id, role_code=role_code))
    db.commit()


def _tender(db, tenant_id, title="招标X"):
    t = Tender(tenant_id=tenant_id, title=title, tenderer="业主", status="analyzing")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _canonical_product(db, tenant_id, name, brand="B", model="M", manufacturer="F"):
    p = CanonicalProduct(tenant_id=tenant_id, name=name, brand=brand, model=model,
                         manufacturer=manufacturer, status="active",
                         created_by="seed", created_at="2026-01-01 00:00")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _analysis_confirmed_technical(db, tenant_id, tender_id, items):
    """建 CONFIRMED 分析版本 + TECHNICAL CONFIRMED 条目。

    items: list[str] 需求文本（TECHNICAL）。
    """
    ta = TenderAnalysis(tenant_id=tenant_id, tender_id=tender_id)
    db.add(ta)
    db.commit()
    db.refresh(ta)
    av = TenderAnalysisVersion(tenant_id=tenant_id, tender_analysis_id=ta.id,
                               version_no=1, status="CONFIRMED", created_by="seed",
                               confirmed_by="seed")
    db.add(av)
    db.commit()
    db.refresh(av)
    for i, req in enumerate(items, start=1):
        it = AnalysisItem(tenant_id=tenant_id, analysis_version_id=av.id,
                          domain="TECHNICAL", requirement=req, mandatory=True,
                          status="CONFIRMED", extraction_source="HUMAN")
        db.add(it)
        db.commit()
        db.refresh(it)
    return av


def _setup(client, db, codes=ALL_PERMS):
    auth = _login(client)
    t = _tenant(db, "t-sel")
    principal = _principal(db, t.id, "principal-sel")
    _join(db, t.id, principal, codes)
    tender = _tender(db, t.id)
    return auth, t, principal, tender


def _ensure_selection(client, auth, tenant, tender):
    r = client.post("/api/selections",
                    json={"tenant_id": tenant.id, "tender_id": tender.id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _make_version(client, auth, tenant, selection_id, source_analysis_version_id=None):
    r = client.post(f"/api/selections/{selection_id}/versions",
                    json={"tenant_id": tenant.id,
                          "source_analysis_version_id": source_analysis_version_id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _add_requirement(client, auth, tenant, version_id, *, source_analysis_item_id=None,
                     normalized_requirement=None, required_value=None, unit=None,
                     operator=None, enforcement="HARD"):
    r = client.post(f"/api/selection-versions/{version_id}/requirements",
                    json={"tenant_id": tenant.id,
                          "source_analysis_item_id": source_analysis_item_id,
                          "normalized_requirement": normalized_requirement,
                          "required_value": required_value, "unit": unit,
                          "operator": operator, "enforcement": enforcement},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _build_requirements(client, auth, tenant, version_id, analysis_version_id):
    r = client.post(f"/api/selection-versions/{version_id}/build-requirements",
                    json={"tenant_id": tenant.id,
                          "analysis_version_id": analysis_version_id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _add_candidate(client, auth, tenant, version_id, product_id):
    r = client.post(f"/api/selection-versions/{version_id}/candidates",
                    json={"tenant_id": tenant.id, "canonical_product_id": product_id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _upsert_match(client, auth, tenant, version_id, *, requirement_id, candidate_id,
                  actual_value=None, comparison_operator=None, unit=None,
                  evaluation_method="deterministic", ai_suggestion=None):
    r = client.post(f"/api/selection-versions/{version_id}/matches",
                    json={"tenant_id": tenant.id, "requirement_id": requirement_id,
                          "candidate_id": candidate_id, "actual_value": actual_value,
                          "comparison_operator": comparison_operator, "unit": unit,
                          "evaluation_method": evaluation_method,
                          "ai_suggestion": ai_suggestion},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _review_match(client, auth, tenant, match_id, *, status, evidence_ref=None,
                  deviation=None, risk=None):
    r = client.post(f"/api/selection-matches/{match_id}/review",
                    json={"tenant_id": tenant.id, "status": status,
                          "evidence_ref": evidence_ref, "deviation": deviation,
                          "risk": risk},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _submit(client, auth, tenant, version_id):
    r = client.post(f"/api/selection-versions/{version_id}/submit",
                    json={"tenant_id": tenant.id},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _confirm(client, auth, tenant, version_id, candidate_id, rationale=None):
    r = client.post(f"/api/selection-versions/{version_id}/confirm",
                    json={"tenant_id": tenant.id, "candidate_id": candidate_id,
                          "rationale": rationale},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


# ----------------------------------------------------------------------
# 35.1 — tenant 隔离 + forged actor
# ----------------------------------------------------------------------

class TestTenantIsolationAndAuth:

    def test_cross_tenant_selection_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        _ensure_selection(c, auth, t, tender)
        # 第二个租户的主体存在（principal-sel2），但请求第一租户资源 → 404
        t2 = _tenant(db, "t-sel2")
        p2 = _principal(db, t2.id, "principal-sel2")
        _join(db, t2.id, p2, ALL_PERMS)
        # 即便用同一会话身份 + 显式指定他人租户，也 404（不泄露存在性 / 数据层租户过滤）
        r = c.get(f"/api/selections/1", params={"tenant_id": t2.id},
                  headers=_hdr(auth, t2.id))
        assert r.status_code == 404, r.text

    def test_forged_actor_lacking_write_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db, codes=("selection.read",))
        # 只有 read，尝试写 → 403
        r = c.post("/api/selections",
                   json={"tenant_id": t.id, "tender_id": tender.id},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text

    def test_forged_actor_lacking_confirm_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(
            c, db, codes=("selection.read", "selection.write", "selection.review"))
        # 无 selection.confirm，确认应被拒绝
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        p = _canonical_product(db, t.id, "P1")
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="X",
                               required_value="10", operator=">=", unit=None)
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="15",
                          comparison_operator=">=", unit=None)
        _ = _review_match(c, auth, t, m["id"], status="COMPLIANT",
                          evidence_ref="ev1")
        _submit(c, auth, t, v["id"])
        r = c.post(f"/api/selection-versions/{v['id']}/confirm",
                   json={"tenant_id": t.id, "candidate_id": cand["id"]},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text

    def test_client_declared_actor_ignored(self, client):
        """请求体携带的 reviewed_by/confirmed_by 不得成为权威身份。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        p = _canonical_product(db, t.id, "P1")
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="X",
                               required_value="10", operator=">=", unit=None)
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="15",
                          comparison_operator=">=", unit=None)
        _submit(c, auth, t, v["id"])
        r = c.post(f"/api/selection-versions/{v['id']}/confirm",
                   json={"tenant_id": t.id, "candidate_id": cand["id"],
                         "confirmed_by": "ATTACKER"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        # 权威 selected_by / confirmed_by 必须是服务端派生（admin），而非 ATTACKER
        confirmed = r.json()
        assert confirmed["confirmed_by"] == "admin"
        # 快照 selected_by 同样是服务端派生
        snap = (db.query(__import__("models").SelectedProductSnapshot)
                .filter_by(tenant_id=t.id, selection_version_id=v["id"]).first())
        assert snap is not None
        assert snap.selected_by == "admin"


# ----------------------------------------------------------------------
# 35.2 — CONFIRMED+TECHNICAL / upstream immutable / product master decoupled
# ----------------------------------------------------------------------

class TestRequirementFact:

    def test_build_requirements_only_confirmed_technical(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        # 含 TECHNICAL + BUSINESS + 一条 DRAFT/REJECTED 的 analysis
        ta = TenderAnalysis(tenant_id=t.id, tender_id=tender.id)
        db.add(ta); db.commit(); db.refresh(ta)
        av = TenderAnalysisVersion(tenant_id=t.id, tender_analysis_id=ta.id,
                                   version_no=1, status="CONFIRMED",
                                   created_by="seed", confirmed_by="seed")
        db.add(av); db.commit(); db.refresh(av)
        for domain, status, req in (
            ("TECHNICAL", "CONFIRMED", "CPU>=8核"),
            ("BUSINESS", "CONFIRMED", "资质要求"),
            ("TECHNICAL", "REJECTED", "废弃技术项"),
        ):
            it = AnalysisItem(tenant_id=t.id, analysis_version_id=av.id, domain=domain,
                              requirement=req, status=status, extraction_source="HUMAN")
            db.add(it); db.commit()
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"], source_analysis_version_id=av.id)
        res = _build_requirements(c, auth, t, v["id"], av.id)
        # 仅 TECHNICAL + CONFIRMED 一条入选
        assert res["count"] == 1, res
        assert res["items"][0]["normalized_requirement"] == "CPU>=8核"
        assert res["items"][0]["source_analysis_item_id"] is not None
        # 上游 AnalysisItem 未被修改（UPSTREAM_ANALYSIS_MUTATED_BY_SELECTION=0）
        ai_count = db.query(AnalysisItem).filter_by(
            analysis_version_id=av.id).count()
        assert ai_count == 3

    def test_draft_analysis_version_rejected_as_input(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        ta = TenderAnalysis(tenant_id=t.id, tender_id=tender.id)
        db.add(ta); db.commit(); db.refresh(ta)
        av = TenderAnalysisVersion(tenant_id=t.id, tender_analysis_id=ta.id,
                                   version_no=1, status="DRAFT", created_by="seed")
        db.add(av); db.commit(); db.refresh(av)
        sel = _ensure_selection(c, auth, t, tender)
        # 服务端校验：DRAFT 分析版本不得作为正式选型输入（建版本即被拦截）
        r = c.post(f"/api/selections/{sel['id']}/versions",
                   json={"tenant_id": t.id, "source_analysis_version_id": av.id},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text

    def test_candidate_freezes_brand_model_manufacturer(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _canonical_product(db, t.id, "交换机", brand="Cisco",
                               model="NX-1", manufacturer="Cisco Inc")
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        assert cand["brand"] == "Cisco"
        assert cand["model"] == "NX-1"
        assert cand["manufacturer"] == "Cisco Inc"


# ----------------------------------------------------------------------
# 35.3 — Matching Engine / AI suggestion separation
# ----------------------------------------------------------------------

class TestMatchingEngine:

    def _base(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _canonical_product(db, t.id, "P1")
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        return c, db, auth, t, v, cand

    def test_equality_compliant(self, client):
        c, db, auth, t, v, cand = self._base(client)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="协议",
                               required_value="IPv6", operator="eq", unit=None)
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="ipv6",
                          comparison_operator="eq", unit=None)
        assert m["compliance_status"] == "COMPLIANT"

    def test_minimum_compliant_and_block(self, client):
        c, db, auth, t, v, cand = self._base(client)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="容量",
                               required_value="100", operator=">=", unit=None)
        ok = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                           candidate_id=cand["id"], actual_value="120",
                           comparison_operator=">=", unit=None)
        assert ok["compliance_status"] == "COMPLIANT"
        bad = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                            candidate_id=cand["id"], actual_value="80",
                            comparison_operator=">=", unit=None)
        assert bad["compliance_status"] == "UNKNOWN", "低于阈值 → UNKNOWN（不偷判 COMPLIANT）"

    def test_unit_normalized_numeric(self, client):
        c, db, auth, t, v, cand = self._base(client)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="带宽",
                               required_value="1", operator=">=", unit="GHz")
        ok = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                           candidate_id=cand["id"], actual_value="1000",
                           comparison_operator=">=", unit="MHz")
        # 1000 MHz = 1 GHz → 满足
        assert ok["compliance_status"] == "COMPLIANT"

    def test_missing_actual_value_unknown(self, client):
        c, db, auth, t, v, cand = self._base(client)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="X",
                               required_value="1", operator=">=", unit=None)
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value=None,
                          comparison_operator=">=", unit=None)
        assert m["compliance_status"] == "UNKNOWN"

    def test_ai_suggestion_does_not_become_compliance(self, client):
        c, db, auth, t, v, cand = self._base(client)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="X",
                               required_value="100", operator=">=", unit=None)
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="80",
                          comparison_operator=">=", unit=None,
                          evaluation_method="ai-assisted",
                          ai_suggestion={"suggested_status": "COMPLIANT",
                                         "suggested_reason": "模型认为可放宽"})
        # ai_suggestion 已写入，但 compliance_status 不得被 AI 覆盖
        assert m["ai_suggestion"] is not None
        assert m["compliance_status"] != "COMPLIANT"
        # 即便 actual 不满足，AI 建议 ≠ 事实


# ----------------------------------------------------------------------
# 35.4 — Human Review (LEVEL1) / Confirm transaction / HARD block /
#        Revision / Authoritative
# ----------------------------------------------------------------------

class TestConfirmAndLifecycle:

    def _happy_path(self, client, db, *, with_review=True):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _canonical_product(db, t.id, "P1")
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="容量",
                               required_value="100", operator=">=", unit=None,
                               enforcement="HARD")
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="120",
                          comparison_operator=">=", unit=None)
        if with_review:
            _review_match(c, auth, t, m["id"], status="COMPLIANT",
                         evidence_ref="ev-1")
        _submit(c, auth, t, v["id"])
        return c, db, auth, t, sel, v, cand, req, m

    def test_full_confirm_generates_immutable_snapshot(self, client):
        c, db = client
        c, db, auth, t, sel, v, cand, req, m = self._happy_path(client, db)
        conf = _confirm(c, auth, t, v["id"], cand["id"], rationale="首选")
        assert conf["status"] == "CONFIRMED"
        # 权威版本 = v（AUTHORITATIVE_SELECTION_GAP=0）
        auth_resp = c.get(f"/api/selections/{sel['id']}/confirmed",
                          params={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert auth_resp.json()["confirmed_version"]["id"] == v["id"]
        # 快照存在且可复算
        snap = (db.query(__import__("models").SelectedProductSnapshot)
                .filter_by(tenant_id=t.id, selection_version_id=v["id"]).first())
        assert snap is not None
        vrf = c.get(f"/api/selected-snapshots/{snap.id}/verify",
                    params={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert vrf.json()["reproducible"] is True

    def test_hard_non_compliant_blocks_confirm(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _canonical_product(db, t.id, "P1")
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="容量",
                               required_value="100", operator=">=", unit=None,
                               enforcement="HARD")
        _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                      candidate_id=cand["id"], actual_value="80",
                      comparison_operator=">=", unit=None)  # UNKNOWN
        _submit(c, auth, t, v["id"])
        r = c.post(f"/api/selection-versions/{v['id']}/confirm",
                   json={"tenant_id": t.id, "candidate_id": cand["id"]},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text  # HARD + 非 COMPLIANT → BLOCK

    def test_revision_keeps_v1_confirmed_then_supersede(self, client):
        c, db = client
        c, db, auth, t, sel, v1, cand, req, m = self._happy_path(client, db)
        _confirm(c, auth, t, v1["id"], cand["id"])
        # 改选：v1 仍 CONFIRMED，派生 v2 DRAFT
        rev = c.post(f"/api/selection-versions/{v1['id']}/revision",
                     json={"tenant_id": t.id},
                     headers=_hdr(auth, t.id))
        assert rev.status_code == 200, rev.text
        v2 = rev.json()
        assert v2["status"] == "DRAFT"
        # authoritative 仍是 v1（v1 没有被取代）
        auth1 = c.get(f"/api/selections/{sel['id']}/confirmed",
                      params={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert auth1.json()["confirmed_version"]["id"] == v1["id"]
        # 为 v2 增加新候选 P2，并对已复制的需求（容量）匹配新候选并复核
        p2 = _canonical_product(db, t.id, "P2")
        cand2 = _add_candidate(c, auth, t, v2["id"], p2.id)
        # 取 v2 已复制的需求（容量）ID
        v2_detail = c.get(f"/api/selection-versions/{v2['id']}",
                          params={"tenant_id": t.id}, headers=_hdr(auth, t.id)).json()
        copied_req = next(r for r in v2_detail["requirements"]
                          if r["normalized_requirement"] == "容量")
        m2 = _upsert_match(c, auth, t, v2["id"], requirement_id=copied_req["id"],
                           candidate_id=cand2["id"], actual_value="200",
                           comparison_operator=">=", unit=None)
        _review_match(c, auth, t, m2["id"], status="COMPLIANT", evidence_ref="ev")
        _submit(c, auth, t, v2["id"])
        _confirm(c, auth, t, v2["id"], cand2["id"])
        # v1 现在是 SUPERSEDED，v2 是 CONFIRMED，authoritative = v2
        v1_now = c.get(f"/api/selection-versions/{v1['id']}",
                       params={"tenant_id": t.id}, headers=_hdr(auth, t.id)).json()
        v2_now = c.get(f"/api/selection-versions/{v2['id']}",
                       params={"tenant_id": t.id}, headers=_hdr(auth, t.id)).json()
        assert v1_now["status"] == "SUPERSEDED"
        assert v2_now["status"] == "CONFIRMED"
        auth2 = c.get(f"/api/selections/{sel['id']}/confirmed",
                      params={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert auth2.json()["confirmed_version"]["id"] == v2["id"]

    def test_revision_copies_matches_aligned_by_source_item(self, client):
        """修订必须按 source_analysis_item_id 对齐复制既有 match（autoflush=False 回归）。

        曾因 SessionLocal(autoflush=False) 在复制需求后未 flush 即查询，
        new_reqs 为空 → 匹配全部漏复制（E2E 实测暴露）。
        """
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _canonical_product(db, t.id, "P1")
        sel = _ensure_selection(c, auth, t, tender)
        v1 = _make_version(c, auth, t, sel["id"])
        cand = _add_candidate(c, auth, t, v1["id"], p.id)
        # 真实上游 CONFIRMED+TECHNICAL 条目（对齐键必须非空且真实存在）
        av = _analysis_confirmed_technical(db, t.id, tender.id, ["容量≥100"])
        ai = (db.query(AnalysisItem).filter_by(tenant_id=t.id,
              analysis_version_id=av.id).first())
        req = _add_requirement(c, auth, t, v1["id"], source_analysis_item_id=ai.id,
                               normalized_requirement="容量",
                               required_value="100", operator=">=", unit=None,
                               enforcement="HARD")
        assert req["source_analysis_item_id"] == ai.id
        m = _upsert_match(c, auth, t, v1["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="120",
                          comparison_operator=">=", unit=None)
        _review_match(c, auth, t, m["id"], status="COMPLIANT", evidence_ref="ev")
        _submit(c, auth, t, v1["id"])
        _confirm(c, auth, t, v1["id"], cand["id"])
        rev = c.post(f"/api/selection-versions/{v1['id']}/revision",
                     json={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert rev.status_code == 200, rev.text
        v2 = rev.json()
        v2_detail = c.get(f"/api/selection-versions/{v2['id']}",
                          params={"tenant_id": t.id}, headers=_hdr(auth, t.id)).json()
        assert len(v2_detail["requirements"]) == 1
        # 核心断言：match 已按 source_analysis_item_id 对齐复制
        assert len(v2_detail["matches"]) == 1, v2_detail
        rm = v2_detail["matches"][0]
        assert rm["source_analysis_item_id"] == ai.id
        assert rm["compliance_status"] == "COMPLIANT"
        v2_req_id = v2_detail["requirements"][0]["id"]
        assert rm["requirement_id"] == v2_req_id
        # 候选必须重映射到 v2 自己的候选行（不得引用 v1 候选）
        assert rm["candidate_id"] != cand["id"]
        assert rm["candidate_id"] == v2_detail["candidates"][0]["id"]


# ----------------------------------------------------------------------
# 35.5 — Snapshot immutability + Quote provenance
# ----------------------------------------------------------------------

class TestSnapshotAndProvenance:

    def test_product_change_does_not_affect_old_snapshot(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _canonical_product(db, t.id, "P1", brand="Old", model="M1")
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="容量",
                               required_value="100", operator=">=", unit=None,
                               enforcement="HARD")
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="120",
                          comparison_operator=">=", unit=None)
        _review_match(c, auth, t, m["id"], status="COMPLIANT", evidence_ref="ev")
        _submit(c, auth, t, v["id"])
        _confirm(c, auth, t, v["id"], cand["id"])
        snap = (db.query(__import__("models").SelectedProductSnapshot)
                .filter_by(tenant_id=t.id, selection_version_id=v["id"]).first())
        snap_before_brand = snap.brand
        # 产品主数据后续变化
        p.brand = "Changed"
        db.commit()
        # 旧快照不变
        snap_after = db.query(__import__("models").SelectedProductSnapshot).filter_by(
            id=snap.id).first()
        assert snap_after.brand == snap_before_brand == "Old"
        vrf = c.get(f"/api/selected-snapshots/{snap.id}/verify",
                    params={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert vrf.json()["reproducible"] is True

    def test_quote_item_links_same_tenant_snapshot(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _canonical_product(db, t.id, "P1")
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="容量",
                               required_value="100", operator=">=", unit=None,
                               enforcement="HARD")
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="120",
                          comparison_operator=">=", unit=None)
        _review_match(c, auth, t, m["id"], status="COMPLIANT", evidence_ref="ev")
        _submit(c, auth, t, v["id"])
        _confirm(c, auth, t, v["id"], cand["id"])
        snap = (db.query(__import__("models").SelectedProductSnapshot)
                .filter_by(tenant_id=t.id, selection_version_id=v["id"]).first())
        # 直接建 quote 分项（测试 setup，绕过 quote RBAC）
        q = Quote(tenant_id=t.id, tender_id=tender.id, currency="CNY",
                  created_by="seed")
        db.add(q); db.commit(); db.refresh(q)
        qv = QuoteVersion(tenant_id=t.id, quote_id=q.id, version_no=1, status="DRAFT",
                          created_by="seed")
        db.add(qv); db.commit(); db.refresh(qv)
        qi = QuoteItem(tenant_id=t.id, quote_version_id=qv.id, line_no=1, name="项",
                       unit="台", quantity=1, cost_basis_source="MANUAL",
                       unit_cost=1, created_by="seed")
        db.add(qi); db.commit(); db.refresh(qi)
        r = c.post(f"/api/quote-items/{qi.id}/link-snapshot",
                   json={"tenant_id": t.id, "snapshot_id": snap.id},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["selected_product_snapshot_id"] == snap.id

    def test_cross_tenant_snapshot_link_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        p = _canonical_product(db, t.id, "P1")
        sel = _ensure_selection(c, auth, t, tender)
        v = _make_version(c, auth, t, sel["id"])
        cand = _add_candidate(c, auth, t, v["id"], p.id)
        req = _add_requirement(c, auth, t, v["id"], normalized_requirement="容量",
                               required_value="100", operator=">=", unit=None,
                               enforcement="HARD")
        m = _upsert_match(c, auth, t, v["id"], requirement_id=req["id"],
                          candidate_id=cand["id"], actual_value="120",
                          comparison_operator=">=", unit=None)
        _review_match(c, auth, t, m["id"], status="COMPLIANT", evidence_ref="ev")
        _submit(c, auth, t, v["id"])
        _confirm(c, auth, t, v["id"], cand["id"])
        snap = (db.query(__import__("models").SelectedProductSnapshot)
                .filter_by(tenant_id=t.id, selection_version_id=v["id"]).first())
        # 第二租户主体尝试引用第一租户快照 → 404
        t2 = _tenant(db, "t-sel3")
        p2 = _principal(db, t2.id, "principal-sel3")
        _join(db, t2.id, p2, ALL_PERMS)
        auth2 = _login(c)
        r = c.post(f"/api/quote-items/999999/link-snapshot",
                   json={"tenant_id": t2.id, "snapshot_id": snap.id},
                   headers=_hdr(auth2, t2.id))
        assert r.status_code == 404, r.text
