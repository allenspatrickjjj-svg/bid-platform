"""REPAIR-47A-11 — 单 id 写接口的状态机负路径（分析 / 报价）。

背景
----
阶段 47A 的普查已确认：``analysis_service.reject_version`` /
``analysis_service.confirm_version`` / ``quote_service.review`` 三处状态门禁
**实现是正确的**（只读码确认，不需要改逻辑）。缺的是"负路径是否有测试锁死"。

用 route 级命中探针（``_route_probe_plugin``）与源码检索双重复核后的结论：

    POST /api/analysis-versions/{id}/reject   —— 全部测试源码零命中（0 处）
    POST /api/pricing/quote-versions/{id}/review —— 仅 2 处，且都是 happy path
        （test_phase34_quote.py:184 的 ``_to_locked`` 辅助、:436 的身份派生断言）
    POST /api/analysis-versions/{id}/confirm  —— 有 PENDING_REVIEW 阻塞与
        supersede 用例，但**没有** DRAFT / CONFIRMED / SUPERSEDED / REJECTED
        四态负路径

也就是说，这三条状态机中只要有人把守卫写成恒真（或把 ``!=`` 写成 ``==``），
现有测试全绿而线上会放行"草稿直接确认""已确认再确认""已拒绝再确认"
"草稿直接评审"。

判据（不看实现内部，只看 HTTP + 落库）
--------------------------------------
1. 非法状态 → 409（``AnalysisLifecycleError`` / ``QuoteLifecycleError`` 的
   既有映射），且**状态不变、时间戳/操作者字段不被写入**；
2. 同一请求重复执行 → 第二次必 409（幂等拒绝，不允许"再推一次就过"）；
3. 合法状态 → 200 且只发生一次状态跃迁。

隔离纪律：内存 SQLite + StaticPool + ``dependency_overrides``；
``seed.SessionLocal`` 必须 monkeypatch，否则 ``ensure_default_users()``
写进另一个库、登录必失败。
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
    LegacyUserMembership, Membership, Organization, Role, Tender, TenantUser, User,
)
import main as app_main


ANALYSIS_PERMS = ("analysis.read", "analysis.edit", "analysis.confirm",
                  "analysis.link_score", "analysis.link_strategy")
QUOTE_PERMS = ("quote.read", "quote.write", "quote.review", "quote.lock",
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
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


# ----------------------------------------------------------------------
# 公共脚手架（与 phase33/phase34 套件同构，不引入新范式）
# ----------------------------------------------------------------------

def _login(client):
    r = client.post("/api/auth/login",
                    json={"username": "admin", "password": "123456"})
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


def _join(db, tenant_id, principal, codes=(), role_code="state-ops"):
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
    if codes:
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
    t = Tender(tenant_id=tenant_id, title=title, tenderer="业主",
               status="analyzing")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _analysis_setup(client, db):
    auth = _login(client)
    t = _tenant(db, "t-sm-analysis")
    principal = _principal(db, t.id, "principal-sm-analysis")
    _join(db, t.id, principal, ANALYSIS_PERMS, role_code="sm-analysis")
    return auth, t


def _quote_setup(client, db):
    auth = _login(client)
    t = _tenant(db, "t-sm-quote")
    principal = _principal(db, t.id, "principal-sm-quote")
    _join(db, t.id, principal, QUOTE_PERMS, role_code="sm-quote")
    return auth, t, _tender(db, t.id)


def _draft_items():
    return [
        {"domain": "BUSINESS", "requirement": "投标人须具备 ISO9001 认证",
         "mandatory": True, "extraction_source": "AI"},
        {"domain": "TECHNICAL", "requirement": "支持双活部署",
         "mandatory": False, "extraction_source": "AI"},
    ]


def _new_version(c, auth, t, tender):
    """DRAFT 版本（不提交评审）。"""
    r = c.post(f"/api/tenders/{tender.id}/analysis/versions",
               json={"items": _draft_items()}, headers=_hdr(auth, t.id))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _decide_all_items(c, auth, t, tender, vid):
    """把版本内全部 item 置 CONFIRMED（PENDING_REVIEW 阻塞确认的前置）。"""
    items = c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid}",
                  headers=_hdr(auth, t.id)).json()["items"]
    for it in items:
        rr = c.patch(f"/api/analysis-items/{it['id']}",
                     json={"status": "CONFIRMED"}, headers=_hdr(auth, t.id))
        assert rr.status_code == 200, rr.text


def _get_version(c, auth, t, tender, vid):
    r = c.get(f"/api/tenders/{tender.id}/analysis/versions/{vid}",
              headers=_hdr(auth, t.id))
    assert r.status_code == 200, r.text
    return r.json()


# ----------------------------------------------------------------------
# 一、分析域 reject：全项目零覆盖，本轮首次锁死
# ----------------------------------------------------------------------

class TestAnalysisRejectNegative:

    def test_reject_from_draft_denied_and_status_unchanged(self, client):
        """DRAFT 不可拒绝（仅 PENDING_REVIEW）→ 409，状态仍 DRAFT。

        ``reject_version`` 只做 ``status != "PENDING_REVIEW"`` 一道判断。
        缺负路径时，任何人把该判断改成恒真，DRAFT 就会被直接打成 REJECTED
        ——而 REJECTED 的语义是"永不作为权威版本"，属于不可逆的死状态。
        """
        c, db = client
        auth, t = _analysis_setup(c, db)
        tender = _tender(db, t.id)
        vid = _new_version(c, auth, t, tender)

        r = c.post(f"/api/analysis-versions/{vid}/reject", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"DRAFT 被允许拒绝：{r.status_code} {r.text}")
        after = _get_version(c, auth, t, tender, vid)
        assert after["status"] == "DRAFT", f"状态被越权跃迁：{after['status']}"

    def test_reject_from_pending_review_succeeds(self, client):
        """PENDING_REVIEW → REJECTED（唯一合法跃迁）。"""
        c, db = client
        auth, t = _analysis_setup(c, db)
        tender = _tender(db, t.id)
        vid = _new_version(c, auth, t, tender)
        rs = c.post(f"/api/analysis-versions/{vid}/submit", json={},
                    headers=_hdr(auth, t.id))
        assert rs.status_code == 200, rs.text

        r = c.post(f"/api/analysis-versions/{vid}/reject", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "REJECTED"

    def test_reject_twice_is_idempotently_refused(self, client):
        """REJECTED 再拒绝 → 409（不允许"再推一次就过"）。"""
        c, db = client
        auth, t = _analysis_setup(c, db)
        tender = _tender(db, t.id)
        vid = _new_version(c, auth, t, tender)
        c.post(f"/api/analysis-versions/{vid}/submit", json={},
               headers=_hdr(auth, t.id))
        r1 = c.post(f"/api/analysis-versions/{vid}/reject", json={},
                    headers=_hdr(auth, t.id))
        assert r1.status_code == 200, r1.text

        r2 = c.post(f"/api/analysis-versions/{vid}/reject", json={},
                    headers=_hdr(auth, t.id))
        assert r2.status_code == 409, f"重复拒绝未被拒：{r2.status_code} {r2.text}"
        assert _get_version(c, auth, t, tender, vid)["status"] == "REJECTED"

    def test_reject_from_confirmed_denied(self, client):
        """CONFIRMED 不可拒绝（权威版本只能被 supersede，不能被拒）。"""
        c, db = client
        auth, t = _analysis_setup(c, db)
        tender = _tender(db, t.id)
        vid = _new_version(c, auth, t, tender)
        c.post(f"/api/analysis-versions/{vid}/submit", json={},
               headers=_hdr(auth, t.id))
        _decide_all_items(c, auth, t, tender, vid)
        rc = c.post(f"/api/analysis-versions/{vid}/confirm", json={},
                    headers=_hdr(auth, t.id))
        assert rc.status_code == 200, rc.text

        r = c.post(f"/api/analysis-versions/{vid}/reject", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"CONFIRMED 版本被拒绝：{r.status_code} {r.text}")
        assert _get_version(c, auth, t, tender, vid)["status"] == "CONFIRMED"


# ----------------------------------------------------------------------
# 二、分析域 confirm：四态负路径（既有用例只覆盖"item 未决"）
# ----------------------------------------------------------------------

class TestAnalysisConfirmNegative:

    def test_confirm_from_draft_denied(self, client):
        """DRAFT 不可直接确认（须先 submit 到 PENDING_REVIEW）→ 409。

        这是 AI_CONFIRMED_FACT=0 的最后一道防线之一：如果 DRAFT 可确认，
        "AI 提取 → 直接确认"就绕开了人工评审环节。
        """
        c, db = client
        auth, t = _analysis_setup(c, db)
        tender = _tender(db, t.id)
        vid = _new_version(c, auth, t, tender)
        _decide_all_items(c, auth, t, tender, vid)  # 即使 item 全决也不行

        r = c.post(f"/api/analysis-versions/{vid}/confirm", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"DRAFT 被允许确认：{r.status_code} {r.text}")
        assert _get_version(c, auth, t, tender, vid)["status"] == "DRAFT"

    def test_confirm_twice_denied(self, client):
        """CONFIRMED 不可重复确认 → 409，且 confirmed_at 不被刷新。"""
        c, db = client
        auth, t = _analysis_setup(c, db)
        tender = _tender(db, t.id)
        vid = _new_version(c, auth, t, tender)
        c.post(f"/api/analysis-versions/{vid}/submit", json={},
               headers=_hdr(auth, t.id))
        _decide_all_items(c, auth, t, tender, vid)
        r1 = c.post(f"/api/analysis-versions/{vid}/confirm", json={},
                    headers=_hdr(auth, t.id))
        assert r1.status_code == 200, r1.text
        confirmed_at = r1.json()["confirmed_at"]

        r2 = c.post(f"/api/analysis-versions/{vid}/confirm", json={},
                    headers=_hdr(auth, t.id))
        assert r2.status_code == 409, (
            f"重复确认未被拒：{r2.status_code} {r2.text}")
        after = _get_version(c, auth, t, tender, vid)
        assert after["status"] == "CONFIRMED"
        assert after["confirmed_at"] == confirmed_at, "重复确认刷新了 confirmed_at"

    def test_confirm_rejected_version_denied(self, client):
        """REJECTED 永不作为权威版本 → 确认 409。"""
        c, db = client
        auth, t = _analysis_setup(c, db)
        tender = _tender(db, t.id)
        vid = _new_version(c, auth, t, tender)
        c.post(f"/api/analysis-versions/{vid}/submit", json={},
               headers=_hdr(auth, t.id))
        c.post(f"/api/analysis-versions/{vid}/reject", json={},
               headers=_hdr(auth, t.id))

        r = c.post(f"/api/analysis-versions/{vid}/confirm", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"REJECTED 版本被确认：{r.status_code} {r.text}")
        assert _get_version(c, auth, t, tender, vid)["status"] == "REJECTED"

    def test_confirm_superseded_version_denied(self, client):
        """SUPERSEDED 不可再确认（历史版本不得复活）→ 409。"""
        c, db = client
        auth, t = _analysis_setup(c, db)
        tender = _tender(db, t.id)
        vid1 = _new_version(c, auth, t, tender)
        c.post(f"/api/analysis-versions/{vid1}/submit", json={},
               headers=_hdr(auth, t.id))
        _decide_all_items(c, auth, t, tender, vid1)
        assert c.post(f"/api/analysis-versions/{vid1}/confirm", json={},
                      headers=_hdr(auth, t.id)).status_code == 200

        rs = c.post(f"/api/analysis-versions/{vid1}/supersede", json={},
                    headers=_hdr(auth, t.id))
        assert rs.status_code == 200, rs.text
        vid2 = rs.json()["id"]
        c.post(f"/api/analysis-versions/{vid2}/submit", json={},
               headers=_hdr(auth, t.id))
        _decide_all_items(c, auth, t, tender, vid2)
        assert c.post(f"/api/analysis-versions/{vid2}/confirm", json={},
                      headers=_hdr(auth, t.id)).status_code == 200

        v1 = _get_version(c, auth, t, tender, vid1)
        assert v1["status"] == "SUPERSEDED", v1["status"]

        r = c.post(f"/api/analysis-versions/{vid1}/confirm", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"SUPERSEDED 版本被复活：{r.status_code} {r.text}")


# ----------------------------------------------------------------------
# 三、报价域 review：正/负/幂等
# ----------------------------------------------------------------------

def _items():
    return [
        {"name": "服务器", "quantity": "10", "unit": "台", "unit_cost": "20000",
         "pricing_mode": "MANUAL", "unit_bid_price": "26000"},
        {"name": "许可", "quantity": "5", "unit": "套", "unit_cost": "1000",
         "pricing_mode": "MANUAL", "unit_bid_price": "1500"},
    ]


def _quote_version(c, auth, t, tender, tax_mode="EXCLUSIVE"):
    r = c.post(f"/api/pricing/tenders/{tender.id}/quote-versions",
               json={"items": _items(), "tax_mode": tax_mode},
               headers=_hdr(auth, t.id))
    assert r.status_code == 200, r.text
    return r.json()


def _quote_submitted(c, auth, t, tender):
    v = _quote_version(c, auth, t, tender)
    c.post(f"/api/pricing/quote-versions/{v['id']}/calculate", json={},
           headers=_hdr(auth, t.id))
    r = c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
               headers=_hdr(auth, t.id))
    assert r.status_code == 200, r.text
    return v


def _quote_get(c, auth, t, vid):
    r = c.get(f"/api/pricing/quote-versions/{vid}", headers=_hdr(auth, t.id))
    assert r.status_code == 200, r.text
    return r.json()


class TestQuoteReviewNegative:

    def test_review_from_draft_denied(self, client):
        """DRAFT 不可评审（仅 PENDING_REVIEW）→ 409，且 reviewed_by 不被写入。

        报价 review 的既有 2 处测试都在 PENDING_REVIEW 下调用。缺负路径时，
        一个把 ``!=`` 写成 ``==`` 的改动会让草稿被"评审通过"，随后 lock
        的门禁（同样只认 PENDING_REVIEW）就又拦得住 —— 表面看仍是安全的，
        但 ``reviewed_by`` 已被污染成"草稿也有人签过字"。
        """
        c, db = client
        auth, t, tender = _quote_setup(c, db)
        v = _quote_version(c, auth, t, tender)

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/review",
                   json={"approve": True}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"DRAFT 被允许评审：{r.status_code} {r.text}")
        after = _quote_get(c, auth, t, v["id"])
        assert after["status"] == "DRAFT"
        assert not after.get("reviewed_by"), (
            f"越权评审写入了 reviewed_by={after.get('reviewed_by')}")

    def test_review_approve_keeps_pending_review(self, client):
        """approve=True 只签 reviewed_by，状态保持 PENDING_REVIEW（等 lock）。"""
        c, db = client
        auth, t, tender = _quote_setup(c, db)
        v = _quote_submitted(c, auth, t, tender)

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/review",
                   json={"approve": True}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "PENDING_REVIEW"
        assert body["reviewed_by"] == "admin"  # 服务端派生

    def test_review_reject_sets_rejected(self, client):
        """approve=False → REJECTED。"""
        c, db = client
        auth, t, tender = _quote_setup(c, db)
        v = _quote_submitted(c, auth, t, tender)

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/review",
                   json={"approve": False}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "REJECTED"
        assert _quote_get(c, auth, t, v["id"])["status"] == "REJECTED"

    def test_review_rejected_version_denied(self, client):
        """REJECTED 再评审 → 409（不得把已拒版本改判通过）。"""
        c, db = client
        auth, t, tender = _quote_setup(c, db)
        v = _quote_submitted(c, auth, t, tender)
        assert c.post(f"/api/pricing/quote-versions/{v['id']}/review",
                      json={"approve": False},
                      headers=_hdr(auth, t.id)).status_code == 200

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/review",
                   json={"approve": True}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"REJECTED 版本被改判：{r.status_code} {r.text}")
        assert _quote_get(c, auth, t, v["id"])["status"] == "REJECTED"

    def test_review_locked_version_denied(self, client):
        """LOCKED 不可再评审 → 409（LOCKED_VERSION_MUTATION=0）。"""
        c, db = client
        auth, t, tender = _quote_setup(c, db)
        v = _quote_submitted(c, auth, t, tender)
        assert c.post(f"/api/pricing/quote-versions/{v['id']}/review",
                      json={"approve": True},
                      headers=_hdr(auth, t.id)).status_code == 200
        rl = c.post(f"/api/pricing/quote-versions/{v['id']}/lock", json={},
                    headers=_hdr(auth, t.id))
        assert rl.status_code == 200, rl.text
        assert rl.json()["status"] == "LOCKED"

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/review",
                   json={"approve": True}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"LOCKED 版本被再评审：{r.status_code} {r.text}")
        assert _quote_get(c, auth, t, v["id"])["status"] == "LOCKED"
