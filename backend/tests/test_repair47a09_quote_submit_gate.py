"""REPAIR-47A-09 — 报价提交评审的可算价前置门禁。

背景（实测，不是推测）：
    ``POST /api/pricing/quote-versions/6/calculate`` 返回
    ``400 {"detail":"MANUAL 定价模式必须提供 unit_bid_price"}``。
    直查 dev 库 ``quote_items`` 后确认：该版本分项 #7
    ``pricing_mode=MANUAL`` 且 ``unit_bid_price IS NULL``。
    → 属于**数据不全**，不是字段名契约不一致（engine_items 与
      ``_normalize_item`` 用的都是 ``unit_bid_price`` 同名键）。

真正缺陷：``submit_for_review`` 此前不校验可算价，于是
「MANUAL 缺单价」的版本能进入 PENDING_REVIEW，直到 ``lock`` 才被拒
——评审队列里留下永远锁不住的版本。

冻结不变量（本文件守护）：
    UNCALCULABLE_VERSION_CAN_SUBMIT = 0
    DRAFT_PARTIAL_ITEM_ALLOWED = 1      （写入侧仍允许先建行再填价）
    TAX_UNSET_SUBMIT_ALLOWED = 1        （D1 属 lock 期门禁，不提前到 submit）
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
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from tests.test_phase34_quote import (_items, _join, _principal, _tenant,
                                      _tender)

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
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _hdr(auth, tenant_id):
    return {**auth, "X-Tenant-ID": str(tenant_id)}


def _setup(client, db):
    auth = _login(client)
    t = _tenant(db, "t-r47a09")
    principal = _principal(db, t.id, "principal-r47a09")
    # 身份桥：legacy 成员 + tenant_user 绑定 + 真实 RBAC（不靠 legacy admin 回退）
    _join(db, t.id, principal, ALL_PERMS)
    tender = _tender(db, t.id)
    return auth, t, tender


def _make_version(c, auth, t, tender, items, tax_mode="EXCLUSIVE"):
    r = c.post(f"/api/pricing/tenders/{tender.id}/quote-versions",
               json={"items": items, "tax_mode": tax_mode},
               headers=_hdr(auth, t.id))
    assert r.status_code == 200, r.text
    return r.json()


def _incomplete_items():
    """MANUAL 但缺 unit_bid_price —— 与 dev 库版本 6 分项 #7 同形。"""
    return [
        {"name": "缺价分项", "quantity": "1", "unit": "项", "unit_cost": "0",
         "pricing_mode": "MANUAL"},
        {"name": "正常分项", "quantity": "1", "unit": "项", "unit_cost": "1000",
         "pricing_mode": "MANUAL", "unit_bid_price": "1200"},
    ]


class TestSubmitGate:

    def test_incomplete_manual_item_cannot_submit(self, client):
        """缺单价 → 提交评审必须 400（与 calculate 同码同因），且状态仍为 DRAFT。"""
        c, db = client
        auth, t, tender = _setup(c, db)
        v = _make_version(c, auth, t, tender, _incomplete_items())

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert "不能提交评审" in r.json()["detail"]
        assert "unit_bid_price" in r.json()["detail"]

        # 状态未变更（拒绝必须是无副作用的）
        detail = c.get(f"/api/pricing/quote-versions/{v['id']}",
                       headers=_hdr(auth, t.id)).json()
        assert detail["status"] == "DRAFT"

    def test_incomplete_version_cannot_calculate(self, client):
        """同一份数据下 calculate 也应 400 —— 证明门禁与引擎口径一致。"""
        c, db = client
        auth, t, tender = _setup(c, db)
        v = _make_version(c, auth, t, tender, _incomplete_items())

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/calculate", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert "unit_bid_price" in r.json()["detail"]

    def test_partial_draft_item_still_writable(self, client):
        """写入侧不得提前收紧：DRAFT 仍允许先建行、后补价。"""
        c, db = client
        auth, t, tender = _setup(c, db)
        v = _make_version(c, auth, t, tender, [])

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/items",
                   json={"name": "后补价分项", "quantity": "1", "unit_cost": "500",
                         "pricing_mode": "MANUAL"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        item_id = r.json()["id"]

        # 补齐单价后即可算价、可提交
        r = c.patch(f"/api/pricing/quote-items/{item_id}",
                    json={"unit_bid_price": "700"},
                    headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/calculate", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["lines"]) == 1
        # 700 * 1（EXCLUSIVE 无税）→ 不含税净额 700。
        # 注：HTTP 出网为 float（Decimal 交由 FastAPI jsonable_encoder 转换），
        # 而落库 calculation_result_json 用的是字符串——见本轮报告 P3 记录。
        assert float(body["totals"]["total_excl_tax"]) == 700.0

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "PENDING_REVIEW"

    def test_tax_unset_submit_not_blocked(self, client):
        """tax_mode=UNSET 属 lock 期 D1 门禁，submit 不得提前拦截。"""
        c, db = client
        auth, t, tender = _setup(c, db)
        v = _make_version(c, auth, t, tender, _items(), tax_mode="UNSET")

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "PENDING_REVIEW"

        # 但 lock 仍必须被 D1 拒绝（门禁未被削弱）
        r = c.post(f"/api/pricing/quote-versions/{v['id']}/lock", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code in (400, 409), r.text

    def test_submit_does_not_persist_calculation(self, client):
        """试算必须 persist=False：不得因提交而写入/覆盖 digest。"""
        c, db = client
        auth, t, tender = _setup(c, db)
        v = _make_version(c, auth, t, tender, _items())

        before = c.get(f"/api/pricing/quote-versions/{v['id']}",
                      headers=_hdr(auth, t.id)).json()
        assert before.get("calculation_digest") in (None, "")

        r = c.post(f"/api/pricing/quote-versions/{v['id']}/submit", json={},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text

        after = c.get(f"/api/pricing/quote-versions/{v['id']}",
                     headers=_hdr(auth, t.id)).json()
        assert after.get("calculation_digest") in (None, "")
