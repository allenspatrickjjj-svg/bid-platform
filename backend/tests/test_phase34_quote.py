"""Phase 34.3/34.4 — 报价生命周期 + 锁定 + 快照 安全矩阵。

强制覆盖（冻结不变量）：

    cross-tenant quote read/write → DENY      (CROSS_TENANT_QUOTE_ACCESS=0)
    forged tenant → DENY
    forged locked_by / reviewer → DENY        (CLIENT_TRUSTED_LOCK_ACTOR=0)
    tax UNSET lock → DENY                     (SILENT_TAX_DEFAULT=0)
    confirmed mandatory ceiling → lock DENY   (D3)
    draft PRICE analysis → 不得成为/阻断锁定权威 (DRAFT_ANALYSIS_AS_FORMAL_PRICE_INPUT=0)
    locked version mutation → DENY            (LOCKED_VERSION_MUTATION=0)
    locked quote revision → creates new version (PASS)
    snapshot immutable / reproducible after later quote/cost changes (PASS)

隔离纪律：内存 SQLite + StaticPool + dependency_overrides，不触碰真实库。
"""
from __future__ import annotations

from decimal import Decimal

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
    LegacyUserMembership, Membership, Organization, Product, Project, Role,
    Tender, TenantUser, User,
)
import main as app_main

ALL_PERMS = ("quote.read", "quote.write", "quote.review", "quote.lock",
             "quote.snapshot")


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
    # 本套件独立内存库：quote.* 权限点须幂等落库，否则授权判定失败。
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


def _join(db, tenant_id, principal, codes=(), role_code="quote-ops", bind=True):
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


def _project(db, tenant_id, name="项目X"):
    p = Project(tenant_id=tenant_id, name=name)
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _product(db, tenant_id, project_id, name, cost, price):
    p = Product(tenant_id=tenant_id, project_id=project_id, name=name,
                cost_price=cost, bid_price=price, quantity=1)
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _setup(client, db, codes=ALL_PERMS):
    auth = _login(client)
    t = _tenant(db, "t-quote")
    principal = _principal(db, t.id, "principal-quote")
    _join(db, t.id, principal, codes)
    tender = _tender(db, t.id)
    return auth, t, principal, tender


def _items():
    return [
        {"name": "服务器", "quantity": "10", "unit": "台", "unit_cost": "20000",
         "pricing_mode": "MANUAL", "unit_bid_price": "26000"},
        {"name": "许可", "quantity": "5", "unit": "套", "unit_cost": "1000",
         "pricing_mode": "MANUAL", "unit_bid_price": "1500"},
    ]


def _make_version(client, db, auth, tenant, tender, *, tax_mode="EXCLUSIVE",
                  items=None, ceiling_source="NONE", ceiling_amount=None,
                  min_margin_pct=None):
    r = client.post(f"/api/pricing/tenders/{tender.id}/quote-versions",
                    json={"items": items if items is not None else _items(),
                          "tax_mode": tax_mode,
                          "ceiling_source": ceiling_source,
                          "ceiling_amount": ceiling_amount,
                          "min_margin_pct": min_margin_pct},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _to_locked(client, db, auth, tenant, tender, **kw):
    v = _make_version(client, db, auth, tenant, tender, **kw)
    client.post(f"/api/pricing/quote-versions/{v['id']}/calculate", json={},
                headers=_hdr(auth, tenant.id))
    r = client.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    r = client.post(f"/api/pricing/quote-versions/{v['id']}/review",
                    json={"approve": True}, headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return v


def _lock(client, auth, tenant, version_id, body=None):
    return client.post(f"/api/pricing/quote-versions/{version_id}/lock",
                       json=body or {}, headers=_hdr(auth, tenant.id))


# ----------------------------------------------------------------------
# 生命周期：UNSET 不得锁定 / 显式税口径可锁定
# ----------------------------------------------------------------------

class TestTaxLockGate:

    def test_unset_lock_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _make_version(c, db, auth, t, tender, tax_mode="UNSET")
        c.post(f"/api/pricing/quote-versions/{v['id']}/calculate", json={},
               headers=_hdr(auth, t.id))
        c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
               headers=_hdr(auth, t.id))
        r = _lock(c, auth, t, v["id"])
        assert r.status_code in (400, 409), r.text

    def test_explicit_tax_mode_lock_passes(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender, tax_mode="EXCLUSIVE")
        r = _lock(c, auth, t, v["id"])
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "LOCKED"
        assert r.json()["locked_by"] == "admin"


# ----------------------------------------------------------------------
# D3：内部预算/最低毛利=warning；招标强制限价=blocker
# ----------------------------------------------------------------------

class TestCeilingLockGate:

    def test_internal_budget_warning_does_not_block_lock(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender, tax_mode="EXCLUSIVE",
                       ceiling_source="INTERNAL_BUDGET", ceiling_amount="10000")
        r = _lock(c, auth, t, v["id"])
        assert r.status_code == 200, r.text

    def test_min_margin_warning_does_not_block_lock(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender, tax_mode="EXCLUSIVE",
                       min_margin_pct="99")
        r = _lock(c, auth, t, v["id"])
        assert r.status_code == 200, r.text

    def test_tender_mandatory_ceiling_blocks_lock(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender, tax_mode="EXCLUSIVE",
                       ceiling_source="TENDER_MANDATORY", ceiling_amount="10000")
        r = _lock(c, auth, t, v["id"])
        assert r.status_code in (400, 409), r.text

    def test_warnings_are_reported_by_calculate(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE",
                          ceiling_source="INTERNAL_BUDGET", ceiling_amount="10000",
                          min_margin_pct="99")
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/calculate", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        codes = {w["code"] for w in r.json()["warnings"]}
        assert "CEILING_EXCEEDED" in codes
        assert "MIN_MARGIN_BREACH" in codes
        assert Decimal(r.json()["totals"]["total_excl_tax"]) == Decimal("267500")


# ----------------------------------------------------------------------
# 锁定后不可变 / 修订出新版本
# ----------------------------------------------------------------------

class TestLockedImmutability:

    def test_locked_version_item_mutation_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender)
        r = _lock(c, auth, t, v["id"])
        assert r.status_code == 200
        item_id = r.json()["items"][0]["id"]
        r2 = c.patch(f"/api/pricing/quote-items/{item_id}",
                     json={"unit_bid_price": "1"}, headers=_hdr(auth, t.id))
        assert r2.status_code == 409, r2.text

    def test_locked_version_recalculate_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender)
        _lock(c, auth, t, v["id"])
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/calculate", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text

    def test_locked_version_delete_item_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        r = c.delete(f"/api/pricing/quote-items/{locked['items'][0]['id']}",
                     headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text

    def test_revision_keeps_source_locked(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        assert locked["version_no"] == 1
        r = c.post(f"/api/pricing/quote-versions/{locked['id']}/revision", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        new_v = r.json()
        assert new_v["version_no"] == 2
        assert new_v["status"] == "DRAFT"
        assert len(new_v["items"]) == 2
        # 源版本保持 LOCKED（不被立即取代）
        old = c.get(f"/api/pricing/quote-versions/{locked['id']}",
                    headers=_hdr(auth, t.id)).json()
        assert old["status"] == "LOCKED"
        # 权威报价仍为 v1（不取最新版本）
        q = c.get(f"/api/pricing/tenders/{tender.id}/quote",
                  headers=_hdr(auth, t.id)).json()
        assert q["locked_version"]["id"] == locked["id"]

    def test_second_lock_supersedes_previous_locked(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v1 = _to_locked(c, db, auth, t, tender)
        _lock(c, auth, t, v1["id"])
        v2 = c.post(f"/api/pricing/quote-versions/{v1['id']}/revision", json={},
                    headers=_hdr(auth, t.id)).json()
        # 修订后 v1 仍为 LOCKED（权威无空窗）
        assert c.get(f"/api/pricing/quote-versions/{v1['id']}",
                     headers=_hdr(auth, t.id)).json()["status"] == "LOCKED"
        c.post(f"/api/pricing/quote-versions/{v2['id']}/submit", json={},
               headers=_hdr(auth, t.id))
        r = _lock(c, auth, t, v2["id"])
        assert r.status_code == 200, r.text
        old = c.get(f"/api/pricing/quote-versions/{v1['id']}",
                    headers=_hdr(auth, t.id)).json()
        assert old["status"] == "SUPERSEDED"
        # 权威报价切换为 v2
        q = c.get(f"/api/pricing/tenders/{tender.id}/quote",
                  headers=_hdr(auth, t.id)).json()
        assert q["locked_version"]["id"] == v2["id"]


class TestAuthoritativeLifecycle:
    """Phase 34.8 FINAL AUTHORITY：权威报价 = 当前 LOCKED 版本（绝不取最新）。

    派生修订期间 v1 LOCKED + v2 DRAFT 并存，权威仍为 v1；v2 锁定成功后原子
    取代 v1；v2 锁定失败则 v1 始终 LOCKED（无权威空窗）。
    """

    def test_revision_lock_failure_keeps_source_locked(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        v2 = c.post(f"/api/pricing/quote-versions/{locked['id']}/revision", json={},
                    headers=_hdr(auth, t.id)).json()
        assert v2["status"] == "DRAFT"
        # 删空 v2 分项 → 锁定会因「至少需要一条分项」失败
        for it in v2["items"]:
            r = c.delete(f"/api/pricing/quote-items/{it['id']}",
                         headers=_hdr(auth, t.id))
            assert r.status_code == 200, r.text
        r = _lock(c, auth, t, v2["id"])
        assert r.status_code in (400, 409), r.text
        # v1 仍为权威 LOCKED，v2 仍为 DRAFT（权威无空窗）
        old = c.get(f"/api/pricing/quote-versions/{locked['id']}",
                    headers=_hdr(auth, t.id)).json()
        assert old["status"] == "LOCKED"
        v2now = c.get(f"/api/pricing/quote-versions/{v2['id']}",
                      headers=_hdr(auth, t.id)).json()
        assert v2now["status"] == "DRAFT"
        q = c.get(f"/api/pricing/tenders/{tender.id}/quote",
                  headers=_hdr(auth, t.id)).json()
        assert q["locked_version"]["id"] == locked["id"]

    def test_snapshot_immutable_across_revision_and_relock(self, client):
        """snapshot(v1) → 派生 v2（v1 仍 LOCKED）→ 锁定 v2（v1 SUPERSEDED）→
        快照(v1) 仍可复算且 digest 不变（SUBMISSION_SNAPSHOT_MUTATION=0）。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        _project(db, t.id)
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        snap = c.post(f"/api/pricing/quote-versions/{locked['id']}/snapshot", json={},
                      headers=_hdr(auth, t.id)).json()
        digest_before = snap["digest"]
        sid = snap["snapshot_id"]
        # 派生修订（v1 仍 LOCKED）
        v2 = c.post(f"/api/pricing/quote-versions/{locked['id']}/revision", json={},
                    headers=_hdr(auth, t.id)).json()
        assert v2["status"] == "DRAFT"
        vfy_mid = c.get(f"/api/pricing/quote-versions/{locked['id']}/snapshot/verify",
                        params={"snapshot_id": sid}, headers=_hdr(auth, t.id)).json()
        assert vfy_mid["reproducible"] is True
        # 改价 + 锁定 v2 → v1 SUPERSEDED
        c.patch(f"/api/pricing/quote-items/{v2['items'][0]['id']}",
                json={"unit_bid_price": "99999"}, headers=_hdr(auth, t.id))
        c.post(f"/api/pricing/quote-versions/{v2['id']}/calculate", json={},
               headers=_hdr(auth, t.id))
        c.post(f"/api/pricing/quote-versions/{v2['id']}/submit", json={},
               headers=_hdr(auth, t.id))
        _lock(c, auth, t, v2["id"])
        vfy_after = c.get(f"/api/pricing/quote-versions/{locked['id']}/snapshot/verify",
                          params={"snapshot_id": sid}, headers=_hdr(auth, t.id)).json()
        assert vfy_after["reproducible"] is True
        assert vfy_after["stored_digest"] == digest_before


# ----------------------------------------------------------------------
# 伪造身份 / 权限
# ----------------------------------------------------------------------

class TestForgedActor:

    def test_client_locked_by_is_ignored(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender)
        r = _lock(c, auth, t, v["id"], {"locked_by": "attacker",
                                        "reviewed_by": "attacker"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["locked_by"] == "admin"      # 服务端派生
        assert "attacker" not in (body["locked_by"] or "")

    def test_client_reviewer_identity_is_ignored(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE")
        c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
               headers=_hdr(auth, t.id))
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/review",
                   json={"approve": True, "reviewed_by": "attacker"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["reviewed_by"] == "admin"

    def test_missing_lock_permission_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(
            c, db, codes=("quote.read", "quote.write", "quote.review", "quote.snapshot"))
        v = _to_locked(c, db, auth, t, tender)
        r = _lock(c, auth, t, v["id"])
        assert r.status_code == 403, r.text

    def test_unbound_identity_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE")
        # 解绑身份桥（Membership.tenant_user_id 清空 → 主体不可解析 → fail closed）
        admin = _admin(db)
        m = (db.query(LegacyUserMembership)
             .filter(LegacyUserMembership.user_id == admin.id,
                     LegacyUserMembership.tenant_id == t.id).first())
        m.tenant_user_id = None
        db.commit()
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text


# ----------------------------------------------------------------------
# 跨租户 / 伪造租户
# ----------------------------------------------------------------------

class TestCrossTenant:

    def test_cross_tenant_version_read_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE")
        other = _tenant(db, "t-other")
        r = c.get(f"/api/pricing/quote-versions/{v['id']}",
                  headers=_hdr(auth, other.id))
        assert r.status_code == 404, r.text

    def test_cross_tenant_version_write_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE")
        other = _tenant(db, "t-other2")
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/items",
                   json={"name": "x", "quantity": "1", "unit_cost": "1",
                         "pricing_mode": "MANUAL", "unit_bid_price": "2"},
                   headers=_hdr(auth, other.id))
        assert r.status_code == 404, r.text

    def test_cross_tenant_tender_quote_read_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        other = _tenant(db, "t-other3")
        r = c.get(f"/api/pricing/tenders/{tender.id}/quote",
                  headers=_hdr(auth, other.id))
        assert r.status_code == 404, r.text

    def test_forged_tenant_header_rejected(self, client):
        """未加入的租户 ID 不得被接受（fail closed）。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        stranger = _tenant(db, "t-stranger")
        r = c.get(f"/api/pricing/tenders/{tender.id}/quote",
                  headers=_hdr(auth, stranger.id))
        assert r.status_code in (403, 404), r.text

    def test_cross_tenant_lock_denied(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        v = _to_locked(c, db, auth, t, tender)
        other = _tenant(db, "t-other4")
        r = _lock(c, auth, other, v["id"])
        assert r.status_code == 404, r.text


# ----------------------------------------------------------------------
# Phase 33 集成：PRICE 分析 provenance
# ----------------------------------------------------------------------

def _confirmed_price_analysis(client, db, auth, tenant, tender):
    """建一个 CONFIRMED 的 PRICE 分析版本（走真实 Phase 33 端点）。"""
    c = client
    resp = c.post(
        f"/api/tenders/{tender.id}/analysis/versions",
        json={"items": [{"domain": "PRICE", "requirement": "控制价 100 万",
                         "mandatory": True, "extraction_source": "RULE"}]},
        headers=_hdr(auth, tenant.id))
    assert resp.status_code == 200, resp.text
    av = resp.json()
    item_id = av["items"][0]["id"]
    c.patch(f"/api/analysis-items/{item_id}", json={"status": "CONFIRMED"},
            headers=_hdr(auth, tenant.id))
    c.post(f"/api/analysis-versions/{av['id']}/submit", json={},
           headers=_hdr(auth, tenant.id))
    r2 = c.post(f"/api/analysis-versions/{av['id']}/confirm", json={},
                headers=_hdr(auth, tenant.id))
    assert r2.status_code == 200, r2.text
    return av


class TestPriceAnalysisProvenance:

    def test_draft_analysis_cannot_bind(self, client):
        c, db = client
        auth, t, principal, tender = _setup(
            c, db, codes=ALL_PERMS + ("analysis.read", "analysis.edit"))
        av = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                    json={"items": [{"domain": "PRICE", "requirement": "草稿价格要求",
                                     "mandatory": True, "extraction_source": "AI"}]},
                    headers=_hdr(auth, t.id)).json()
        assert av["status"] in ("DRAFT", "PENDING_REVIEW")
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE")
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/bind-analysis",
                   json={"analysis_version_id": av["id"]}, headers=_hdr(auth, t.id))
        assert r.status_code in (400, 409), r.text

    def test_confirmed_analysis_binds_and_lock_passes(self, client):
        c, db = client
        auth, t, principal, tender = _setup(
            c, db, codes=ALL_PERMS + ("analysis.read", "analysis.edit",
                                      "analysis.confirm"))
        av = _confirmed_price_analysis(c, db, auth, t, tender)
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE")
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/bind-analysis",
                   json={"analysis_version_id": av["id"]}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["source_analysis_version_id"] == av["id"]
        assert r.json()["source_analysis_status_snapshot"] == "CONFIRMED"
        c.post(f"/api/pricing/quote-versions/{v['id']}/calculate", json={},
               headers=_hdr(auth, t.id))
        c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
               headers=_hdr(auth, t.id))
        lk = _lock(c, auth, t, v["id"])
        assert lk.status_code == 200, lk.text

    def test_preview_accepts_draft_but_never_persists(self, client):
        c, db = client
        auth, t, principal, tender = _setup(
            c, db, codes=ALL_PERMS + ("analysis.read", "analysis.edit"))
        av = c.post(f"/api/tenders/{tender.id}/analysis/versions",
                    json={"items": [{"domain": "PRICE", "requirement": "草稿价格要求",
                                     "mandatory": True, "extraction_source": "AI"}]},
                    headers=_hdr(auth, t.id)).json()
        r = c.get(f"/api/pricing/tenders/{tender.id}/quote-preview",
                  params={"analysis_version_id": av["id"]},
                  headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["preview"] is True
        assert body["authoritative"] is False
        assert body["analysis_version"]["status"] in ("DRAFT", "PENDING_REVIEW")
        # 预览绝不落 source_analysis_version_id（无版本被创建即无绑定）
        q = c.get(f"/api/pricing/tenders/{tender.id}/quote",
                  headers=_hdr(auth, t.id)).json()
        assert q["version_count"] == 0


# ----------------------------------------------------------------------
# 快照（34.4）
# ----------------------------------------------------------------------

class TestSubmissionSnapshot:

    def test_snapshot_requires_locked_version(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        _project(db, t.id)
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE")
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/snapshot", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text

    def test_snapshot_created_and_reproducible(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        _project(db, t.id)
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        r = c.post(f"/api/pricing/quote-versions/{locked['id']}/snapshot", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        snap = r.json()
        assert snap["quote_version_id"] == locked["id"]
        assert snap["digest"]
        vfy = c.get(f"/api/pricing/quote-versions/{locked['id']}/snapshot/verify",
                    params={"snapshot_id": snap["snapshot_id"]},
                    headers=_hdr(auth, t.id)).json()
        assert vfy["reproducible"] is True
        assert vfy["stored_digest"] == vfy["recomputed_digest"]

    def test_snapshot_without_legacy_project_no_implicit_write(self, client):
        """Seal blocker 回归：租户无 legacy Project 时，生成报价快照不得隐式创建
        legacy Project 行（Frozen Phase 32 invariant）。快照以
        (tenant_id, quote_version_id) 归属，project_id 留 NULL。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        # 关键：不调用 _project —— 该租户不存在任何 legacy Project。
        assert db.query(Project).filter(Project.tenant_id == t.id).count() == 0
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        r = c.post(f"/api/pricing/quote-versions/{locked['id']}/snapshot", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        snap = r.json()
        assert snap["quote_version_id"] == locked["id"]
        # canonical ownership 不依赖 legacy project
        assert snap["project_id"] is None
        # 核心断言：未为生成快照而创建任何 legacy Project 行
        assert db.query(Project).filter(Project.tenant_id == t.id).count() == 0
        # 快照仍可复算
        vfy = c.get(f"/api/pricing/quote-versions/{locked['id']}/snapshot/verify",
                    params={"snapshot_id": snap["snapshot_id"]},
                    headers=_hdr(auth, t.id)).json()
        assert vfy["reproducible"] is True

    def test_snapshot_immutable_after_later_quote_change(self, client):
        """后续改价/改成本不得改变已生成快照（SUBMISSION_SNAPSHOT_MUTATION=0）。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        proj = _project(db, t.id)
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        snap = c.post(f"/api/pricing/quote-versions/{locked['id']}/snapshot", json={},
                      headers=_hdr(auth, t.id)).json()
        digest_before = snap["digest"]

        # 修订出新版本（v1 仍 LOCKED）并锁定（改价）
        new_v = c.post(f"/api/pricing/quote-versions/{locked['id']}/revision", json={},
                       headers=_hdr(auth, t.id)).json()
        item_id = new_v["items"][0]["id"]
        c.patch(f"/api/pricing/quote-items/{item_id}",
                json={"unit_bid_price": "99999"}, headers=_hdr(auth, t.id))
        c.post(f"/api/pricing/quote-versions/{new_v['id']}/calculate", json={},
               headers=_hdr(auth, t.id))
        c.post(f"/api/pricing/quote-versions/{new_v['id']}/submit", json={},
               headers=_hdr(auth, t.id))
        _lock(c, auth, t, new_v["id"])

        vfy = c.get(f"/api/pricing/quote-versions/{locked['id']}/snapshot/verify",
                    params={"snapshot_id": snap["snapshot_id"]},
                    headers=_hdr(auth, t.id)).json()
        assert vfy["reproducible"] is True
        assert vfy["stored_digest"] == digest_before

    def test_no_snapshot_mutation_endpoint(self, client):
        """不提供快照 update/delete 端点（不变式由端点缺失 + digest 校验保证）。"""
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        _project(db, t.id)
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        snap = c.post(f"/api/pricing/quote-versions/{locked['id']}/snapshot",
                      json={}, headers=_hdr(auth, t.id)).json()
        sid = snap["snapshot_id"]
        for method in ("PATCH", "DELETE", "PUT"):
            r = c.request(method, f"/api/pricing/snapshots/{sid}",
                          json={"digest": "tampered"}, headers=_hdr(auth, t.id))
            assert r.status_code in (404, 405), (method, r.status_code, r.text)

    def test_snapshot_permission_required(self, client):
        c, db = client
        auth, t, principal, tender = _setup(
            c, db, codes=("quote.read", "quote.write", "quote.review", "quote.lock"))
        _project(db, t.id)
        v = _to_locked(c, db, auth, t, tender)
        locked = _lock(c, auth, t, v["id"]).json()
        r = c.post(f"/api/pricing/quote-versions/{locked['id']}/snapshot", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text


# ----------------------------------------------------------------------
# 成本基准：PRODUCT 来源只读引用，不复制成本所有权
# ----------------------------------------------------------------------

class TestCostBasis:

    def test_product_cost_captured_and_frozen(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        proj = _project(db, t.id)
        prod = _product(db, t.id, proj.id, "交换机", 12.5, 16.8)
        v = _make_version(c, db, auth, t, tender, tax_mode="EXCLUSIVE", items=[
            {"name": "交换机", "quantity": "2", "unit": "台",
             "cost_basis_source": "PRODUCT", "product_id": prod.id,
             "pricing_mode": "MANUAL", "unit_bid_price": "16.8"}])
        item = v["items"][0]
        assert item["cost_basis_source"] == "PRODUCT"
        assert Decimal(item["unit_cost"]) == Decimal("12.5")   # 捕获自产品，非客户端传入
        # 后续产品涨价不得回写历史版本
        prod.cost_price = 99.0
        db.commit()
        again = c.get(f"/api/pricing/quote-versions/{v['id']}",
                      headers=_hdr(auth, t.id)).json()
        assert Decimal(again["items"][0]["unit_cost"]) == Decimal("12.5")

    def test_cross_tenant_product_rejected(self, client):
        c, db = client
        auth, t, principal, tender = _setup(c, db)
        other = _tenant(db, "t-prod-other")
        oproj = _project(db, other.id, name="他人项目")
        oprod = _product(db, other.id, oproj.id, "他人产品", 1, 2)
        r = c.post(f"/api/pricing/tenders/{tender.id}/quote-versions",
                   json={"tax_mode": "EXCLUSIVE", "items": [
                       {"name": "偷用", "quantity": "1", "unit_cost": "1",
                        "cost_basis_source": "PRODUCT", "product_id": oprod.id,
                        "pricing_mode": "MANUAL", "unit_bid_price": "2"}]},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 404, r.text
