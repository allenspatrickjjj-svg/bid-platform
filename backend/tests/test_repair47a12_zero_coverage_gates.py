"""REPAIR-47A-12 — 零覆盖动作端点的 HTTP 门禁验证。

背景
----
REPAIR-47A-11 用 route 级命中探针（``_route_probe_plugin``）跑完 4320 例全量，
得到：真实路由 560 条、被分派 401 条、写端点 291 条、**零命中 75 条**，其中
「动作型」（改变状态/产生审计的 POST）**12 条**。

探针只能证明"测试源码从未打到这条路由"，不能证明"实现有问题"——
REPAIR-47A-11 的 ``/analysis-versions/{id}/reject`` 就是反例：零覆盖 + 真 P1
缺陷（CHECK 缺 REJECTED 导致必然 500）。因此本轮的判据不是读码，而是**真调**：

    每条端点至少覆盖 ①合法路径 200 且落库 ②非法状态 409/400 且状态不变
                           ③重复调用幂等（不得二次跃迁）

12 条端点归属
-------------
A 组（本文件 §1-§4，本文件实现）
    1. POST /api/score-cards/{id}/confirm            —— 总分不一致 / 权重漂移 / 幂等
    2. POST /api/templates/{id}/confirm              —— 跨租户 404 / 幂等
    3. POST /api/clarification/letters/{id}/confirm   —— 无条目 409 / 幂等
    4. POST /api/ai-authoring/cancel                 —— 不存在 404 / 幂等不改状态
B/C 组见同目录其它文件（按端点归属分组，避免单文件 fixture 膨胀）。

隔离纪律（``tests/test_test_isolation.py`` 静态扫描硬约束）
----------------------------------------------------------
内存 SQLite + StaticPool + ``dependency_overrides[get_db]``；
引擎变量名必须是 ``tmp_engine``（扫描连注释里的 ``bind=engine`` 也命中）；
``seed.SessionLocal`` 必须 monkeypatch，否则 ``ensure_default_users()``
写进另一个库、登录必失败。
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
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
    AiAuthoringRequest, BidDocument, BizScoreItem, ClarificationItem,
    ClarificationLetter, DocTemplate, ExternalExecutionAttempt,
    InquiryLetter, LegacyUserMembership, Membership, Organization, Project,
    Role, ScoreCard, ScoreItem, SubmissionLogistics, Tender, TenantUser, User,
)
from models_bid_knowledge import BidCase, FailureCase
from models_proposal_generation import (
    ProposalGenerationPlan, ProposalSectionDraft, ProposalSectionTask,
)
import main as app_main


CARD_PERMS = ("tender.read", "tender.write")
TEMPLATE_PERMS = ("project.read", "project.write")
CLARIFY_PERMS = ("agent.review", "project.read", "project.write")
AUTHORING_PERMS = ("project.read", "project.write")
KNOWLEDGE_APPROVE_PERMS = ("knowledge.approve", "knowledge.read")
ORCH_PERMS = ("bid.proposal_generation.read", "bid.proposal_generation.create",
              "bid.proposal_generation.execute",
              "bid.proposal_generation.review")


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
# 公共脚手架（与 test_repair47a11_state_machine_negative.py 同构）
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


def _join(db, tenant_id, principal, codes=(), role_code="zero-cov"):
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


def _setup(client, db, code, perms, role_code):
    auth = _login(client)
    t = _tenant(db, code)
    principal = _principal(db, t.id, f"principal-{code}")
    _join(db, t.id, principal, perms, role_code=role_code)
    return auth, t


def _tender(db, tenant_id, title="招标Z"):
    t = Tender(tenant_id=tenant_id, title=title, tenderer="业主",
               status="analyzing")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


# ======================================================================
# §1  POST /api/score-cards/{card_id}/confirm
#      实现：routers/scorestrategy.py:627 confirm_card
#      门禁：check_card_total —— 空矩阵 400 / 合计不符 400 SCORE_TOTAL_MISMATCH
#            / 权重漂移 400 SCORE_WEIGHT_DRIFT；status=active 幂等返回
# ======================================================================

def _card(db, tenant_id, tender_id, total=100.0, status="draft"):
    c = ScoreCard(tenant_id=tenant_id, tender_id=tender_id, name="评分卡Z",
                  total_score=total, status=status)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _item(db, tenant_id, card_id, name, max_score, weight=None, category="technical"):
    it = BizScoreItem(tenant_id=tenant_id, score_card_id=card_id, category=category,
                      name=name, max_score=max_score,
                      weight=(max_score / 100.0 if weight is None else weight),
                      target_score=0, current_score=0, status="pending")
    db.add(it)
    db.commit()
    db.refresh(it)
    return it


class TestScoreCardConfirmGate:
    def test_empty_matrix_is_refused(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-card-empty", CARD_PERMS, "z-card-empty")
        tender = _tender(db, t.id)
        card = _card(db, t.id, tender.id, total=100.0)
        r = c.post(f"/api/score-cards/{card.id}/confirm", headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert "空" in str(r.json())
        db.expire_all()
        assert db.get(ScoreCard, card.id).status == "draft", "空矩阵被确认成 active"

    def test_total_mismatch_is_refused_and_status_unchanged(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-card-mis", CARD_PERMS, "z-card-mis")
        tender = _tender(db, t.id)
        card = _card(db, t.id, tender.id, total=100.0)
        _item(db, t.id, card.id, "A", 40.0)
        _item(db, t.id, card.id, "B", 30.0)   # 合计 70 ≠ 100
        r = c.post(f"/api/score-cards/{card.id}/confirm", headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        body = r.json()
        assert body["detail"]["code"] == "SCORE_TOTAL_MISMATCH", body
        assert body["detail"]["actual"] == 70.0, body
        assert body["detail"]["expected"] == 100.0, body
        db.expire_all()
        assert db.get(ScoreCard, card.id).status == "draft", "总分不符仍被置为 active"

    def test_weight_drift_is_refused(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-card-w", CARD_PERMS, "z-card-w")
        tender = _tender(db, t.id)
        card = _card(db, t.id, tender.id, total=100.0)
        _item(db, t.id, card.id, "A", 50.0, weight=0.9)   # 应为 0.5
        _item(db, t.id, card.id, "B", 50.0)
        r = c.post(f"/api/score-cards/{card.id}/confirm", headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert r.json()["detail"]["code"] == "SCORE_WEIGHT_DRIFT", r.text
        db.expire_all()
        assert db.get(ScoreCard, card.id).status == "draft"

    def test_confirm_succeeds_then_is_idempotent(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-card-ok", CARD_PERMS, "z-card-ok")
        tender = _tender(db, t.id)
        card = _card(db, t.id, tender.id, total=100.0)
        _item(db, t.id, card.id, "A", 60.0)
        _item(db, t.id, card.id, "B", 40.0)

        r = c.post(f"/api/score-cards/{card.id}/confirm", headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "active"
        assert r.json()["actual_total"] == 100.0
        db.expire_all()
        assert db.get(ScoreCard, card.id).status == "active"

        # 二次确认：必须幂等 200 且不报错（实现显式区分 active 分支）
        r2 = c.post(f"/api/score-cards/{card.id}/confirm", headers=_hdr(auth, t.id))
        assert r2.status_code == 200, r2.text
        assert r2.json().get("idempotent") is True, r2.text


# ======================================================================
# §2  POST /api/templates/{template_id}/confirm
#      实现：routers/template_library_api.py:156
#      门禁：跨租户/不存在 → LookupError → _err → 404；重复确认幂等（confirmed=1）
# ======================================================================

def _template(db, tenant_id, name="模板Z", sha="a" * 64):
    row = DocTemplate(tenant_id=tenant_id, name=name, kind="technical",
                      sha256=sha, size=1024, status="parsed", confirmed=0,
                      uploaded_by="admin")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestTemplateConfirmGate:
    def test_cross_tenant_template_is_404_and_not_confirmed(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-tpl-a", TEMPLATE_PERMS, "z-tpl-a")
        other = _tenant(db, "z-tpl-b")
        foreign = _template(db, other.id, name="别家模板", sha="b" * 64)

        r = c.post(f"/api/templates/{foreign.id}/confirm", headers=_hdr(auth, t.id))
        assert r.status_code == 404, (
            f"跨租户模板被允许确认：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(DocTemplate, foreign.id).confirmed == 0, "跨租户写入成功"

    def test_missing_template_is_404(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-tpl-miss", TEMPLATE_PERMS, "z-tpl-miss")
        r = c.post("/api/templates/999999/confirm", headers=_hdr(auth, t.id))
        assert r.status_code == 404, r.text

    def test_confirm_marks_flag_and_repeat_is_idempotent(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-tpl-ok", TEMPLATE_PERMS, "z-tpl-ok")
        row = _template(db, t.id, name="本地模板", sha="c" * 64)

        r = c.post(f"/api/templates/{row.id}/confirm", headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["confirmed"] is True
        db.expire_all()
        assert db.get(DocTemplate, row.id).confirmed == 1

        r2 = c.post(f"/api/templates/{row.id}/confirm", headers=_hdr(auth, t.id))
        assert r2.status_code == 200, r2.text
        db.expire_all()
        assert db.get(DocTemplate, row.id).confirmed == 1


# ======================================================================
# §3  POST /api/clarification/letters/{letter_id}/confirm
#      实现：routers/clarification.py:201
#      门禁：无 included 条目 → 409 且状态不变；已 CONFIRMED 幂等 200；
#            缺 agent.review → 403（权限先于存在性）
# ======================================================================

def _letter(db, tenant_id, title="问询函Z", status="DRAFT"):
    row = ClarificationLetter(tenant_id=tenant_id, title=title, status=status,
                              version=0, created_by="admin")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _citem(db, tenant_id, letter_id, title="问题", included=True, order_no=0):
    row = ClarificationItem(tenant_id=tenant_id, letter_id=letter_id,
                            item_order=order_no, title=title, question="问题正文",
                            included=included)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestClarificationConfirmGate:
    def test_no_included_items_is_409_and_status_unchanged(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-clar-empty", CLARIFY_PERMS, "z-clar-empty")
        letter = _letter(db, t.id)
        _citem(db, t.id, letter.id, included=False)   # 唯一条目被排除

        r = c.post(f"/api/clarification/letters/{letter.id}/confirm",
                   headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text
        db.expire_all()
        row = db.get(ClarificationLetter, letter.id)
        assert row.status == "DRAFT", f"空函被确认：{row.status}"
        assert not row.confirmed_by, "确认人被写入"

    def test_confirm_succeeds_and_repeat_is_idempotent(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-clar-ok", CLARIFY_PERMS, "z-clar-ok")
        letter = _letter(db, t.id)
        _citem(db, t.id, letter.id, included=True)

        r = c.post(f"/api/clarification/letters/{letter.id}/confirm",
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "CONFIRMED"
        db.expire_all()
        row = db.get(ClarificationLetter, letter.id)
        assert row.status == "CONFIRMED"
        assert row.confirmed_by, "确认人未落库"
        version_after_first = row.version

        r2 = c.post(f"/api/clarification/letters/{letter.id}/confirm",
                    headers=_hdr(auth, t.id))
        assert r2.status_code == 200, r2.text
        db.expire_all()
        row = db.get(ClarificationLetter, letter.id)
        assert row.version == version_after_first, (
            f"幂等确认仍递增版本：{version_after_first} → {row.version}")

    def test_cross_tenant_letter_is_404(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-clar-a", CLARIFY_PERMS, "z-clar-a")
        other = _tenant(db, "z-clar-b")
        foreign = _letter(db, other.id, title="别家函")
        _citem(db, other.id, foreign.id)

        r = c.post(f"/api/clarification/letters/{foreign.id}/confirm",
                   headers=_hdr(auth, t.id))
        assert r.status_code == 404, (
            f"跨租户问询函可被确认：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(ClarificationLetter, foreign.id).status == "DRAFT"


# ======================================================================
# §4  POST /api/ai-authoring/cancel
#      实现：routers/ai_authoring_api.py:213 → ai_authoring.cancel_request:219
#      门禁：不存在 → LookupError → 404；pending → cancelled；
#            非 pending 幂等返回当前状态且**不产生任何外部调用**
# ======================================================================

def _authoring_request(db, tenant_id, rid, status="pending"):
    row = AiAuthoringRequest(
        request_id=rid, tenant_id=tenant_id, project_id=1, score_item_id=1,
        provider_id=1, model="m", payload="p", payload_hash="h" * 64,
        status=status, created_by="admin")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestAiAuthoringCancelGate:
    def test_missing_request_is_404(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-auth-miss", AUTHORING_PERMS, "z-auth-miss")
        r = c.post("/api/ai-authoring/cancel",
                   json={"request_id": "no-such-request"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 404, r.text

    def test_cancel_pending_marks_cancelled_without_external_call(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-auth-ok", AUTHORING_PERMS, "z-auth-ok")
        _authoring_request(db, t.id, "req-z-1", status="pending")

        r = c.post("/api/ai-authoring/cancel", json={"request_id": "req-z-1"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "cancelled"
        assert r.json()["external_called"] is False, (
            "取消标记为已发生外部调用")
        db.expire_all()
        row = (db.query(AiAuthoringRequest)
               .filter(AiAuthoringRequest.request_id == "req-z-1").first())
        assert row.status == "cancelled"

    def test_cancel_is_idempotent_and_never_resurrects(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-auth-idem", AUTHORING_PERMS, "z-auth-idem")
        _authoring_request(db, t.id, "req-z-2", status="sent")

        r = c.post("/api/ai-authoring/cancel", json={"request_id": "req-z-2"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "sent", (
            f"已发送的请求被改写状态：{r.json()}")
        db.expire_all()
        row = (db.query(AiAuthoringRequest)
               .filter(AiAuthoringRequest.request_id == "req-z-2").first())
        assert row.status == "sent", "幂等取消篡改了已发送请求的状态"

    def test_cross_tenant_request_is_404(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-auth-a", AUTHORING_PERMS, "z-auth-a")
        other = _tenant(db, "z-auth-b")
        _authoring_request(db, other.id, "req-z-3", status="pending")

        r = c.post("/api/ai-authoring/cancel", json={"request_id": "req-z-3"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 404, (
            f"跨租户取消请求成功：{r.status_code} {r.text}")
        db.expire_all()
        row = (db.query(AiAuthoringRequest)
               .filter(AiAuthoringRequest.request_id == "req-z-3").first())
        assert row.status == "pending", "跨租户请求被取消"


# ======================================================================
# §5  POST /api/bid-knowledge/review?asset_id&asset_type&status
#      实现：routers/bid_knowledge_center.py:305 → BidKnowledgeService.update_asset_status
#      门禁：knowledge.approve；仅 BidCase 支持状态机；非法迁移 ValueError→400
#      **重点**：资产不存在/跨租户抛 KnowledgeTraceReferenceError（非 ValueError /
#      PermissionError），router 末尾 ``except Exception`` 会把它变成 **500**。
#      这一条只有真调一次才能看出来 —— 与 47A-11 的 /reject 同一个教训。
# ======================================================================

def _bid_case(db, tenant_id, name="案例Z", lifecycle="DRAFT"):
    row = BidCase(tenant_id=tenant_id, project_id=1, case_code=f"CASE-{name}",
                  case_name=name, lifecycle_status=lifecycle,
                  human_approval_state="PENDING")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _review(c, auth, t, asset_id, asset_type="BidCase", status="WAITING_HUMAN"):
    return c.post("/api/bid-knowledge/review",
                  params={"asset_id": asset_id, "asset_type": asset_type,
                          "status": status},
                  headers=_hdr(auth, t.id))


class TestKnowledgeReviewGate:
    def test_missing_asset_is_404_not_500(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-kn-miss", KNOWLEDGE_APPROVE_PERMS, "z-kn-miss")
        r = _review(c, auth, t, 987654)
        assert r.status_code == 404, (
            f"资产不存在被映射为 {r.status_code}（应为 404）：{r.text}")

    def test_cross_tenant_asset_is_404_and_unchanged(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-kn-a", KNOWLEDGE_APPROVE_PERMS, "z-kn-a")
        other = _tenant(db, "z-kn-b")
        foreign = _bid_case(db, other.id, name="别家案例")

        r = _review(c, auth, t, foreign.id)
        assert r.status_code == 404, (
            f"跨租户资产审批返回 {r.status_code}：{r.text}")
        db.expire_all()
        assert db.get(BidCase, foreign.id).lifecycle_status == "DRAFT"

    def test_illegal_transition_is_400_and_unchanged(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-kn-bad", KNOWLEDGE_APPROVE_PERMS, "z-kn-bad")
        case = _bid_case(db, t.id, name="跳跃案例", lifecycle="DRAFT")

        r = _review(c, auth, t, case.id, status="ACTIVE")   # DRAFT 不可直达 ACTIVE
        assert r.status_code == 400, r.text
        db.expire_all()
        assert db.get(BidCase, case.id).lifecycle_status == "DRAFT", (
            "非法迁移仍被写入")

    def test_non_bidcase_type_is_400(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-kn-type", KNOWLEDGE_APPROVE_PERMS, "z-kn-type")
        # 用一个**真实存在**的 FailureCase：类型定位成功、语义不支持 → 400
        fc = FailureCase(tenant_id=t.id, project_name="失败项目Z")
        db.add(fc)
        db.commit()
        db.refresh(fc)

        r = _review(c, auth, t, fc.id, asset_type="FailureCase", status="APPROVED")
        assert r.status_code == 400, (
            f"非 BidCase 类型未返回 400：{r.status_code} {r.text}")
        assert "BidCase" in str(r.json())

    def test_unsupported_type_is_400_regardless_of_existence(self, client):
        """REPAIR-47A-15：类型能力必须在存在性查询之前判定。

        原实现的顺序是"先查资产、再判类型"，于是同一个确定性输入错误
        （`asset_type=FailureCase` 不支持状态机）会因**与该请求无关**的数据状态
        得到不同状态码：id 存在 -> 400，id 不存在 -> 404。这既让调用方可以按 id
        探测记录是否存在，也把"类型用错"这一真正的调用方错误 404 掉。

        修后契约是确定性的：只要类型不支持，恒 400，与 id 是否存在无关。
        """
        c, db = client
        auth, t = _setup(c, db, "z-kn-type2", KNOWLEDGE_APPROVE_PERMS, "z-kn-type2")
        fc = FailureCase(tenant_id=t.id, project_name="存在但不支持状态机")
        db.add(fc)
        db.commit()
        db.refresh(fc)
        fc_id = fc.id

        r_exists = _review(c, auth, t, fc_id, asset_type="FailureCase")
        r_missing = _review(c, auth, t, 987655, asset_type="FailureCase")

        assert r_exists.status_code == 400, (
            f"不支持的类型 + 存在 id 应 400，实得 {r_exists.status_code}：{r_exists.text}")
        assert r_missing.status_code == 400, (
            f"不支持的类型 + 不存在 id 也必须 400（不得 404），"
            f"实得 {r_missing.status_code}：{r_missing.text}")
        assert r_exists.status_code == r_missing.status_code, (
            "同一确定性输入错误因无关数据状态得到不同状态码（类型校验顺序被回退）")
        assert "BidCase" in str(r_missing.json())

    def test_unknown_type_is_400_for_any_id(self, client):
        """未知类型（两处都查不到）恒 400，不得因不存在而降级为 404。"""
        c, db = client
        auth, t = _setup(c, db, "z-kn-unk", KNOWLEDGE_APPROVE_PERMS, "z-kn-unk")
        for aid in (1, 987654):
            r = _review(c, auth, t, aid, asset_type="NotAnAsset")
            assert r.status_code == 400, (
                f"未知类型 asset_id={aid} 返回 {r.status_code}：{r.text}")

    def test_valid_transition_succeeds_and_persists(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-kn-ok", KNOWLEDGE_APPROVE_PERMS, "z-kn-ok")
        case = _bid_case(db, t.id, name="合规案例", lifecycle="DRAFT")

        r = _review(c, auth, t, case.id, status="WAITING_HUMAN")
        assert r.status_code == 200, r.text
        assert r.json()["new_status"] == "WAITING_HUMAN"
        db.expire_all()
        row = db.get(BidCase, case.id)
        assert row.lifecycle_status == "WAITING_HUMAN"
        assert row.human_approval_state == "PENDING", (
            "进入待审时 human_approval_state 应为 PENDING")

        # 非法重放：已 WAITING_HUMAN 不可再进 WAITING_HUMAN
        r2 = _review(c, auth, t, case.id, status="WAITING_HUMAN")
        assert r2.status_code == 400, (
            f"重复推进同状态未被拒绝：{r2.status_code} {r2.text}")

    def test_missing_permission_is_403(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-kn-perm", ("knowledge.read",), "z-kn-perm")
        case = _bid_case(db, t.id, name="无权限案例")

        r = _review(c, auth, t, case.id)
        assert r.status_code == 403, (
            f"缺 knowledge.approve 仍可审批：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(BidCase, case.id).lifecycle_status == "DRAFT"

    def test_approval_writes_approved_at_to_database(self, client):
        """REPAIR-47A-15：审批时间必须真正落库。

        原代码在 APPROVED 分支写的是 ``asset.last_verified_at``，而 ``BidCase``
        没有这个列。SQLAlchemy 声明式实例接受未映射属性赋值，flush 后该属性被
        丢弃——审批时间**从未持久化**，且没有任何测试能发现（赋值不报错、
        响应也不回显该字段）。这里直接查库断言 approved_by / approved_at 成对落库。
        """
        from models_bid_knowledge import BidCase as _BidCase

        c, db = client
        auth, t = _setup(c, db, "z-kn-verif", KNOWLEDGE_APPROVE_PERMS, "z-kn-verif")
        case = _bid_case(db, t.id, name="待审批案例", lifecycle="DRAFT")

        assert _review(c, auth, t, case.id, status="WAITING_HUMAN").status_code == 200
        r = _review(c, auth, t, case.id, status="APPROVED")
        assert r.status_code == 200, r.text

        db.expire_all()
        row = db.get(_BidCase, case.id)
        assert row.lifecycle_status == "APPROVED"
        assert row.human_approval_state == "APPROVED"
        assert row.approved_by is not None, "审批人未落库"
        assert row.approved_at is not None, (
            "审批时间未落库：APPROVED 分支写了一个模型上不存在的属性"
            "（last_verified_at），赋值被静默丢弃")

    def test_bidcase_model_has_no_last_verified_at_column(self):
        """把"不要回退到不存在的列"固化成断言。

        ``last_verified_at`` 从未存在于 ``bid_cases``；若将来有人把它加回代码，
        这条会失败并提示先用迁移建列。
        """
        from models_bid_knowledge import BidCase as _BidCase

        cols = {c.name for c in _BidCase.__table__.columns}
        assert "approved_at" in cols
        assert "last_verified_at" not in cols, (
            "bid_cases 新增了 last_verified_at 列？请确认迁移已落库且与 "
            "approved_at 语义不重复；服务层写该列前必须先有列。")


# ======================================================================
# §6  POST /api/bid-intel/documents/{doc_id}/confirm
#      实现：routers/bid_intel.py:89
#      门禁：未关联项目 409 / 无有效提取 409 / 空 item_ids 400 /
#            未知提取项 400 / 同名不同分值 409（不静默覆盖）/ 幂等 skip
# ======================================================================

def _project(db, tenant_id, name="项目Z"):
    row = Project(name=name, tenant_id=tenant_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _intel_doc(db, tenant_id, project_id, status="extracted", scoring=None):
    import json as _json
    payload = {"_intel": {"status": status,
                          "scoring": scoring if scoring is not None else [
                              {"id": "s1", "source_key": "k1", "name": "技术方案",
                               "category": "technical", "max_score": 40,
                               "requirement": "需提供完整技术方案"},
                              {"id": "s2", "source_key": "k2", "name": "业绩",
                               "category": "business", "max_score": 30},
                          ]}}
    row = BidDocument(tenant_id=tenant_id, project_id=project_id,
                      filename="招标文件.pdf", file_type="pdf", status="已解析",
                      parsed_json=_json.dumps(payload, ensure_ascii=False))
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _confirm_intel(c, auth, t, doc_id, body):
    return c.post(f"/api/bid-intel/documents/{doc_id}/confirm", json=body,
                  headers=_hdr(auth, t.id))


class TestBidIntelConfirmGate:
    def test_document_without_project_is_409(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-intel-noproj", ("project.read", "project.write"),
                         "z-intel-noproj")
        doc = _intel_doc(db, t.id, project_id=None)
        r = _confirm_intel(c, auth, t, doc.id, {"item_ids": ["s1"]})
        assert r.status_code == 409, r.text
        assert "未关联项目" in str(r.json())

    def test_not_extracted_is_409(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-intel-noext", ("project.read", "project.write"),
                         "z-intel-noext")
        proj = _project(db, t.id)
        doc = _intel_doc(db, t.id, proj.id, status="pending")
        r = _confirm_intel(c, auth, t, doc.id, {"item_ids": ["s1"]})
        assert r.status_code == 409, r.text
        db.expire_all()
        assert db.query(ScoreItem).filter(
            ScoreItem.tenant_id == t.id).count() == 0, "无提取仍写入了评分项"

    def test_empty_item_ids_is_400(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-intel-empty", ("project.read", "project.write"),
                         "z-intel-empty")
        proj = _project(db, t.id)
        doc = _intel_doc(db, t.id, proj.id)
        r = _confirm_intel(c, auth, t, doc.id, {"item_ids": []})
        assert r.status_code == 400, r.text

    def test_unknown_item_id_is_400(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-intel-unk", ("project.read", "project.write"),
                         "z-intel-unk")
        proj = _project(db, t.id)
        doc = _intel_doc(db, t.id, proj.id)
        r = _confirm_intel(c, auth, t, doc.id, {"item_ids": ["no-such"]})
        assert r.status_code == 400, r.text
        assert "不存在" in str(r.json())
        db.expire_all()
        assert db.query(ScoreItem).filter(
            ScoreItem.tenant_id == t.id).count() == 0

    def test_confirm_writes_authoritative_values_and_is_idempotent(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-intel-ok", ("project.read", "project.write"),
                         "z-intel-ok")
        proj = _project(db, t.id)
        proj_id = proj.id          # 端点内 db.rollback() 会让实例过期，先取值
        doc = _intel_doc(db, t.id, proj_id)
        doc_id = doc.id            # 同理：expire_all 之后不得再访问 ORM 属性

        r = _confirm_intel(c, auth, t, doc_id, {"item_ids": ["s1", "s2"]})
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["created"]) == 2, body
        db.expire_all()
        rows = (db.query(ScoreItem).filter(ScoreItem.tenant_id == t.id,
                                           ScoreItem.project_id == proj_id)
                .order_by(ScoreItem.id).all())
        assert len(rows) == 2
        # 分值必须取服务端已保存的提取结果，而非客户端提交
        assert [r_.max_score for r_ in rows] == [40.0, 30.0], (
            f"落库分值与提取结果不一致：{[r_.max_score for r_ in rows]}")

        # 重复确认：全部走 skipped，不新增行
        r2 = _confirm_intel(c, auth, t, doc_id, {"item_ids": ["s1", "s2"]})
        assert r2.status_code == 200, r2.text
        assert r2.json()["created"] == [], r2.json()
        assert len(r2.json()["skipped"]) == 2, r2.json()
        db.expire_all()
        assert (db.query(ScoreItem).filter(ScoreItem.tenant_id == t.id).count()
                == 2), "重复确认重复写入了评分项"

    def test_same_name_different_score_is_409_conflict(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-intel-cf", ("project.read", "project.write"),
                         "z-intel-cf")
        proj = _project(db, t.id)
        # 预置同名但分值不同的人工评分项
        db.add(ScoreItem(tenant_id=t.id, project_id=proj.id, category="technical",
                         name="技术方案", max_score=99.0, version=0))
        db.commit()
        doc = _intel_doc(db, t.id, proj.id)

        r = _confirm_intel(c, auth, t, doc.id, {"item_ids": ["s1"]})
        assert r.status_code == 409, (
            f"同名不同分值未报冲突：{r.status_code} {r.text}")
        assert r.json()["detail"]["conflicts"], r.json()
        db.expire_all()
        assert db.query(ScoreItem).filter(
            ScoreItem.tenant_id == t.id).count() == 1, "冲突场景仍新建了评分项"


# ======================================================================
# §7  POST /api/proposal-generation/section-tasks/{id}/cancel
#      实现：routers/proposal_generation.py:570 → orchestrator.cancel_section:849
#      门禁：CANCELLED 是终态（ALLOWED_TRANSITIONS[CANCELLED] == set()）→ 二次 409
# ======================================================================

def _plan(db, tenant_id, bid_id=1):
    row = ProposalGenerationPlan(tenant_id=tenant_id, bid_id=bid_id,
                                 status="PENDING", generation_strategy="external",
                                 content_hash=f"h{tenant_id}-{bid_id}",
                                 created_by="admin")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _section(db, tenant_id, plan_id, status="PENDING", mode="external",
             section_type="TECHNICAL"):
    row = ProposalSectionTask(tenant_id=tenant_id, plan_id=plan_id,
                              section_type=section_type, execution_mode=mode,
                              status=status)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestSectionTaskCancelGate:
    def test_cancel_moves_to_terminal_and_second_cancel_is_409(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-sec-ok", ORCH_PERMS, "z-sec-ok")
        plan = _plan(db, t.id)
        st = _section(db, t.id, plan.plan_id, status="PENDING")

        r = c.post(f"/api/proposal-generation/section-tasks/{st.section_task_id}/cancel",
                   json={"reason": "客户改需求"}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "CANCELLED"
        db.expire_all()
        assert db.get(ProposalSectionTask, st.section_task_id).status == "CANCELLED"

        # CANCELLED 是终态：再取消必须 409，不得"再推一次就过"
        r2 = c.post(f"/api/proposal-generation/section-tasks/{st.section_task_id}/cancel",
                    json={"reason": "再取消"}, headers=_hdr(auth, t.id))
        assert r2.status_code == 409, (
            f"终态被允许二次取消：{r2.status_code} {r2.text}")

    def test_cross_tenant_section_is_404(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-sec-a", ORCH_PERMS, "z-sec-a")
        other = _tenant(db, "z-sec-b")
        plan = _plan(db, other.id)
        st = _section(db, other.id, plan.plan_id, status="PENDING")

        r = c.post(f"/api/proposal-generation/section-tasks/{st.section_task_id}/cancel",
                   json={"reason": "越权"}, headers=_hdr(auth, t.id))
        assert r.status_code == 404, (
            f"跨租户章节任务可取消：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(ProposalSectionTask, st.section_task_id).status == "PENDING"

    def test_cancel_overwrites_nothing_on_terminal_accepted(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-sec-acc", ORCH_PERMS, "z-sec-acc")
        plan = _plan(db, t.id, bid_id=2)
        st = _section(db, t.id, plan.plan_id, status="ASSEMBLED",
                      section_type="BUSINESS")

        r = c.post(f"/api/proposal-generation/section-tasks/{st.section_task_id}/cancel",
                   json={"reason": "已组装"}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"已组装章节被取消：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(ProposalSectionTask, st.section_task_id).status == "ASSEMBLED"


# ======================================================================
# §8  POST /api/proposal-generation/section-tasks/{id}/submit-external-result
#      实现：orchestrator.submit_external_result:515
#      门禁：空正文拒绝 / 非 external 模式拒绝 / 非法状态拒绝；
#            正文只进 proposal_section_drafts(PENDING)，**绝不写方案正文**
# ======================================================================

def _submit_ext(c, auth, t, st_id, content="外部执行端正文", executor="WorkBuddy"):
    return c.post(
        f"/api/proposal-generation/section-tasks/{st_id}/submit-external-result",
        json={"content": content, "executor": executor, "note": "n"},
        headers=_hdr(auth, t.id))


class TestSectionExternalResultGate:
    def test_empty_content_is_refused_and_writes_nothing(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-ext-empty", ORCH_PERMS, "z-ext-empty")
        plan = _plan(db, t.id)
        st = _section(db, t.id, plan.plan_id, status="READY")

        r = _submit_ext(c, auth, t, st.section_task_id, content="   ")
        assert r.status_code in (400, 409), (
            f"空正文未被拒绝：{r.status_code} {r.text}")
        db.expire_all()
        assert db.query(ProposalSectionDraft).filter(
            ProposalSectionDraft.tenant_id == t.id).count() == 0
        assert db.get(ProposalSectionTask, st.section_task_id).status == "READY"

    def test_internal_mode_section_refuses_external_result(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-ext-int", ORCH_PERMS, "z-ext-int")
        plan = _plan(db, t.id, bid_id=3)
        st = _section(db, t.id, plan.plan_id, status="READY", mode="internal",
                      section_type="AFTER_SALES")

        r = _submit_ext(c, auth, t, st.section_task_id)
        assert r.status_code in (400, 409), (
            f"internal 章节接收了外部结果：{r.status_code} {r.text}")
        db.expire_all()
        assert db.query(ProposalSectionDraft).filter(
            ProposalSectionDraft.tenant_id == t.id).count() == 0

    def test_submit_lands_in_draft_staging_and_waits_human(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-ext-ok", ORCH_PERMS, "z-ext-ok")
        plan = _plan(db, t.id, bid_id=4)
        st = _section(db, t.id, plan.plan_id, status="READY")

        r = _submit_ext(c, auth, t, st.section_task_id, content="外部正文AAA")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "WAITING_HUMAN_REVIEW", body
        assert body["content_len"] == len("外部正文AAA")

        db.expire_all()
        drafts = (db.query(ProposalSectionDraft)
                  .filter(ProposalSectionDraft.tenant_id == t.id).all())
        assert len(drafts) == 1, f"草稿落库数量异常：{len(drafts)}"
        assert drafts[0].status == "PENDING", (
            f"外部回传被直接置为 {drafts[0].status}，绕过人工审核")
        assert drafts[0].content == "外部正文AAA"
        assert db.get(ProposalSectionTask, st.section_task_id).status == \
            "WAITING_HUMAN_REVIEW"
        assert (db.get(ProposalSectionTask, st.section_task_id).result_hash
                == body["result_hash"]), "result_hash 未锚定到章节任务"


# ======================================================================
# §9  POST /api/inquiry-letters/{letter_id}/cancel
#      实现：routers/inquiries.py:293 → inquiry_service.cancel_letter:342
#      门禁：仅 DRAFT 可取消（其余 409 InquiryLifecycleError）；跨租户 404；
#            缺 inquiry.write → 403
# ======================================================================

def _inq_letter(db, tenant_id, topic="问询主题Z", status="DRAFT"):
    # ck_inquiry_letter_sent_needs_body：SENT 必须有正文
    row = InquiryLetter(tenant_id=tenant_id, topic=topic, question="待澄清问题",
                        status=status, created_by="admin",
                        draft_body="函件正文" if status == "SENT" else None)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


INQUIRY_PERMS = ("inquiry.read", "inquiry.write")
LOGISTICS_PERMS = ("logistics.read", "logistics.write")


class TestInquiryLetterCancelGate:
    def test_cancel_draft_succeeds(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-inq-ok", INQUIRY_PERMS, "z-inq-ok")
        letter = _inq_letter(db, t.id)
        r = c.post(f"/api/inquiry-letters/{letter.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        db.expire_all()
        assert db.get(InquiryLetter, letter.id).status == "CANCELLED"

    def test_cancel_sent_is_409_and_status_unchanged(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-inq-sent", INQUIRY_PERMS, "z-inq-sent")
        letter = _inq_letter(db, t.id, status="SENT")
        r = c.post(f"/api/inquiry-letters/{letter.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"已发出的问询函被取消：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(InquiryLetter, letter.id).status == "SENT", (
            "已发出函件状态被改写")

    def test_cancel_closed_is_409(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-inq-closed", INQUIRY_PERMS, "z-inq-closed")
        letter = _inq_letter(db, t.id, status="CLOSED")
        r = c.post(f"/api/inquiry-letters/{letter.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text
        db.expire_all()
        assert db.get(InquiryLetter, letter.id).status == "CLOSED"

    def test_cross_tenant_letter_is_404(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-inq-a", INQUIRY_PERMS, "z-inq-a")
        other = _tenant(db, "z-inq-b")
        foreign = _inq_letter(db, other.id, topic="别家问询函")
        r = c.post(f"/api/inquiry-letters/{foreign.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 404, (
            f"跨租户问询函可取消：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(InquiryLetter, foreign.id).status == "DRAFT"

    def test_missing_permission_is_403(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-inq-perm", ("inquiry.read",), "z-inq-perm")
        letter = _inq_letter(db, t.id, topic="无权限函")
        r = c.post(f"/api/inquiry-letters/{letter.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 403, (
            f"缺 inquiry.write 仍可取消：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(InquiryLetter, letter.id).status == "DRAFT"


# ======================================================================
# §10 POST /api/logistics/records/{record_id}/cancel
#      实现：routers/logistics.py:208 → submission_service.cancel_record:346
#      门禁：仅 planned 可取消（done/cancelled → 409）
# ======================================================================

def _logi_record(db, tenant_id, status="planned", rtype="package"):
    row = SubmissionLogistics(tenant_id=tenant_id, record_type=rtype,
                              status=status, created_by="admin")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestLogisticsRecordCancelGate:
    def test_cancel_planned_succeeds(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-log-ok", LOGISTICS_PERMS, "z-log-ok")
        rec = _logi_record(db, t.id, status="planned")
        r = c.post(f"/api/logistics/records/{rec.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        db.expire_all()
        assert db.get(SubmissionLogistics, rec.id).status == "cancelled"

    def test_cancel_done_is_409_and_unchanged(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-log-done", LOGISTICS_PERMS, "z-log-done")
        rec = _logi_record(db, t.id, status="done")
        r = c.post(f"/api/logistics/records/{rec.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, (
            f"已完成物流记录被取消：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(SubmissionLogistics, rec.id).status == "done"

    def test_cancel_twice_is_409(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-log-idem", LOGISTICS_PERMS, "z-log-idem")
        rec = _logi_record(db, t.id, status="planned")
        r = c.post(f"/api/logistics/records/{rec.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        r2 = c.post(f"/api/logistics/records/{rec.id}/cancel",
                    json={}, headers=_hdr(auth, t.id))
        assert r2.status_code == 409, (
            f"已取消记录被二次取消：{r2.status_code} {r2.text}")

    def test_cross_tenant_record_is_404(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-log-a", LOGISTICS_PERMS, "z-log-a")
        other = _tenant(db, "z-log-b")
        foreign = _logi_record(db, other.id, status="planned")
        r = c.post(f"/api/logistics/records/{foreign.id}/cancel",
                   json={}, headers=_hdr(auth, t.id))
        assert r.status_code == 404, (
            f"跨租户物流记录可取消：{r.status_code} {r.text}")
        db.expire_all()
        assert db.get(SubmissionLogistics, foreign.id).status == "planned"


# ======================================================================
# §11 POST /api/external-dispatch/attempts/{id}/deposit-knowledge
# §12 POST /api/tenants/{tid}/solutions/{sid}/final/deposit-knowledge
#      **执行器数据面（EXECUTOR DATA PLANE）**
#      这两条端点的 HTTP 门禁就是"人类会话禁止"：
#      ``_deny_human_executor`` 对 ``isinstance(user, User)`` 一律 403，
#      正路径只经 MCP authenticated executor（纯函数复用）进入。
#      因此本文件按两层验证：
#        HTTP 层：未认证 401 / 人工会话 403（且不得产生任何写入）
#        函数层：绕过 HTTP 直接调用路由函数、以 TenantUser 作认证主体，
#                验证状态门禁（与 MCP 实际调用形态一致）
# ======================================================================

EXECUTOR_PATH = "/api/external-dispatch/attempts/{aid}/deposit-knowledge"


def _attempt_row(db, tenant_id, status="READY", dispatch_id=1):
    row = ExternalExecutionAttempt(
        tenant_id=tenant_id, dispatch_id=dispatch_id, attempt_no=1,
        status=status, idempotency_key=f"idem-{tenant_id}-{status}")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestExecutorDataPlaneGates:
    def test_unauthenticated_is_401(self, client):
        c, db = client
        r = c.post(EXECUTOR_PATH.format(aid=1), json={"tenant_id": 1})
        assert r.status_code == 401, (
            f"执行器数据面允许匿名访问：{r.status_code} {r.text}")

    def test_human_session_is_403(self, client):
        c, db = client
        auth, t = _setup(c, db, "z-edp-human", ("project.read", "project.write"),
                         "z-edp-human")
        att = _attempt_row(db, t.id, status="SUBMITTED")
        r = c.post(EXECUTOR_PATH.format(aid=att.id),
                   json={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert r.status_code == 403, (
            f"人类会话可调用执行器沉淀：{r.status_code} {r.text}")
        assert "数据面" in str(r.json()), r.json()

    def test_flywheel_deposit_human_session_is_403(self, client):
        """admin 无 knowledge.deposit 时必须是 403，不能是 500。

        实测缺陷（本任务修复前）：``routers/flywheel._err`` 把
        ``rbac.PermissionDeniedError`` 落到末尾 ``except Exception → 500
        "飞轮操作失败"``，响应体 ``retryable:true`` 会让调用方反复重试一个
        权限问题。同类缺陷见 §5 的 bid-knowledge review（已修 404）。
        """
        c, db = client
        auth, t = _setup(c, db, "z-edp-fw", ("project.read", "project.write"),
                         "z-edp-fw")
        r = c.post(
            f"/api/tenants/{t.id}/solutions/1/final/deposit-knowledge",
            json={"final_version": 1}, headers=_hdr(auth, t.id))
        assert r.status_code == 403, (
            f"权限拒绝被映射为 {r.status_code}（应为 403）：{r.text}")
        assert "knowledge.deposit" in str(r.json()), r.json()

    def test_deposit_rejects_non_submitted_attempt(self, client):
        """函数层：模拟 MCP 执行器调用（authenticated_principal=TenantUser）。

        非 SUBMITTED 必须在读到 Task Package 之前就被 409 拒绝。
        """
        c, db = client
        _, t = _setup(c, db, "z-edp-fn", ("project.read",), "z-edp-fn")
        att = _attempt_row(db, t.id, status="RUNNING")
        principal = (db.query(TenantUser)
                     .filter(TenantUser.tenant_id == t.id).first())

        from routers.external_dispatch import deposit_accepted
        with pytest.raises(HTTPException) as ei:
            deposit_accepted(att.id, {"tenant_id": t.id}, db=db, user=None,
                             authenticated_principal=principal)
        assert ei.value.status_code == 409, (
            f"非 SUBMITTED attempt 未被拒绝：{ei.value.status_code} "
            f"{ei.value.detail}")
        db.expire_all()
        assert db.get(ExternalExecutionAttempt, att.id).status == "RUNNING"


