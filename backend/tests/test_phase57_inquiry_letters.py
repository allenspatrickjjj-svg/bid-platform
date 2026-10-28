"""Phase 57 — 问询草稿升级正式澄清函（一键分发第七区段 ``letters``）后端测试。

把一键分发产出的轻量疑问点（``parsed.risks``）经 Phase 55 分发中枢的第七区段
``letters`` 落入正式 ``InquiryLetter``（澄清函）工作台，与 ``inquiries`` 区段
（轻量 CanonicalInquiry 待办）并存，复用 Phase 39.2 全套服务/HTTP/前端底座。

红线契约（本文件逐项锁定）：
- 只建**空正文 DRAFT**：``draft_body is None``、``ai_engine/ai_note is None``；
  分发时**不批量调 AI 起草、绝不自动发函**（无 SENT、``sent_by/sent_at`` 为空）。
- **无新表、无迁移、无新权限点**：复用 ``inquiry.write`` 与 inquiry_service。
- 幂等：仅与同一招标下既有 **DRAFT** 函按 question 去重；SENT/REPLIED/CLOSED/
  CANCELLED 属正式流程历史事实，不视为重复（允许就同一疑问重新拟稿）。
- 与 CanonicalInquiry 并存：同一疑问点既产轻量待办，也产正式函草稿（两实体不互通）。
- 空 risks / 缺招标锚点 → 区段级错误隔离，不整体 500、不写脏数据。
- 按域 RBAC：缺 inquiry.write → 整请求 403；跨租户招标 → 404。
- engine=simulated 默认 409，显式 allow_simulated 才放行。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import inquiry_service
import main as app_main
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (CanonicalInquiry, InquiryLetter, LegacyUserMembership,
                    Membership, Organization, Role, TenantUser, User)

ENDPOINT = "/api/v11/doc-autofill"

ALL_PERMS = ("tender.write", "task.write", "inquiry.write", "milestone.write")

SAMPLE_RISKS = [
    {"type": "矛盾", "desc": "存储容量 P.32 与 P.57 不一致"},
    {"type": "模糊", "desc": "业绩要求年限未明确"},
    {"type": "疑问", "desc": "投标保证金是否接受电子保函"},
]


def _parsed(engine: str = "llm", *, risks=None) -> dict:
    return {
        "engine": engine,
        "filename": "phase57澄清函测试招标文件.pdf",
        "project_info": {
            "project_name": "Phase57 澄清函草稿分发测试项目",
            "project_code": "P57-2026-001",
            "tenderer": "某采购人",
            "agency": "某代理机构",
            "budget": "800 万元",
            "deadline": "2030-12-01 09:30",
            "open_time": "2030-12-01 10:00",
        },
        "score_items": [
            {"category": "技术", "name": "技术方案", "max": 100},
        ],
        "abolishments": [],
        "risks": (SAMPLE_RISKS if risks is None else risks),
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


def _distribute(client, headers, tenant_id, sections, *, parsed=None,
                tender_id=None, allow_simulated=False):
    body = {"tenant_id": tenant_id, "sections": sections,
            "parsed": parsed if parsed is not None else _parsed()}
    if tender_id is not None:
        body["tender_id"] = tender_id
    if allow_simulated:
        body["allow_simulated"] = True
    return client.post(ENDPOINT, headers=headers, json=body)


def _letters(db, tenant_id, tender_id):
    return (db.query(InquiryLetter)
            .filter(InquiryLetter.tenant_id == tenant_id,
                    InquiryLetter.tender_id == tender_id)
            .order_by(InquiryLetter.id).all())


class TestLettersPersistence:

    def test_letters_created_as_empty_body_drafts(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p57w1")
        r = _distribute(client, headers, tenant.id, ["basic", "letters"])
        assert r.status_code == 200, r.text
        out = r.json()
        sec = out["sections"]["letters"]
        assert sec["status"] == "ok" and sec["created"] == 3
        assert sec["skipped"] == 0 and len(sec["ids"]) == 3
        rows = _letters(db, tenant.id, out["tender_id"])
        assert len(rows) == 3
        for row in rows:
            # 红线：只建空正文 DRAFT，不自动起草、不自动发函
            assert row.status == "DRAFT"
            assert row.draft_body is None
            assert row.ai_engine is None and row.ai_note is None
            assert row.sent_by is None and row.sent_at is None
            assert row.sent_channel is None
            assert row.created_by == "admin"
            assert row.project_id is None
            assert row.source_ref is None
        # topic/question 由 [type] desc 构造
        questions = [x.question for x in rows]
        assert "[矛盾] 存储容量 P.32 与 P.57 不一致" in questions
        assert "[模糊] 业绩要求年限未明确" in questions
        assert all(x.question.startswith("[") for x in rows)
        # note 必须明示只建草稿、不自动发函
        assert "DRAFT" in sec["note"] and "不自动发函" in sec["note"]

    def test_risks_normalised_blank_desc_filtered_default_type(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p57w2")
        parsed = _parsed(risks=[
            {"type": "  ", "desc": "  质保期多长  "},
            {"type": "矛盾", "desc": "   "},
            {"desc": "付款比例未写明"},
            "not-a-dict",
            None,
        ])
        r = _distribute(client, headers, tenant.id, ["basic", "letters"],
                        parsed=parsed).json()
        sec = r["sections"]["letters"]
        # 两条有效：空白 type → 疑问；非 dict / 空 desc 全部丢弃
        assert sec["created"] == 2 and sec["skipped"] == 0
        rows = _letters(db, tenant.id, r["tender_id"])
        questions = sorted(x.question for x in rows)
        assert questions == ["[疑问] 付款比例未写明", "[疑问] 质保期多长"]

    def test_long_desc_topic_truncated_but_question_kept(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p57w3")
        long_desc = "某个" + "非常长" * 40 + "的疑问描述"
        parsed = _parsed(risks=[{"type": "模糊", "desc": long_desc}])
        r = _distribute(client, headers, tenant.id, ["basic", "letters"],
                        parsed=parsed).json()
        row = _letters(db, tenant.id, r["tender_id"])[0]
        assert row.question == f"[模糊] {long_desc}"          # 问题全文保留
        assert len(row.topic) <= 60                            # 主题一句话截断
        assert row.topic.endswith("…")


class TestIdempotency:

    def test_second_distribute_dedups_existing_drafts(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p57d1")
        r1 = _distribute(client, headers, tenant.id,
                         ["basic", "letters"]).json()
        tid = r1["tender_id"]
        r2 = _distribute(client, headers, tenant.id, ["letters"],
                         tender_id=tid).json()
        sec = r2["sections"]["letters"]
        assert sec["created"] == 0 and sec["skipped"] == 3
        assert len(_letters(db, tenant.id, tid)) == 3

    def test_sent_letter_is_not_treated_as_duplicate(self, api_env):
        # 已进入正式流程（SENT）的同 question 不挡重新拟稿：再分发新建一封 DRAFT
        client, db, tenant, headers = _setup_actor(api_env, "p57d2")
        out = _distribute(client, headers, tenant.id,
                          ["basic", "letters"]).json()
        tid = out["tender_id"]
        target_q = "[矛盾] 存储容量 P.32 与 P.57 不一致"
        letter = next(x for x in _letters(db, tenant.id, tid)
                      if x.question == target_q)
        # 走正式服务：人工填正文 → 发函（DRAFT→SENT）
        inquiry_service.update_letter(
            db, tenant.id, letter.id, actor="admin",
            draft_body="关于存储容量矛盾的澄清函正文……")
        inquiry_service.send_letter(db, tenant.id, letter.id,
                                    sent_by="admin", sent_channel="email")
        db.commit()

        r2 = _distribute(client, headers, tenant.id, ["letters"],
                         tender_id=tid).json()
        sec = r2["sections"]["letters"]
        # target_q 已 SENT 不被去重 → 新建 1 封 DRAFT；另两条仍 DRAFT → 去重
        assert sec["created"] == 1 and sec["skipped"] == 2
        same_q = [x for x in _letters(db, tenant.id, tid)
                  if x.question == target_q]
        assert {x.status for x in same_q} == {"DRAFT", "SENT"}
        # 新建的 DRAFT 仍为空正文，绝不复制已发函正文、不自动发函
        new_draft = next(x for x in same_q if x.status == "DRAFT")
        assert new_draft.draft_body is None and new_draft.sent_by is None


class TestCoexistWithCanonicalInquiry:

    def test_inquiries_and_letters_both_persisted(self, api_env):
        # 同一疑问点：轻量待办 CanonicalInquiry 与正式函 InquiryLetter 并存
        client, db, tenant, headers = _setup_actor(api_env, "p57c1")
        r = _distribute(client, headers, tenant.id,
                        ["basic", "inquiries", "letters"]).json()
        tid = r["tender_id"]
        assert r["sections"]["inquiries"]["created"] == 3
        assert r["sections"]["letters"]["created"] == 3
        assert db.query(CanonicalInquiry).filter_by(
            tender_id=tid).count() == 3
        letters = _letters(db, tenant.id, tid)
        assert len(letters) == 3
        # 两实体 question 同形，但分别落各自表，无双写耦合
        ci_qs = {x.question for x in
                 db.query(CanonicalInquiry).filter_by(tender_id=tid).all()}
        lt_qs = {x.question for x in letters}
        assert ci_qs == lt_qs


class TestSectionErrorIsolation:

    def test_empty_risks_reports_section_error(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p57e1")
        r = _distribute(client, headers, tenant.id, ["basic", "letters"],
                        parsed=_parsed(risks=[])).json()
        sec = r["sections"]["letters"]
        assert sec["status"] == "error" and "疑问点" in sec["note"]
        assert len(r["errors"]) == 1 and r["errors"][0]["section"] == "letters"
        assert r["sections"]["basic"]["status"] == "ok"
        assert db.query(InquiryLetter).filter_by(
            tenant_id=tenant.id).count() == 0

    def test_missing_tender_anchor_reports_section_error(self, api_env):
        # 只勾 letters、不提供 basic/tender → 无锚点，区段错误且零写入
        client, db, tenant, headers = _setup_actor(api_env, "p57e2")
        r = _distribute(client, headers, tenant.id, ["letters"]).json()
        sec = r["sections"]["letters"]
        assert sec["status"] == "error" and "招标" in sec["note"]
        assert db.query(InquiryLetter).filter_by(
            tenant_id=tenant.id).count() == 0


class TestAuthorizationAndGuards:

    def test_missing_inquiry_permission_denied_entire_request(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, "p57a1",
            perms=("tender.write", "task.write", "milestone.write"))
        r = _distribute(client, headers, tenant.id, ["letters"])
        assert r.status_code == 403
        assert db.query(InquiryLetter).filter_by(
            tenant_id=tenant.id).count() == 0

    def test_simulated_blocked_by_default(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p57a2")
        r = _distribute(client, headers, tenant.id, ["basic", "letters"],
                        parsed=_parsed(engine="simulated"))
        assert r.status_code == 409
        assert r.json()["error_code"] == "SIMULATED_PARSE_REQUIRES_CONFIRM"
        assert db.query(InquiryLetter).filter_by(
            tenant_id=tenant.id).count() == 0

    def test_simulated_allowed_with_explicit_flag(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p57a3")
        r = _distribute(client, headers, tenant.id, ["basic", "letters"],
                        parsed=_parsed(engine="simulated"),
                        allow_simulated=True)
        assert r.status_code == 200, r.text
        sec = r.json()["sections"]["letters"]
        assert sec["status"] == "ok" and sec["created"] == 3

    def test_cross_tenant_target_tender_404(self, api_env):
        client, db, t_a, h_a = _setup_actor(api_env, "p57t1a")
        out = _distribute(client, h_a, t_a.id, ["basic"]).json()
        tender_id = out["tender_id"]
        _c2, _db2, t_b, h_b = _setup_actor(api_env, "p57t1b")
        r = _distribute(client, h_b, t_b.id, ["letters"], tender_id=tender_id)
        assert r.status_code == 404
        # B 租户无任何澄清函写入；A 的招标下也未被跨租户追加
        assert db.query(InquiryLetter).filter_by(
            tenant_id=t_b.id).count() == 0
        assert db.query(InquiryLetter).filter_by(
            tenant_id=t_a.id, tender_id=tender_id).count() == 0
