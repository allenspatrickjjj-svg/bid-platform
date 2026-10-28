"""Phase 55 — 招标文件解析结果「一键分发自动填充」后端测试。

覆盖授权红线与产品契约：
- 七区段分发（basic/score/abolishments/tasks/inquiries/letters/milestones）落库正确性；
- 新建 / 既有招标两路径；中文评分类别→英文枚举；max→max_score/权重归一；
- 幂等去重（重复分发不产生重复记录）；
- 按域 RBAC（任一勾选区段缺权 → 403，整体 fail-closed）；
- 跨租户目标项目/招标 → 404；
- engine=simulated 默认 409 拒绝，显式 allow_simulated 才放行；
- 只写草稿/待办，不触碰批准/冻结。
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
from models import (BidDocument, BizProject, BizScoreItem, CanonicalBidTask,
                    CanonicalInquiry, LegacyUserMembership, Membership,
                    Organization, ProjectMilestone, Role, ScoreCard, Tender,
                    TenantUser, User)

ENDPOINT = "/api/v11/doc-autofill"

ALL_PERMS = ("tender.write", "task.write", "inquiry.write", "milestone.write")


def _parsed(engine: str = "llm") -> dict:
    """一份结构完整、来自『原文』的解析结果（deadline 取未来，可倒排）。"""
    return {
        "engine": engine,
        "filename": "智慧城市招标文件.pdf",
        "project_info": {
            "project_name": "某市智慧城市政务云平台建设项目",
            "project_code": "ZB2026-0817",
            "tenderer": "某市大数据管理局",
            "agency": "某省招标代理有限公司",
            "budget": "1280 万元",
            "deadline": "2030-09-20 10:00",
            "open_time": "2030-09-20 10:30",
        },
        "score_items": [
            {"category": "技术", "name": "技术方案", "max": 40, "requirement": "架构先进"},
            {"category": "技术", "name": "技术指标", "max": 20, "requirement": "参数满足"},
            {"category": "商务", "name": "售后服务", "max": 20, "requirement": "7x24 响应"},
            {"category": "价格", "name": "投标报价", "max": 20, "requirement": "最低价基准"},
        ],
        "abolishments": ["超过最高限价"],
        "risks": [
            {"type": "矛盾", "desc": "存储容量 P.32 与 P.57 不一致"},
            {"type": "模糊", "desc": "业绩要求年限未明确"},
        ],
        "tasks": [
            {"name": "技术方案编制", "assignee": "技术负责人", "deadline": "09-12",
             "status": "未开始"},
            {"name": "报价测算", "assignee": "报价负责人", "deadline": "09-16",
             "status": "未开始"},
        ],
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


def _bid_document(db, tenant_id: int, parsed: dict) -> BidDocument:
    doc = BidDocument(tenant_id=tenant_id, project_id=None,
                      filename=parsed["filename"], file_type="pdf",
                      status="已解析", engine=parsed["engine"],
                      content="x", parsed_json=json.dumps(parsed, ensure_ascii=False))
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def _biz_project(db, tenant_id, name):
    row = BizProject(tenant_id=tenant_id, name=name, code=f"P-{name}", status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestBasicSection:

    def test_basic_creates_project_and_tender(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55b1")
        r = client.post(ENDPOINT, headers=headers,
                        json={"tenant_id": tenant.id, "sections": ["basic"],
                              "parsed": _parsed()})
        assert r.status_code == 200, r.text
        out = r.json()
        sec = out["sections"]["basic"]
        assert sec["status"] == "ok" and sec["created"] == 2
        pid, tid = sec["ids"]["project_id"], sec["ids"]["tender_id"]

        proj = db.query(BizProject).filter_by(id=pid).one()
        assert proj.name == "某市智慧城市政务云平台建设项目"
        assert proj.code == "ZB2026-0817"
        tender = db.query(Tender).filter_by(id=tid).one()
        assert tender.biz_project_id == pid
        assert tender.tenderer == "某市大数据管理局"
        assert tender.agency == "某省招标代理有限公司"
        assert tender.budget == pytest.approx(1280.0)
        assert tender.bid_deadline == "2030-09-20 10:00"
        assert tender.open_time == "2030-09-20 10:30"

    def test_basic_into_existing_project_creates_tender_only(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55b2")
        proj = _biz_project(db, tenant.id, "既有项目")
        r = client.post(ENDPOINT, headers=headers,
                        json={"tenant_id": tenant.id, "sections": ["basic"],
                              "project_id": proj.id, "parsed": _parsed()})
        assert r.status_code == 200, r.text
        sec = r.json()["sections"]["basic"]
        assert sec["ids"]["project_id"] == proj.id
        # 项目复用（created 仅招标 1 个）
        assert sec["created"] == 1
        assert db.query(Tender).filter_by(biz_project_id=proj.id).count() == 1

    def test_basic_idempotent_second_run_reuses(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55b3")
        body = {"tenant_id": tenant.id, "sections": ["basic"], "parsed": _parsed()}
        r1 = client.post(ENDPOINT, headers=headers, json=body).json()
        r2 = client.post(ENDPOINT, headers=headers, json=body).json()
        assert r2["sections"]["basic"]["created"] == 0
        assert r2["project_id"] == r1["project_id"]
        assert r2["tender_id"] == r1["tender_id"]
        assert db.query(BizProject).filter_by(tenant_id=tenant.id).count() == 1
        assert db.query(Tender).filter_by(tenant_id=tenant.id).count() == 1

    def test_basic_missing_project_name_errors(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55b4")
        parsed = _parsed()
        parsed["project_info"]["project_name"] = ""
        r = client.post(ENDPOINT, headers=headers,
                        json={"tenant_id": tenant.id, "sections": ["basic"],
                              "parsed": parsed})
        assert r.status_code == 200  # 区段级错误收集，不整体 500
        sec = r.json()["sections"]["basic"]
        assert sec["status"] == "error" and "项目名称" in sec["note"]


class TestScoreSection:

    def test_score_card_and_items_with_category_mapping(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55s1")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "score"], "parsed": _parsed()})
        assert r.status_code == 200, r.text
        out = r.json()
        tid = out["tender_id"]
        card = db.query(ScoreCard).filter_by(tender_id=tid).one()
        assert card.total_score == pytest.approx(100.0)
        items = db.query(BizScoreItem).filter_by(score_card_id=card.id).all()
        assert len(items) == 4
        by_name = {i.name: i for i in items}
        assert by_name["技术方案"].category == "technical"
        assert by_name["售后服务"].category == "business"
        assert by_name["投标报价"].category == "price"
        assert by_name["技术方案"].max_score == 40
        # 权重按满分归一（40/100）
        assert by_name["技术方案"].weight == pytest.approx(0.4)
        # 草稿态，不冻结
        assert card.status == "draft"

    def test_score_idempotent_dedup(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55s2")
        body = {"tenant_id": tenant.id, "sections": ["basic", "score"],
                "parsed": _parsed()}
        client.post(ENDPOINT, headers=headers, json=body)
        r2 = client.post(ENDPOINT, headers=headers, json=body).json()
        sec = r2["sections"]["score"]
        # 第二次复用评分卡，4 项全部按 (name,category) 去重
        assert sec["ids"]["card_created"] is False
        assert sec["created"] == 0 and sec["skipped"] == 4
        tid = r2["tender_id"]
        assert db.query(BizScoreItem).join(
            ScoreCard, BizScoreItem.score_card_id == ScoreCard.id).filter(
            ScoreCard.tender_id == tid).count() == 4


class TestTasksInquiriesMilestones:

    def test_tasks_persisted_as_draft_todos(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55t1")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["basic", "tasks"],
            "parsed": _parsed()}).json()
        sec = r["sections"]["tasks"]
        assert sec["status"] == "ok" and sec["created"] == 2
        tid = r["tender_id"]
        tasks = db.query(CanonicalBidTask).filter_by(tender_id=tid).all()
        assert {t.name for t in tasks} == {"技术方案编制", "报价测算"}
        assert all(t.status == "未开始" for t in tasks)
        assert all(t.created_by == "admin" for t in tasks)

    def test_inquiries_generated_as_pending_letter(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55i1")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["basic", "inquiries"],
            "parsed": _parsed()}).json()
        assert r["sections"]["inquiries"]["created"] == 2
        rows = db.query(CanonicalInquiry).filter_by(tender_id=r["tender_id"]).all()
        # 待发函草稿，绝不自动发函
        assert all(x.status == "待发函" for x in rows)
        assert any("存储容量" in x.question for x in rows)

    def test_milestones_backplanned_seven_nodes(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55m1")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["basic", "milestones"],
            "parsed": _parsed()}).json()
        sec = r["sections"]["milestones"]
        assert sec["status"] == "ok" and sec["created"] == 7
        rows = db.query(ProjectMilestone).filter_by(
            tender_id=r["tender_id"]).all()
        assert len(rows) == 7

    def test_milestones_no_deadline_reports_section_error(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55m2")
        parsed = _parsed()
        parsed["project_info"]["deadline"] = ""
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["basic", "milestones"],
            "parsed": parsed}).json()
        assert r["sections"]["milestones"]["status"] == "error"
        assert len(r["errors"]) == 1 and r["errors"][0]["section"] == "milestones"


class TestDocumentIdPath:

    def test_distribute_from_persisted_bid_document(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55d1")
        doc = _bid_document(db, tenant.id, _parsed())
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["basic"],
            "document_id": doc.id})
        assert r.status_code == 200, r.text
        assert r.json()["sections"]["basic"]["created"] == 2

    def test_cross_tenant_document_not_loaded(self, api_env):
        # 文档载入发生在分发前（缺文档无法解析）→ 路由级 400，且不写任何数据
        client, db, t_a, h_a = _setup_actor(api_env, "p55d2a")
        doc = _bid_document(db, t_a.id, _parsed())
        _c2, _db2, t_b, h_b = _setup_actor(api_env, "p55d2b")
        r = client.post(ENDPOINT, headers=h_b, json={
            "tenant_id": t_b.id, "sections": ["basic"],
            "document_id": doc.id})
        assert r.status_code == 400
        assert db.query(BizProject).filter_by(tenant_id=t_b.id).count() == 0


class TestAuthorization:

    def test_missing_task_permission_denied_entire_request(self, api_env):
        # 只有招标写权限，勾选 tasks（需 task.write）→ 403，且不发生 basic 写入
        client, db, tenant, headers = _setup_actor(
            api_env, "p55a1", perms=("tender.write",))
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "tasks"], "parsed": _parsed()})
        assert r.status_code == 403
        assert db.query(BizProject).filter_by(tenant_id=tenant.id).count() == 0

    def test_missing_inquiry_permission_denied(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, "p55a2",
            perms=("tender.write", "task.write", "milestone.write"))
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["inquiries"], "parsed": _parsed()})
        assert r.status_code == 403

    def test_empty_sections_rejected(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55a3")
        r = client.post(ENDPOINT, headers=headers,
                        json={"tenant_id": tenant.id, "sections": [],
                              "parsed": _parsed()})
        assert r.status_code == 400

    def test_unknown_section_rejected(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55a4")
        r = client.post(ENDPOINT, headers=headers,
                        json={"tenant_id": tenant.id, "sections": ["bogus"],
                              "parsed": _parsed()})
        assert r.status_code == 400

    def test_cross_tenant_target_project_404(self, api_env):
        client, db, t_a, h_a = _setup_actor(api_env, "p55a5a")
        proj = _biz_project(db, t_a.id, "甲项目")
        _c2, _db2, t_b, h_b = _setup_actor(api_env, "p55a5b")
        r = client.post(ENDPOINT, headers=h_b, json={
            "tenant_id": t_b.id, "sections": ["basic"],
            "project_id": proj.id, "parsed": _parsed()})
        assert r.status_code == 404

    def test_cross_tenant_target_tender_404(self, api_env):
        client, db, t_a, h_a = _setup_actor(api_env, "p55a6a")
        out = client.post(ENDPOINT, headers=h_a, json={
            "tenant_id": t_a.id, "sections": ["basic"],
            "parsed": _parsed()}).json()
        tender_id = out["tender_id"]
        _c2, _db2, t_b, h_b = _setup_actor(api_env, "p55a6b")
        r = client.post(ENDPOINT, headers=h_b, json={
            "tenant_id": t_b.id, "sections": ["score"],
            "tender_id": tender_id, "parsed": _parsed()})
        assert r.status_code == 404


class TestSimulatedGuard:

    def test_simulated_blocked_by_default(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55g1")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id, "sections": ["basic", "tasks"],
            "parsed": _parsed(engine="simulated")})
        assert r.status_code == 409
        body = r.json()
        assert body["error_code"] == "SIMULATED_PARSE_REQUIRES_CONFIRM"
        assert isinstance(body["detail"], str) and "模拟" in body["detail"]
        # 阻断发生在任何写入前
        assert db.query(BizProject).filter_by(tenant_id=tenant.id).count() == 0

    def test_simulated_allowed_with_explicit_flag(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p55g2")
        r = client.post(ENDPOINT, headers=headers, json={
            "tenant_id": tenant.id,
            "sections": ["basic", "score", "abolishments", "tasks",
                         "inquiries", "letters", "milestones"],
            "allow_simulated": True, "parsed": _parsed(engine="simulated")})
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["engine"] == "simulated"
        for name, sec in out["sections"].items():
            assert sec["status"] == "ok", (name, sec)

