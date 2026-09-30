"""V1.0-09 — 评分 + 策略域 REST API 测试。

覆盖：
- 评分卡 / 评分项 / 证据 的创建、列出、加权得分、更新评分项。
- 投标策略 / SWOT 要素（机会/风险/优势/劣势）创建与聚合。
- 跨租户访问拒绝（404 不暴露存在性）。
- 认证保护（未登录 → 401）。

测试隔离（V1.0-05 红线）：独立临时 SQLite :memory: + StaticPool + dependency_overrides。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from auth import hash_password
from database import Base, get_db
from models import (
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
    TenantUser,
    User,
)
import rbac as rbac_service
import tenant as tenant_service
import tender as tender_service
import scoring as scoring_service
import main as app_main


# 历史功能测试在「已授权 actor 操作其所属租户」的语义下进行；本 helper 仅把
# 演示账号 admin 绑定到该测试实际创建的租户，并授予该测试族所需的最小权限
# （tender.read / tender.write / strategy.write），不扩大授权范围。
_SCORESTRATEGY_PERMS = ("tender.read", "tender.write", "strategy.write")


def _bind_admin_to_tenant(db, tenant):
    rbac_service.ensure_system_rbac(db)
    user = db.query(User).filter_by(username="admin").first()
    principal = TenantUser(
        tenant_id=tenant.id, username=f"admin#{tenant.id}",
        name="admin", password_hash=hash_password("x"), status="active",
    )
    db.add(principal)
    db.commit()
    db.refresh(principal)
    db.add(LegacyUserMembership(
        user_id=user.id, tenant_id=tenant.id,
        tenant_user_id=principal.id, role_code="member"))
    role = Role(tenant_id=tenant.id, code=f"ops-{tenant.id}",
                name="ops", is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in _SCORESTRATEGY_PERMS:
        rbac_service.assign_permission_to_role(db, role.id, code)
    org = Organization(tenant_id=tenant.id, code=f"org-{tenant.id}", name="org")
    db.add(org)
    db.commit()
    db.refresh(org)
    db.add(Membership(
        tenant_id=tenant.id, organization_id=org.id,
        user_id=principal.id, role_code=role.code))
    db.commit()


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
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _make_tenant(db, code="t1"):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    _bind_admin_to_tenant(db, t)
    return t


def _make_tender(db, tenant_id, title="招标A"):
    t = tender_service.create_tender(db, tenant_id, title=title)
    db.commit()
    return t


# =====================================================================
# 评分卡 / 评分项 / 证据 / 加权
# =====================================================================

class TestScoringApi:

    def test_score_card_and_items_flow(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)

        # 建评分卡
        r = c.post(f"/api/tenants/{t.id}/score-cards",
                   json={"tender_id": tdr.id, "name": "政务云评分卡",
                         "total_score": 100}, headers=auth)
        assert r.status_code == 200, r.text
        cid = r.json()["id"]

        # 建评分项
        r = c.post(f"/api/score-cards/{cid}/items",
                   json={"tenant_id": t.id, "name": "技术方案", "category": "technical",
                         "weight": 0.6, "max_score": 60}, headers=auth)
        assert r.status_code == 200, r.text
        iid = r.json()["id"]

        # 更新评分项（AI 推荐分）
        r = c.patch(f"/api/score-items/{iid}",
                    json={"tenant_id": t.id, "current_score": 50}, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["current_score"] == 50

        # 加权得分
        r = c.get(f"/api/score-cards/{cid}/weighted?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200
        assert abs(r.json()["weighted_total"] - 30.0) < 1e-6  # 50 * 0.6

        # 证据
        r = c.post(f"/api/score-items/{iid}/evidences",
                   json={"tenant_id": t.id, "title": "等保证书",
                         "source": "合同附件"}, headers=auth)
        assert r.status_code == 200, r.text
        r = c.get(f"/api/score-items/{iid}/evidences?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1

        # 列表
        r = c.get(f"/api/tenants/{t.id}/score-cards", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1
        r = c.get(f"/api/score-cards/{cid}/items?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1

    def test_score_card_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "sa")
        t2 = _make_tenant(db, "sb")
        tdr = _make_tender(db, t1.id)
        cid = c.post(f"/api/tenants/{t1.id}/score-cards",
                     json={"tender_id": tdr.id, "name": "卡片"}, headers=auth).json()["id"]
        # t2 访问 t1 的评分卡 items → 404
        r = c.get(f"/api/score-cards/{cid}/items?tenant_id={t2.id}", headers=auth)
        assert r.status_code == 404
        # t2 详情 → 404
        r = c.get(f"/api/score-cards/{cid}?tenant_id={t2.id}", headers=auth)
        assert r.status_code == 404

    def test_unauthenticated_401(self, client):
        c, db = client
        t = _make_tenant(db)
        assert c.get(f"/api/tenants/{t.id}/score-cards").status_code == 401


# =====================================================================
# 投标策略 / SWOT
# =====================================================================

class TestStrategyApi:

    def test_strategy_and_swot_flow(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)

        r = c.post(f"/api/tenants/{t.id}/strategies",
                   json={"tender_id": tdr.id, "name": "差异化策略",
                         "competitive_strategy": "differentiation",
                         "summary": "主打国产化与安全合规"}, headers=auth)
        assert r.status_code == 200, r.text
        sid = r.json()["id"]

        # 机会 / 风险 / 优势 / 劣势
        c.post(f"/api/strategies/{sid}/opportunities",
               json={"tenant_id": t.id, "content": "预算充足", "source": "招标公告"}, headers=auth)
        c.post(f"/api/strategies/{sid}/risks",
               json={"tenant_id": t.id, "content": "工期紧张", "level": "high",
                     "mitigation": "加派人力"}, headers=auth)
        c.post(f"/api/strategies/{sid}/strengths",
               json={"tenant_id": t.id, "content": "自主可控产品线"}, headers=auth)
        c.post(f"/api/strategies/{sid}/weaknesses",
               json={"tenant_id": t.id, "content": "行业案例少"}, headers=auth)

        r = c.get(f"/api/strategies/{sid}/swot?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200, r.text
        swot = r.json()
        assert len(swot["opportunities"]) == 1
        assert len(swot["risks"]) == 1
        assert len(swot["strengths"]) == 1
        assert len(swot["weaknesses"]) == 1

        r = c.get(f"/api/tenants/{t.id}/strategies", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1

    def test_invalid_competitive_strategy_400(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        r = c.post(f"/api/tenants/{t.id}/strategies",
                   json={"tender_id": tdr.id, "name": "x",
                         "competitive_strategy": "not_a_strategy"}, headers=auth)
        assert r.status_code == 400

    def test_strategy_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "sa")
        t2 = _make_tenant(db, "sb")
        tdr = _make_tender(db, t1.id)
        sid = c.post(f"/api/tenants/{t1.id}/strategies",
                     json={"tender_id": tdr.id, "name": "s"}, headers=auth).json()["id"]
        r = c.get(f"/api/strategies/{sid}/swot?tenant_id={t2.id}", headers=auth)
        assert r.status_code == 404


class TestProvenanceApi:
    """Phase 12.2 — provenance 三字段 REST 透传。"""

    def test_create_strategy_source_passthrough_and_default(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        r = c.post(f"/api/tenants/{t.id}/strategies",
                   json={"tender_id": tdr.id, "name": "带来源策略",
                         "source_type": "tender_analysis",
                         "source_ref": "招标公告第 4 章", "created_by": "user-9"},
                   headers=auth)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["source_type"] == "tender_analysis"
        assert body["source_ref"] == "招标公告第 4 章"
        assert body["created_by"] == "user-9"

        r2 = c.post(f"/api/tenants/{t.id}/strategies",
                    json={"tender_id": tdr.id, "name": "默认来源"}, headers=auth)
        assert r2.status_code == 200 and r2.json()["source_type"] == "human"

    def test_swot_add_with_provenance_roundtrip(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "s"}, headers=auth).json()["id"]
        r = c.post(f"/api/strategies/{sid}/strengths",
                   json={"tenant_id": t.id, "content": "CMMI5",
                         "source_type": "capability",
                         "source_ref": "企业能力库/资质", "created_by": "user-3"},
                   headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["source_type"] == "capability"
        swot = c.get(f"/api/strategies/{sid}/swot?tenant_id={t.id}",
                     headers=auth).json()
        assert swot["strengths"][0]["source_ref"] == "企业能力库/资质"

    def test_invalid_source_type_400(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "s"}, headers=auth).json()["id"]
        r = c.post(f"/api/strategies/{sid}/opportunities",
                   json={"tenant_id": t.id, "content": "x",
                         "source_type": "bogus"}, headers=auth)
        assert r.status_code == 400
        r2 = c.post(f"/api/tenants/{t.id}/strategies",
                    json={"tender_id": tdr.id, "name": "s2",
                          "source_type": "bogus"}, headers=auth)
        assert r2.status_code == 400

    def test_swot_add_default_human(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "s"}, headers=auth).json()["id"]
        r = c.post(f"/api/strategies/{sid}/weaknesses",
                   json={"tenant_id": t.id, "content": "无来源"}, headers=auth)
        assert r.status_code == 200 and r.json()["source_type"] == "human"


class TestStrategyApprovalApi:
    """Phase 12.5a — 策略状态流转 / 版本 REST 面。"""

    def test_submit_approve_and_versions_flow(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "审批流策略"},
                     headers=auth).json()["id"]

        r = c.post(f"/api/strategies/{sid}/submit",
                   json={"tenant_id": t.id, "note": "提交评审", "created_by": "user-1"},
                   headers=auth)
        assert r.status_code == 200 and r.json()["status"] == "submitted"

        # 未批准时 approved-version 必须为 null（下游 fail closed）
        r = c.get(f"/api/strategies/{sid}/approved-version?tenant_id={t.id}",
                  headers=auth)
        assert r.status_code == 200 and r.json() is None

        r = c.post(f"/api/strategies/{sid}/approve",
                   json={"tenant_id": t.id, "note": "人工批准", "created_by": "boss-1"},
                   headers=auth)
        assert r.status_code == 200 and r.json()["status"] == "approved"

        r = c.get(f"/api/strategies/{sid}/versions?tenant_id={t.id}", headers=auth)
        versions = r.json()
        assert [v["version_no"] for v in versions] == [1, 2]
        assert versions[-1]["status"] == "approved"

        r = c.get(f"/api/strategies/{sid}/approved-version?tenant_id={t.id}",
                  headers=auth)
        assert r.json()["version_no"] == 2 and r.json()["created_by"] == "boss-1"

    def test_approve_without_operator_400(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "s"}, headers=auth).json()["id"]
        c.post(f"/api/strategies/{sid}/submit",
               json={"tenant_id": t.id, "created_by": "user-1"}, headers=auth)
        r = c.post(f"/api/strategies/{sid}/approve",
                   json={"tenant_id": t.id}, headers=auth)
        assert r.status_code == 400

    def test_illegal_transition_400(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "s"}, headers=auth).json()["id"]
        r = c.post(f"/api/strategies/{sid}/approve",
                   json={"tenant_id": t.id, "created_by": "boss"}, headers=auth)
        assert r.status_code == 400      # draft 不能直达 approved

    def test_reject_and_resubmit(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "s"}, headers=auth).json()["id"]
        c.post(f"/api/strategies/{sid}/submit",
               json={"tenant_id": t.id, "created_by": "user-1"}, headers=auth)
        r = c.post(f"/api/strategies/{sid}/reject",
                   json={"tenant_id": t.id, "reason": "风险论证不足",
                         "created_by": "boss-1"}, headers=auth)
        assert r.status_code == 200 and r.json()["status"] == "rejected"
        r2 = c.post(f"/api/strategies/{sid}/submit",
                    json={"tenant_id": t.id, "note": "修订后再提",
                          "created_by": "user-1"}, headers=auth)
        assert r2.status_code == 200 and r2.json()["status"] == "submitted"

    def test_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "va")
        t2 = _make_tenant(db, "vb")
        tdr1 = _make_tender(db, t1.id)
        sid = c.post(f"/api/tenants/{t1.id}/strategies",
                     json={"tender_id": tdr1.id, "name": "s"}, headers=auth).json()["id"]
        c.post(f"/api/strategies/{sid}/submit",
               json={"tenant_id": t1.id, "created_by": "user-1"}, headers=auth)
        r = c.post(f"/api/strategies/{sid}/approve",
                   json={"tenant_id": t2.id, "created_by": "boss"}, headers=auth)
        assert r.status_code == 404
        r2 = c.get(f"/api/strategies/{sid}/versions?tenant_id={t2.id}", headers=auth)
        assert r2.status_code == 404

class TestScoreDrivenApi:
    """Phase 12.3 — 评分驱动 SWOT 生成端点。"""

    def test_generate_swot_from_score_card_flow(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        card = scoring_service.create_score_card(db, t.id, tdr.id, "技术卡")
        for name, weight, cur in (("技术方案", 0.3, 8.0), ("业绩案例", 0.4, 10.0)):
            it = scoring_service.add_score_item(db, t.id, card.id, name,
                                                weight=weight, max_score=10.0,
                                                target_score=10.0)
            scoring_service.update_score_item(db, it.id, current_score=cur)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "评分驱动"},
                     headers=auth).json()["id"]

        r = c.post(f"/api/strategies/{sid}/swot/from-score-card",
                   json={"tenant_id": t.id, "card_id": card.id, "created_by": "user-1"},
                   headers=auth)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["created_count"] == 2
        assert body["source_type"] == "score_item"

        swot = c.get(f"/api/strategies/{sid}/swot?tenant_id={t.id}", headers=auth).json()
        rows = swot["risks"] + swot["strengths"] + swot["weaknesses"] + swot["opportunities"]
        assert len(rows) == 2
        assert all(row["score_item_id"] for row in rows)      # FK 真实接通，不再恒 NULL
        assert all(row["source_type"] == "score_item" for row in rows)

    def test_generate_swot_idempotent(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        tdr = _make_tender(db, t.id)
        card = scoring_service.create_score_card(db, t.id, tdr.id, "卡")
        it = scoring_service.add_score_item(db, t.id, card.id, "技术方案", weight=0.3,
                                            max_score=10.0, target_score=10.0)
        scoring_service.update_score_item(db, it.id, current_score=8.0)
        sid = c.post(f"/api/tenants/{t.id}/strategies",
                     json={"tender_id": tdr.id, "name": "s"}, headers=auth).json()["id"]
        url = f"/api/strategies/{sid}/swot/from-score-card"
        r1 = c.post(url, json={"tenant_id": t.id, "card_id": card.id}, headers=auth)
        r2 = c.post(url, json={"tenant_id": t.id, "card_id": card.id}, headers=auth)
        assert r1.json()["created_count"] == 1
        assert r2.json()["created_count"] == 0 and r2.json()["skipped_existing"] == 1

    def test_generate_swot_cross_tenant_404(self, client):
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "ga")
        t2 = _make_tenant(db, "gb")
        tdr1 = _make_tender(db, t1.id)
        card1 = scoring_service.create_score_card(db, t1.id, tdr1.id, "卡1")
        sid2 = c.post(f"/api/tenants/{t2.id}/strategies",
                      json={"tender_id": _make_tender(db, t2.id).id, "name": "s"},
                      headers=auth).json()["id"]
        r = c.post(f"/api/strategies/{sid2}/swot/from-score-card",
                   json={"tenant_id": t2.id, "card_id": card1.id}, headers=auth)
        assert r.status_code == 404