"""REPAIR-47A-10 — 选型写接口参数契约（500 → 400）与错误信息可诊断性。

实测缺陷（dev 环境，真实 HTTP）：
    POST /api/selection-versions/3/candidates  缺 canonical_product_id → **500**
    POST /api/selection-versions/3/matches     缺 candidate_id          → **500**
    POST /api/selection-versions/{id}/confirm  缺 candidate_id          → **500**

根因：路由里裸写 ``int(body.get(...))``，缺字段时 ``int(None)`` 抛 TypeError，
被兜底成 500。缺参数是客户端错误，必须 400 且指明字段名。

另：``enforcement`` 非法值原先只回 ``非法 enforcement：MANDATORY``，不含合法取值。

冻结不变量：
    MISSING_REQUIRED_ID_AS_500 = 0
    VALID_PAYLOAD_STILL_ACCEPTED = 1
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
from tests.test_phase35_selection import (ALL_PERMS, _canonical_product, _hdr,
                                          _join, _login, _principal, _tenant,
                                          _tender)

ALL = ALL_PERMS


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


def _setup(client, db):
    auth = _login(client)
    t = _tenant(db, "r47a10")
    principal = _principal(db, t.id, "principal-r47a10")
    _join(db, t.id, principal, ALL)
    tender = _tender(db, t.id)
    r = client.post("/api/selections", json={"tenant_id": t.id, "tender_id": tender.id},
                    headers=_hdr(auth, t.id))
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    r = client.post(f"/api/selections/{sid}/versions", json={"tenant_id": t.id},
                    headers=_hdr(auth, t.id))
    assert r.status_code == 200, r.text
    return auth, t, tender, sid, r.json()["id"]


class TestSelectionParamContract:

    def test_add_candidate_missing_product_id_is_400(self, client):
        c, db = client
        auth, t, _, _, vid = _setup(c, db)
        r = c.post(f"/api/selection-versions/{vid}/candidates",
                   json={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert "canonical_product_id" in r.json()["detail"]

    def test_add_candidate_non_integer_is_400(self, client):
        c, db = client
        auth, t, _, _, vid = _setup(c, db)
        r = c.post(f"/api/selection-versions/{vid}/candidates",
                   json={"tenant_id": t.id, "canonical_product_id": "abc"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert "canonical_product_id" in r.json()["detail"]

    def test_upsert_match_missing_ids_is_400(self, client):
        c, db = client
        auth, t, _, _, vid = _setup(c, db)
        r = c.post(f"/api/selection-versions/{vid}/matches",
                   json={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert "requirement_id" in r.json()["detail"]

    def test_confirm_missing_candidate_is_400(self, client):
        c, db = client
        auth, t, _, sid, vid = _setup(c, db)
        # 先推进到 REVIEWING（confirm 的状态门禁在参数校验之后才会命中）
        r = c.post(f"/api/selection-versions/{vid}/submit",
                   json={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        r = c.post(f"/api/selection-versions/{vid}/confirm",
                   json={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert "candidate_id" in r.json()["detail"]

    def test_valid_candidate_still_accepted(self, client):
        """参数校验不得影响正常写入（防过度收紧）。"""
        c, db = client
        auth, t, _, _, vid = _setup(c, db)
        p = _canonical_product(db, t.id, "服务器", brand="华为", model="2288H")
        r = c.post(f"/api/selection-versions/{vid}/candidates",
                   json={"tenant_id": t.id, "canonical_product_id": p.id},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["model"] == "2288H"

    def test_invalid_enforcement_lists_allowed_values(self, client):
        c, db = client
        auth, t, _, _, vid = _setup(c, db)
        r = c.post(f"/api/selection-versions/{vid}/requirements",
                   json={"tenant_id": t.id, "normalized_requirement": "CPU>=16",
                         "enforcement": "MANDATORY"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        detail = r.json()["detail"]
        assert "HARD" in detail and "WARNING" in detail
