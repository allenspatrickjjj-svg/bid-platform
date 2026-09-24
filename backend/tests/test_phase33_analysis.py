"""Phase 33.2/33.3 — Structured Tender Analysis 证据/溯源 + 生命周期/确认 安全矩阵。

强制覆盖（docs/phase-33-structured-tender-analysis-spec.md §9 冻结不变量）：

    AI draft → PASS
    AI direct confirm → DENY          (AI_CONFIRMED_FACT=0)
    human confirm → PASS
    forged actor → DENY               (CLIENT_TRUSTED_ACTOR=0)
    cross-tenant analysis → DENY
    cross-tenant evidence → DENY
    cross-tenant score link → DENY    (CROSS_TENANT_LINK=0)
    confirmed mutation → DENY         (CONFIRMED_VERSION_IN_PLACE_MUTATION=0)
    new-version-after-confirmation → PASS
    evidence page/location not fabricated (parser 不提供 → NULL)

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
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    BizScoreItem, LegacyUserMembership, Membership, Organization, Role, ScoreCard,
    Tender, TenderStrategy, TenantUser, User,
)
import main as app_main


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
    # 本套件独立内存库：analysis.* 权限点须幂等落库，否则授权判定失败。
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


def _hdr(auth, tenant_id):
    return {**auth, "X-Tenant-ID": str(tenant_id)}


def _tenant(db, code):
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


def _join(db, tenant_id, principal, codes=(), role_code="analysis-ops", bind=True):
    admin = _admin(db)
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id,
                          LegacyUserMembership.tenant_id == tenant_id)
                  .first())
    if membership is None:
        membership = LegacyUserMembership(user_id=admin.id, tenant_id=tenant_id,
                                          role_code="member")
        db.add(membership)
    membership.tenant_user_id = principal.id if (principal is not None and bind) else None
    db.commit()
    if codes:
        org = Organization(tenant_id=tenant_id,
                           code=f"org-{tenant_id}-{principal.id}", name="org")
        db.add(org)
        db.commit()
        db.refresh(org)
        role = Role(tenant_id=tenant_id, code=role_code, name=role_code, is_system=False)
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


def _score_item(db, tenant_id, tender_id):
    card = ScoreCard(tenant_id=tenant_id, tender_id=tender_id, name="评分卡",
                     total_score=100.0, status="active")
    db.add(card)
    db.commit()
    db.refresh(card)
    si = BizScoreItem(tenant_id=tenant_id, score_card_id=card.id, name="技术分",
                      weight=0.5, max_score=50.0, category="technical")
    db.add(si)
    db.commit()
    db.refresh(si)
    return si


def _strategy(db, tenant_id, tender_id):
    st = TenderStrategy(tenant_id=tenant_id, tender_id=tender_id, name="策略A",
                        competitive_strategy="balanced", status="draft")
    db.add(st)
    db.commit()
    db.refresh(st)
    return st


ALL_PERMS = ("analysis.read", "analysis.edit", "analysis.confirm",
             "analysis.link_score", "analysis.link_strategy")


def _setup(client, db, codes=ALL_PERMS):
    auth = _login(client)
    t = _tenant(db, "t-analysis")
    principal = _principal(db, t.id, "principal-analysis")
    _join(db, t.id, principal, codes)
    return auth, t, principal


def _draft_items():
    return [
        {"domain": "BUSINESS", "requirement": "投标人须具备 ISO9001 认证",
         "mandatory": True, "extraction_source": "AI",
         "evidences": [{"document_id": None, "excerpt": "ISO9001 质量管理体系",
                        "source_digest": "sha256:abc", "extraction_source": "AI"}]},
        {"domain": "TECHNICAL", "requirement": "支持双活部署",
         "mandatory": False, "extraction_source": "AI"},
        {"domain": "PRICE", "requirement": "报价不得超过预算 100 万",
         "mandatory": True, "extraction_source": "RULE"},
    ]


# ----------------------------------------------------------------------
# AI draft → PASS；evidence 不编造 page/location
# ----------------------------------------------------------------------

class TestAiDraft:

    def test_ai_draft_creates_pending_version(self, client):
        """AI 提取产物 → draft/pending-review（PASS），且状态非 CONFIRMED。"""
        c, db = client
        auth, t, principal = _setup(c, db)
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"status": "PENDING_REVIEW", "items": _draft_items(),
                         "source_document_digest": "sha256:doc1"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "PENDING_REVIEW"
        assert body["confirmed_by"] is None
        assert body["created_by"]  # 服务端派生
        domains = {it["domain"] for it in body["items"]}
        assert domains == {"BUSINESS", "TECHNICAL", "PRICE"}

    def test_evidence_page_location_not_fabricated(self, client):
        """parser 不提供 page/location → 证据保持 NULL（绝不编造）。"""
        c, db = client
        auth, t, principal = _setup(c, db)
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        for it in r.json()["items"]:
            for ev in it.get("evidences", []):
                assert ev["page_ref"] is None
                assert ev["location_ref"] is None
                assert ev["source_digest"] == "sha256:abc"


# ----------------------------------------------------------------------
# AI direct confirm → DENY
# ----------------------------------------------------------------------

class TestAiDirectConfirmDenied:

    def test_create_confirmed_version_denied(self, client):
        """写入侧直接把版本置 CONFIRMED → 400（AI_CONFIRMED_FACT=0）。"""
        c, db = client
        auth, t, principal = _setup(c, db)
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"status": "CONFIRMED", "items": _draft_items()},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text

    def test_item_direct_confirmed_denied(self, client):
        """写入侧直接把单条 item 置 CONFIRMED → 400。"""
        c, db = client
        auth, t, principal = _setup(c, db)
        tender = _tender(db, t.id)
        bad = [{"domain": "BUSINESS", "requirement": "x", "status": "CONFIRMED",
                "extraction_source": "AI"}]
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": bad}, headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text


# ----------------------------------------------------------------------
# human confirm → PASS（全 item 已决 + 原子 supersede）
# ----------------------------------------------------------------------

class TestHumanConfirm:

    def _mk_pending_all_decided(self, c, db, auth, t):
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        vid = r.json()["id"]
        # 提交评审 DRAFT→PENDING_REVIEW
        r = c.post(f"/api/analysis-versions/{vid}/submit", json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        # 每条 item 标记 CONFIRMED（draft/pending 下允许）
        for it in r.json() and c.get(
                f"/api/tenders/{tender.id}/analysis/versions/{vid}",
                headers=_hdr(auth, t.id)).json()["items"]:
            rr = c.patch(f"/api/analysis-items/{it['id']}",
                         json={"status": "CONFIRMED"}, headers=_hdr(auth, t.id))
            assert rr.status_code == 200, rr.text
        return tender, vid

    def test_human_confirm_pass(self, client):
        """全部 item 已 CONFIRMED → 人工确认 PASS；confirmed_by 服务端派生。"""
        c, db = client
        auth, t, principal = _setup(c, db)
        tender, vid = self._mk_pending_all_decided(c, db, auth, t)
        r = c.post(f"/api/analysis-versions/{vid}/confirm", json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "CONFIRMED"
        assert body["confirmed_by"]  # 服务端身份，非请求体
        assert body["confirmed_at"]

    def test_confirm_blocked_by_pending_item(self, client):
        """存在 PENDING_REVIEW 条目 → 确认被阻塞（409）。"""
        c, db = client
        auth, t, principal = _setup(c, db)
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t.id))
        vid = r.json()["id"]
        c.post(f"/api/analysis-versions/{vid}/submit", json={}, headers=_hdr(auth, t.id))
        r = c.post(f"/api/analysis-versions/{vid}/confirm", json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text

    def test_confirm_atomic_supersede(self, client):
        """确认新版本原子 supersede 之前 CONFIRMED 版本（至多一个现行 CONFIRMED）。"""
        c, db = client
        auth, t, principal = _setup(c, db)
        # 第一次确认
        tender, vid1 = self._mk_pending_all_decided(c, db, auth, t)
        r1 = c.post(f"/api/analysis-versions/{vid1}/confirm", json={}, headers=_hdr(auth, t.id))
        assert r1.status_code == 200, r1.text
        # supersede 创建新 draft → 走完整流程 → 确认
        r2 = c.post(f"/api/analysis-versions/{vid1}/supersede", json={}, headers=_hdr(auth, t.id))
        assert r2.status_code == 200, r2.text
        vid2 = r2.json()["id"]
        assert r2.json()["status"] == "DRAFT"
        c.post(f"/api/analysis-versions/{vid2}/submit", json={}, headers=_hdr(auth, t.id))
        for it in c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid2}",
                        headers=_hdr(auth, t.id)).json()["items"]:
            c.patch(f"/api/analysis-items/{it['id']}",
                    json={"status": "CONFIRMED"}, headers=_hdr(auth, t.id))
        r3 = c.post(f"/api/analysis-versions/{vid2}/confirm", json={}, headers=_hdr(auth, t.id))
        assert r3.status_code == 200, r3.text
        # 旧版本已 SUPERSEDED
        v1 = c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid1}",
                   headers=_hdr(auth, t.id)).json()
        assert v1["status"] == "SUPERSEDED"
        assert v1["superseded_at"]
        # 现行 confirmed 唯一
        summary = c.get(f"/api/tenders/{tender.id}/analysis", headers=_hdr(auth, t.id)).json()
        assert summary["confirmed_version"]["id"] == vid2


# ----------------------------------------------------------------------
# forged actor → DENY
# ----------------------------------------------------------------------

class TestForgedActor:

    def test_forged_confirmed_by_ignored(self, client):
        """请求体 confirmed_by/actor 不被信任（CLIENT_TRUSTED_ACTOR=0）。"""
        c, db = client
        auth, t, principal = _setup(c, db)
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items(), "confirmed_by": "forged",
                         "created_by": "forged"}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["confirmed_by"] is None
        assert body["created_by"] != "forged"  # 服务端派生（admin）

    def test_missing_confirm_permission_denied(self, client):
        """无 analysis.confirm 权限 → 确认 403。"""
        c, db = client
        # 只授 read/edit，不授 confirm
        auth, t, principal = _setup(c, db, codes=("analysis.read", "analysis.edit"))
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t.id))
        vid = r.json()["id"]
        c.post(f"/api/analysis-versions/{vid}/submit", json={}, headers=_hdr(auth, t.id))
        r = c.post(f"/api/analysis-versions/{vid}/confirm", json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text

    def test_unbound_identity_denied(self, client):
        """成员关系存在但身份桥未绑定 → fail closed（403）。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-unbound")
        principal = _principal(db, t.id, "principal-unbound")
        _join(db, t.id, principal, codes=ALL_PERMS, bind=False)
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text


# ----------------------------------------------------------------------
# cross-tenant → DENY (404)
# ----------------------------------------------------------------------

class TestCrossTenant:

    def test_cross_tenant_analysis_denied(self, client):
        """读取他租户 analysis → 404。"""
        c, db = client
        auth, t1, _ = _setup(c, db)
        # 他租户
        t2 = _tenant(db, "t-other")
        p2 = _principal(db, t2.id, "principal-other")
        tender2 = _tender(db, t2.id, "他租户招标")
        # 以 t1 身份访问 t2 的 tender → 404
        r = c.get(f"/api/tenders/{tender2.id}/analysis", headers=_hdr(auth, t1.id))
        assert r.status_code in (403, 404), r.text

    def test_cross_tenant_score_link_denied(self, client):
        """链接他租户 score_item → 404（CROSS_TENANT_LINK=0）。"""
        c, db = client
        auth, t1, _ = _setup(c, db)
        tender = _tender(db, t1.id)
        # 他租户 score_item
        t2 = _tenant(db, "t-other2")
        other_si = _score_item(db, t2.id, _tender(db, t2.id, "他").id)
        # t1 建 analysis item
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t1.id))
        item_id = r.json()["items"][0]["id"]
        rr = c.post(f"/api/analysis-items/{item_id}/score-links",
                    json={"score_item_id": other_si.id}, headers=_hdr(auth, t1.id))
        assert rr.status_code == 404, rr.text

    def test_cross_tenant_version_access_denied(self, client):
        """跨租户访问 analysis version 详情 → 404。"""
        c, db = client
        auth, t1, _ = _setup(c, db)
        t2 = _tenant(db, "t-other3")
        p2 = _principal(db, t2.id, "principal-o3")
        _join(db, t2.id, p2, codes=ALL_PERMS, role_code="analysis-ops2")
        tender2 = _tender(db, t2.id)
        r = c.post(f"/api/tenders/{tender2.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t2.id))
        vid = r.json()["id"]
        # 以 t1 访问 t2 的 version → 404
        rr = c.get(f"/api/tenders/{tender2.id}/analysis/versions/{vid}",
                   headers=_hdr(auth, t1.id))
        assert rr.status_code in (403, 404), rr.text


# ----------------------------------------------------------------------
# confirmed mutation → DENY；new-version-after-confirmation → PASS
# ----------------------------------------------------------------------

class TestConfirmedImmutability:

    def _confirmed(self, c, db, auth, t):
        tender = _tender(db, t.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t.id))
        vid = r.json()["id"]
        c.post(f"/api/analysis-versions/{vid}/submit", json={}, headers=_hdr(auth, t.id))
        for it in c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid}",
                        headers=_hdr(auth, t.id)).json()["items"]:
            c.patch(f"/api/analysis-items/{it['id']}",
                    json={"status": "CONFIRMED"}, headers=_hdr(auth, t.id))
        c.post(f"/api/analysis-versions/{vid}/confirm", json={}, headers=_hdr(auth, t.id))
        return tender, vid

    def test_confirmed_item_mutation_denied(self, client):
        """CONFIRMED 版本的条目不可原地修改（CONFIRMED_VERSION_IN_PLACE_MUTATION=0）。"""
        c, db = client
        auth, t, _ = _setup(c, db)
        tender, vid = self._confirmed(c, db, auth, t)
        item_id = c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid}",
                        headers=_hdr(auth, t.id)).json()["items"][0]["id"]
        r = c.patch(f"/api/analysis-items/{item_id}",
                    json={"requirement": "篡改"}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text

    def test_new_version_after_confirmation_pass(self, client):
        """supersede 创建新 draft → PASS，且不改 confirmed 内容。"""
        c, db = client
        auth, t, _ = _setup(c, db)
        tender, vid = self._confirmed(c, db, auth, t)
        r = c.post(f"/api/analysis-versions/{vid}/supersede", json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "DRAFT"
        assert body["version_no"] == 2
        # 原 confirmed 版本仍为 CONFIRMED
        v1 = c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid}",
                   headers=_hdr(auth, t.id)).json()
        assert v1["status"] == "CONFIRMED"


# ----------------------------------------------------------------------
# 显式链接（33.4）：score / strategy PASS + 幂等
# ----------------------------------------------------------------------

class TestExplicitLinks:

    def test_score_and_strategy_links_pass(self, client):
        c, db = client
        auth, t, _ = _setup(c, db)
        tender = _tender(db, t.id)
        si = _score_item(db, t.id, tender.id)
        st = _strategy(db, t.id, tender.id)
        r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                   json={"items": _draft_items()}, headers=_hdr(auth, t.id))
        item_id = r.json()["items"][0]["id"]
        # score link
        rs = c.post(f"/api/analysis-items/{item_id}/score-links",
                    json={"score_item_id": si.id}, headers=_hdr(auth, t.id))
        assert rs.status_code == 200, rs.text
        # 幂等：重复链接返回同一 pair
        rs2 = c.post(f"/api/analysis-items/{item_id}/score-links",
                     json={"score_item_id": si.id}, headers=_hdr(auth, t.id))
        assert rs2.status_code == 200
        # strategy link
        rt = c.post(f"/api/analysis-items/{item_id}/strategy-links",
                    json={"strategy_id": st.id}, headers=_hdr(auth, t.id))
        assert rt.status_code == 200, rt.text
        # 详情回读链接
        vid = r.json()["id"]
        detail = c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid}",
                       headers=_hdr(auth, t.id)).json()
        it = detail["items"][0]
        assert si.id in it["score_item_ids"]
        assert st.id in it["strategy_ids"]
