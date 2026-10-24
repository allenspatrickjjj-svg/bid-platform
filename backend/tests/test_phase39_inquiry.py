"""Phase 39.2 — 问询函（澄清函）canonical 域测试。

覆盖：
A. ORM 约束：状态枚举 / 发函渠道枚举 / SENT 必须有正文（库层兜底）。
B. 迁移 140003：建表+索引、对称降级、legacy 幂等、零漂移、revision 链。
C. 服务层：tenant 守卫、DRAFT 才可编辑、AI 起草（无密钥 → simulated 且诚实标注、
   不发函）、发函（正文必填 + 服务端身份）、回函（仅 SENT）、关闭、取消、概览。
D. HTTP 面：401/403/404/409/400、状态机不可绕过、审计落库。

隔离纪律：ORM/服务用独立内存 SQLite；迁移用临时文件 SQLite；绝不触碰开发库。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alembic import command
from alembic.config import Config

import inquiry_service as svc
import main as app_main
import models
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    LegacyUserMembership, Membership, Organization, Role, TenantUser, User,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent
INI_PATH = BACKEND_DIR / "alembic.ini"
TABLE = "inquiry_letters"
INDEXES = {
    "ix_inquiry_letter_tenant_tender",
    "ix_inquiry_letter_tenant_status",
}


# ----------------------------------------------------------------------
# fixtures
# ----------------------------------------------------------------------

@pytest.fixture()
def db():
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    s = S()
    try:
        yield s
    finally:
        s.close()
        eng.dispose()


@pytest.fixture()
def api_env(monkeypatch):
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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


def _tenant(db, code="i39"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _tender(db, tenant_id, code="IT-1"):
    row = models.Tender(tenant_id=tenant_id, code=code, title=f"招标{code}",
                        tenderer="某某采购中心", bid_deadline="2026-11-05 09:00")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _setup_actor(api_env, code="i39api",
                 perms=("inquiry.read", "inquiry.write")):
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
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id,
                                tenant_user_id=principal.id, role_code="member"))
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
    db.commit()
    headers = {"Authorization": f"Bearer {auth['token']}",
               "X-Tenant-ID": str(tenant.id)}
    return client, db, tenant, headers


# ======================================================================
# A. ORM 约束
# ======================================================================

class TestModelConstraints:

    def test_constants(self):
        assert TABLE in Base.metadata.tables
        assert models.INQUIRY_LETTER_STATUSES == (
            "DRAFT", "SENT", "REPLIED", "CLOSED", "CANCELLED")
        assert models.INQUIRY_CHANNELS == ("email", "platform", "onsite", "other")

    def test_valid_draft_persists(self, db):
        t = _tenant(db, "i39m")
        tender = _tender(db, t.id)
        row = models.InquiryLetter(
            tenant_id=t.id, tender_id=tender.id, topic="容量歧义",
            question="P32 与 P57 存储容量不一致", status="DRAFT",
            created_by="user:1", created_at="2026-10-24 09:00")
        db.add(row)
        db.commit()
        db.refresh(row)
        assert row.id is not None and row.sent_by is None

    @pytest.mark.parametrize("bad", ["", "draft", "OPEN", "sent"])
    def test_invalid_status_rejected(self, db, bad):
        t = _tenant(db, "i39m2")
        db.add(models.InquiryLetter(
            tenant_id=t.id, topic="x", question="y", status=bad,
            created_by="user:1", created_at="2026-10-24 09:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    @pytest.mark.parametrize("bad", ["", "fax", "EMAIL", "wechat"])
    def test_invalid_channel_rejected(self, db, bad):
        t = _tenant(db, "i39m3")
        db.add(models.InquiryLetter(
            tenant_id=t.id, topic="x", question="y", sent_channel=bad,
            created_by="user:1", created_at="2026-10-24 09:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_sent_requires_body_at_db_level(self, db):
        t = _tenant(db, "i39m4")
        db.add(models.InquiryLetter(
            tenant_id=t.id, topic="x", question="y", status="SENT",
            draft_body=None, created_by="user:1",
            created_at="2026-10-24 09:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_topic_and_question_required(self, db):
        t = _tenant(db, "i39m5")
        db.add(models.InquiryLetter(tenant_id=t.id, question="y",
                                    created_by="user:1",
                                    created_at="2026-10-24 09:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# ======================================================================
# B. 迁移 140003
# ======================================================================

class TestMigration140003:

    @pytest.fixture()
    def env(self, tmp_path):
        url = f"sqlite:///{(tmp_path / 'i39.db').as_posix()}"
        cfg = Config(str(INI_PATH))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        cfg.set_main_option("sqlalchemy.url", url)
        eng = create_engine(url, connect_args={"check_same_thread": False},
                            poolclass=StaticPool)
        try:
            yield cfg, eng
        finally:
            eng.dispose()

    def test_upgrade_and_indexes(self, env):
        cfg, eng = env
        command.upgrade(cfg, "140002")
        assert TABLE not in inspect(eng).get_table_names()
        command.upgrade(cfg, "140003")
        assert TABLE in inspect(eng).get_table_names()
        ix = {i["name"] for i in inspect(eng).get_indexes(TABLE)}
        assert INDEXES <= ix, ix

    def test_downgrade_symmetric(self, env):
        cfg, eng = env
        command.upgrade(cfg, "140003")
        command.downgrade(cfg, "140002")
        assert TABLE not in inspect(eng).get_table_names()
        command.upgrade(cfg, "140003")
        assert TABLE in inspect(eng).get_table_names()

    def test_legacy_idempotent(self, env):
        cfg, eng = env
        command.upgrade(cfg, "140002")
        Base.metadata.create_all(bind=eng)
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) VALUES (821, 'i39x', 'I39X')"))
            conn.execute(text(
                "INSERT INTO inquiry_letters "
                "(id, tenant_id, topic, question, status, created_by, created_at) "
                "VALUES (821, 821, '存量主题', '存量问题', 'DRAFT', 'user:1', "
                "'2026-10-24 09:00')"))
        command.upgrade(cfg, "140003")
        with eng.connect() as conn:
            got = conn.execute(text(
                "SELECT topic FROM inquiry_letters WHERE id=821")).scalar()
        assert got == "存量主题"

    def test_zero_drift(self, env):
        cfg, eng = env
        command.upgrade(cfg, "140003")
        meta = {c.name for c in Base.metadata.tables[TABLE].columns}
        cols = {c["name"] for c in inspect(eng).get_columns(TABLE)}
        assert meta == cols

    def test_revision_chain(self):
        import importlib.util
        path = BACKEND_DIR / "alembic" / "versions" / "140003_inquiry_letters.py"
        spec = importlib.util.spec_from_file_location("mig_140003", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        assert mod.revision == "140003" and mod.down_revision == "140002"


# ======================================================================
# C. 服务层
# ======================================================================

class TestInquiryService:

    def test_create_requires_topic_and_question(self, db):
        t = _tenant(db, "i39s1")
        with pytest.raises(svc.InquiryValidationError):
            svc.create_letter(db, t.id, actor="user:1", topic=" ", question="q")
        with pytest.raises(svc.InquiryValidationError):
            svc.create_letter(db, t.id, actor="user:1", topic="t", question="")

    def test_create_rejects_cross_tenant_tender(self, db):
        t1 = _tenant(db, "i39s2a")
        t2 = _tenant(db, "i39s2b")
        tender = _tender(db, t1.id)
        with pytest.raises(svc.InquiryTenancyError):
            svc.create_letter(db, t2.id, actor="user:2", topic="t",
                              question="q", tender_id=tender.id)

    def test_update_only_draft_and_clears_ai_attribution(self, db):
        t = _tenant(db, "i39s3")
        row = svc.create_letter(db, t.id, actor="user:1", topic="t",
                                question="q", draft_body="AI 稿")
        row.ai_engine, row.ai_note = "simulated", "规则化草稿"
        db.commit()

        svc.update_letter(db, t.id, row.id, actor="user:1", draft_body="人工改写稿")
        db.commit()
        assert row.draft_body == "人工改写稿"
        assert row.ai_engine is None and row.ai_note == "人工编辑"

        svc.send_letter(db, t.id, row.id, sent_by="user:1")
        db.commit()
        with pytest.raises(svc.InquiryLifecycleError):
            svc.update_letter(db, t.id, row.id, actor="user:1", topic="改")

    def test_ai_draft_falls_back_honestly_and_does_not_send(self, db):
        t = _tenant(db, "i39s4")
        tender = _tender(db, t.id)
        row = svc.create_letter(db, t.id, actor="user:1", topic="容量歧义",
                                question="P32 与 P57 不一致", tender_id=tender.id,
                                source_ref="P32 / P57")
        db.commit()

        out = svc.generate_draft(db, t.id, row.id, actor="user:1")
        db.commit()
        assert out["engine"] == "simulated"
        assert "规则化" in out["note"] or "回退" in out["note"]
        assert row.draft_body and "澄清" in row.draft_body
        assert row.ai_engine == "simulated"
        assert row.status == "DRAFT", "AI 起草绝不自动发函"
        assert row.sent_by is None and row.sent_at is None

        # 关联招标信息进入草稿（规则化也带上下文）
        assert "某某采购中心" in row.draft_body

    def test_generate_draft_rejected_after_sent(self, db):
        t = _tenant(db, "i39s5")
        row = svc.create_letter(db, t.id, actor="user:1", topic="t",
                                question="q", draft_body="正文")
        svc.send_letter(db, t.id, row.id, sent_by="user:1")
        db.commit()
        with pytest.raises(svc.InquiryLifecycleError):
            svc.generate_draft(db, t.id, row.id, actor="user:1")

    def test_send_requires_body_and_valid_channel(self, db):
        t = _tenant(db, "i39s6")
        row = svc.create_letter(db, t.id, actor="user:1", topic="t", question="q")
        db.commit()
        with pytest.raises(svc.InquiryValidationError):
            svc.send_letter(db, t.id, row.id, sent_by="user:1")

        row.draft_body = "正文"
        db.commit()
        with pytest.raises(svc.InquiryValidationError):
            svc.send_letter(db, t.id, row.id, sent_by="user:1",
                            sent_channel="fax")

        svc.send_letter(db, t.id, row.id, sent_by="user:1",
                        sent_channel="platform")
        db.commit()
        assert row.status == "SENT"
        assert row.sent_by == "user:1" and row.sent_at and row.sent_channel == "platform"

    def test_reply_and_close_lifecycle(self, db):
        t = _tenant(db, "i39s7")
        row = svc.create_letter(db, t.id, actor="user:1", topic="t", question="q",
                                draft_body="正文")
        db.commit()
        with pytest.raises(svc.InquiryLifecycleError):
            svc.record_reply(db, t.id, row.id, actor="user:1", reply_body="早回")

        svc.send_letter(db, t.id, row.id, sent_by="user:1")
        db.commit()
        svc.record_reply(db, t.id, row.id, actor="user:1",
                         reply_body="澄清：以 P57 为准", reply_ref="澄清01")
        db.commit()
        assert row.status == "REPLIED" and row.replied_at

        svc.close_letter(db, t.id, row.id, actor="user:1")
        db.commit()
        assert row.status == "CLOSED"
        with pytest.raises(svc.InquiryLifecycleError):
            svc.close_letter(db, t.id, row.id, actor="user:1")

    def test_cancel_only_draft(self, db):
        t = _tenant(db, "i39s8")
        row = svc.create_letter(db, t.id, actor="user:1", topic="t", question="q")
        db.commit()
        svc.cancel_letter(db, t.id, row.id, actor="user:1")
        db.commit()
        assert row.status == "CANCELLED"
        with pytest.raises(svc.InquiryLifecycleError):
            svc.cancel_letter(db, t.id, row.id, actor="user:1")

    def test_summary_and_tenant_scoping(self, db):
        t1 = _tenant(db, "i39s9a")
        t2 = _tenant(db, "i39s9b")
        a = svc.create_letter(db, t1.id, actor="user:1", topic="t1", question="q",
                              draft_body="正文")
        svc.create_letter(db, t1.id, actor="user:1", topic="t2", question="q")
        db.commit()
        svc.send_letter(db, t1.id, a.id, sent_by="user:1")
        db.commit()

        s = svc.summary(db, t1.id)
        assert s["total"] == 2 and s["counts"]["SENT"] == 1 and s["counts"]["DRAFT"] == 1
        assert s["awaiting_reply"] == 1

        assert svc.list_letters(db, t2.id) == []
        with pytest.raises(svc.InquiryTenancyError):
            svc.get_letter(db, t2.id, a.id)


# ======================================================================
# D. HTTP 面
# ======================================================================

class TestInquiryApi:

    def test_requires_auth(self, api_env):
        client, _ = api_env
        assert client.get("/api/inquiry-letters").status_code in (401, 403)
        assert client.post("/api/inquiry-letters", json={}).status_code in (401, 403)

    def test_full_lifecycle_via_api(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env)
        tender = _tender(db, tenant.id)

        r = client.post("/api/inquiry-letters", headers=headers, json={
            "topic": "存储容量歧义", "question": "P32 与 P57 不一致",
            "tender_id": tender.id, "source_ref": "P32/P57",
            "sent_by": "hacker", "status": "SENT",
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "DRAFT" and body["sent_by"] is None
        assert body["created_by"] == "admin"
        lid = body["id"]

        d = client.post(f"/api/inquiry-letters/{lid}/draft", headers=headers,
                        json={})
        assert d.status_code == 200, d.text
        assert d.json()["engine"] in ("llm", "simulated")
        assert d.json()["draft_body"]
        assert d.json()["status"] == "DRAFT"

        s = client.post(f"/api/inquiry-letters/{lid}/send", headers=headers,
                        json={"sent_channel": "email"})
        assert s.status_code == 200, s.text
        assert s.json()["status"] == "SENT" and s.json()["sent_by"] == "admin"

        rp = client.post(f"/api/inquiry-letters/{lid}/reply", headers=headers,
                         json={"reply_body": "以 P57 为准", "reply_ref": "澄清01"})
        assert rp.status_code == 200 and rp.json()["status"] == "REPLIED"

        cl = client.post(f"/api/inquiry-letters/{lid}/close", headers=headers,
                         json={})
        assert cl.status_code == 200 and cl.json()["status"] == "CLOSED"

        lst = client.get("/api/inquiry-letters", headers=headers,
                         params={"tender_id": tender.id})
        assert lst.status_code == 200
        assert lst.json()["total"] == 1
        assert lst.json()["summary"]["counts"]["CLOSED"] == 1

    def test_state_bypass_rejected(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="i39bypass")
        lid = client.post("/api/inquiry-letters", headers=headers, json={
            "topic": "t", "question": "q"}).json()["id"]
        for bad in ({"status": "SENT"}, {"sent_by": "x"}, {"reply_body": "x"}):
            r = client.patch(f"/api/inquiry-letters/{lid}", headers=headers,
                             json=bad)
            assert r.status_code == 400, r.text

    def test_permission_denied(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, code="i39ro", perms=("inquiry.read",))
        r = client.post("/api/inquiry-letters", headers=headers,
                        json={"topic": "t", "question": "q"})
        assert r.status_code == 403
        assert "inquiry.write" in r.json()["detail"]
        assert client.get("/api/inquiry-letters",
                          headers=headers).status_code == 200

    def test_cross_tenant_404(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="i39x")
        other = tenant_service.create_tenant(db, "i39y", "I39Y")
        foreign = _tender(db, other.id, code="IT-F")
        r = client.post("/api/inquiry-letters", headers=headers,
                        json={"topic": "t", "question": "q",
                              "tender_id": foreign.id})
        assert r.status_code == 404
        assert client.post("/api/inquiry-letters/999999/send",
                           headers=headers, json={}).status_code == 404

    def test_invalid_payloads_and_transitions(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="i39bad")
        assert client.post("/api/inquiry-letters", headers=headers,
                           json=["x"]).status_code == 400
        assert client.post("/api/inquiry-letters", headers=headers,
                           json={"topic": "", "question": ""}).status_code == 400

        lid = client.post("/api/inquiry-letters", headers=headers, json={
            "topic": "t", "question": "q"}).json()["id"]
        # 无正文发函 → 400；未发函就回函 → 409
        assert client.post(f"/api/inquiry-letters/{lid}/send",
                           headers=headers, json={}).status_code == 400
        assert client.post(f"/api/inquiry-letters/{lid}/reply",
                           headers=headers,
                           json={"reply_body": "x"}).status_code == 409

    def test_audit_rows(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="i39audit")
        lid = client.post("/api/inquiry-letters", headers=headers, json={
            "topic": "t", "question": "q"}).json()["id"]
        client.post(f"/api/inquiry-letters/{lid}/draft", headers=headers, json={})
        client.post(f"/api/inquiry-letters/{lid}/send", headers=headers, json={})
        rows = db.execute(text(
            "SELECT action FROM audit_logs WHERE tenant_id=:t AND "
            "entity_type='inquiry_letter'"), {"t": tenant.id}).fetchall()
        actions = {r[0] for r in rows}
        assert {"create", "ai_draft", "send"} <= actions, rows
