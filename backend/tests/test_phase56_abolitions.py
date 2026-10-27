"""Phase 56 — 废标/否决条款「一键分发自动填充」后端测试。

消费解析器早已产出、但此前从未落库的 ``abolishments``（废标/否决条款）字段，
经 Phase 55 分发中枢的第六区段 ``abolishments`` 落入既有 ``requirements`` 表。

红线契约（本文件逐项锁定）：
- 落库靶唯一：``Requirement(category="disqualification", requirement_type="must")``，
  名称=条款原文；**无新表、无迁移、无新权限点**（复用 tender.write）。
- **只作投标前自查清单**：不触发/不改变任何废标、否决或招标/投标状态判定。
- 幂等：仅与同一招标下既有 disqualification 项按 (category,name) 去重，
  不触碰人工录入的 qualification/technical/business 要求。
- 空列表 / 缺招标锚点 → 区段级错误隔离，不整体 500、不写脏数据。
- engine=simulated 默认 409，显式 allow_simulated 才放行。
- 按域 RBAC：缺 tender.write → 整请求 403；跨租户招标 → 404。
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
import tender as tender_service
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (LegacyUserMembership, Membership, Organization,
                    Requirement, Role, Tender, TenantUser, User)

ENDPOINT = "/api/v11/doc-autofill"

ALL_PERMS = ("tender.write", "task.write", "inquiry.write", "milestone.write")

# 与 routers/biddoc._simulate_analysis 内置示例同形的 4 条废标/否决条款
SAMPLE_ABOLISHMENTS = [
    "未按规定时间递交投标文件",
    "投标报价超过最高限价",
    "未响应带★号的关键技术参数",
    "资格证明文件不齐全",
]


def _parsed(engine: str = "llm", *, abolishments=None) -> dict:
    return {
        "engine": engine,
        "filename": "废标条款测试招标文件.pdf",
        "project_info": {
            "project_name": "Phase56 废标条款落库测试项目",
            "project_code": "P56-2026-001",
            "tenderer": "某采购人",
            "agency": "某代理机构",
            "budget": "500 万元",
            "deadline": "2030-11-11 09:30",
            "open_time": "2030-11-11 10:00",
        },
        "score_items": [
            {"category": "技术", "name": "技术方案", "max": 100},
        ],
        "abolishments": (SAMPLE_ABOLISHMENTS if abolishments is None
                         else abolishments),
        "risks": [],
        "tasks": [],
    }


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


def _setup_actor(api_env, code, perms=ALL_PERMS):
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


def _disq_rows(db, tenant_id, tender_id):
    return (db.query(Requirement)
            .filter(Requirement.tenant_id == tenant_id,
                    Requirement.tender_id == tender_id,
                    Requirement.category == "disqualification")
            .order_by(Requirement.id).all())


class TestAbolishmentsPersistence:

    def test_abolishments_written_as_disqualification_requirements(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p56w1")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "abolishments"],
            "parsed": _parsed()})
        assert r.status_code == 200, r.text
        out = r.json()
        sec = out["sections"]["abolishments"]
        assert sec["status"] == "ok" and sec["created"] == 4
        assert sec["skipped"] == 0 and len(sec["ids"]) == 4
        rows = _disq_rows(db, tenant.id, out["tender_id"])
        assert [x.name for x in rows] == SAMPLE_ABOLISHMENTS
        # 落库语义：must + 自查来源；section_id 留空（无章节锚点）
        assert all(x.requirement_type == "must" for x in rows)
        assert all(x.section_id is None for x in rows)
        assert all(x.source_ref and "废标" in x.source_ref for x in rows)
        # note 必须明示「仅自查、不自动判定废标」
        assert "自查" in sec["note"] and "不自动判定废标" in sec["note"]

    def test_blank_and_duplicate_clauses_normalised(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p56w2")
        parsed = _parsed(abolishments=[
            "  超过最高限价  ", "", "超过最高限价", "未缴纳投标保证金", None])
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "abolishments"], "parsed": parsed}).json()
        sec = r["sections"]["abolishments"]
        # strip 后唯一两条；payload 内重复一条计入去重
        assert sec["created"] == 2 and sec["skipped"] == 1
        names = sorted(x.name for x in _disq_rows(db, tenant.id, r["tender_id"]))
        assert names == ["未缴纳投标保证金", "超过最高限价"]

    def test_idempotent_second_distribute_dedups(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p56w3")
        body = {"tenant_id": tenant.id,
                "sections": ["basic", "abolishments"], "parsed": _parsed()}
        r1 = client.post(ENDPOINT, headers=headers, json=body).json()
        r2 = client.post(ENDPOINT, headers=headers, json=body).json()
        sec = r2["sections"]["abolishments"]
        assert sec["created"] == 0 and sec["skipped"] == 4
        assert _disq_rows(db, tenant.id, r1["tender_id"]).__len__() == 4

    def test_coexists_with_manual_qualification_and_technical(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p56w4")
        out = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["basic"],
            "parsed": _parsed()}).json()
        tid = out["tender_id"]
        # 人工录入的准入资格 + 技术要求，绝不应被废标分发误去重/误改
        tender_service.add_requirement(
            db, tenant.id, tid, "具备信息系统集成资质", category="qualification")
        tender_service.add_requirement(
            db, tenant.id, tid, "交付周期不超过 90 天", category="technical")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["abolishments"],
            "tender_id": tid, "parsed": _parsed()}).json()
        assert r["sections"]["abolishments"]["created"] == 4
        all_rows = db.query(Requirement).filter_by(
            tenant_id=tenant.id, tender_id=tid).all()
        cats = {}
        for row in all_rows:
            cats.setdefault(row.category, []).append(row.name)
        assert len(cats["disqualification"]) == 4
        assert cats["qualification"] == ["具备信息系统集成资质"]
        assert cats["technical"] == ["交付周期不超过 90 天"]
        # 同名但不同 category 不算重复：人工技术项不受影响
        assert len(all_rows) == 6

    def test_only_self_check_rows_no_verdict_state_change(self, api_env):
        # 红线：分发只生成自查清单，绝不改写招标状态或产生任何否决结论
        client, db, tenant, headers = _setup_actor(api_env, "p56w5")
        out = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "abolishments"],
            "parsed": _parsed()}).json()
        tid = out["tender_id"]
        tender = db.query(Tender).filter_by(id=tid).one()
        # 招标仍为常规态，无废标/否决标记字段被写入
        assert not getattr(tender, "disqualified", False)
        assert _disq_rows(db, tenant.id, tid).__len__() == 4


class TestSectionErrorIsolation:

    def test_empty_abolishments_reports_section_error(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p56e1")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "abolishments"],
            "parsed": _parsed(abolishments=[])}).json()
        sec = r["sections"]["abolishments"]
        assert sec["status"] == "error"
        assert "废标" in sec["note"]
        assert len(r["errors"]) == 1 and r["errors"][0]["section"] == "abolishments"
        # basic 仍成功，且废标区段零写入
        assert r["sections"]["basic"]["status"] == "ok"
        assert _disq_rows(db, tenant.id, r["tender_id"]).__len__() == 0

    def test_missing_tender_anchor_reports_section_error(self, api_env):
        # 只勾选 abolishments、不提供 basic/tender → 无锚点，区段错误且不写入
        client, db, tenant, headers = _setup_actor(api_env, "p56e2")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["abolishments"],
            "parsed": _parsed()}).json()
        sec = r["sections"]["abolishments"]
        assert sec["status"] == "error" and "招标" in sec["note"]
        assert db.query(Requirement).filter_by(
            tenant_id=tenant.id).count() == 0


class TestAuthorizationAndGuards:

    def test_missing_tender_write_permission_denied_entire_request(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, "p56a1", perms=("task.write",))
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["abolishments"], "parsed": _parsed()})
        assert r.status_code == 403
        assert db.query(Requirement).filter_by(
            tenant_id=tenant.id).count() == 0

    def test_simulated_blocked_by_default(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p56a2")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "abolishments"],
            "parsed": _parsed(engine="simulated")})
        assert r.status_code == 409
        assert r.json()["error_code"] == "SIMULATED_PARSE_REQUIRES_CONFIRM"
        assert db.query(Requirement).filter_by(
            tenant_id=tenant.id).count() == 0

    def test_simulated_allowed_with_explicit_flag(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p56a3")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "abolishments"],
            "allow_simulated": True,
            "parsed": _parsed(engine="simulated")})
        assert r.status_code == 200, r.text
        sec = r.json()["sections"]["abolishments"]
        assert sec["status"] == "ok" and sec["created"] == 4

    def test_cross_tenant_target_tender_404(self, api_env):
        client, db, t_a, h_a = _setup_actor(api_env, "p56t1a")
        out = client.post(ENDPOINT, headers=h_a, json={
            "tenant_id": t_a.id, "sections": ["basic"],
            "parsed": _parsed()}).json()
        tender_id = out["tender_id"]
        _c2, _db2, t_b, h_b = _setup_actor(api_env, "p56t1b")
        r = client.post(ENDPOINT, headers=h_b, json={
            "tenant_id": t_b.id, "sections": ["abolishments"],
            "tender_id": tender_id, "parsed": _parsed()})
        assert r.status_code == 404
        # B 租户无任何废标项写入；A 的招标下也未被跨租户追加
        assert db.query(Requirement).filter_by(
            tenant_id=t_b.id).count() == 0
