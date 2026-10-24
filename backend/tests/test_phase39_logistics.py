"""Phase 39.1 — 递交/封装/开标物流留痕测试。

覆盖：
A. ORM 约束：四类记录枚举 / 三态 status / 回执渠道枚举 / tenant NOT NULL。
B. 迁移 140002：139011→140001→140002 建表与索引、对称降级、legacy 幂等、零漂移。
C. 服务层：tenant 守卫、里程碑派生招标、类型证据校验（回执/承运/经办人）、
   序列校验（最终递交/开标）、确认幂等、取消边界、进度汇总。
D. HTTP 面：401/403/404/409/400、服务端身份写入、审计落库。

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

import main as app_main
import models
import rbac as rbac_service
import seed as seed_mod
import submission_service as svc
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    LegacyUserMembership, Membership, Organization, Role, TenantUser, User,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent
INI_PATH = BACKEND_DIR / "alembic.ini"
TABLE = "submission_logistics"
INDEXES = {
    "ix_submission_logistics_tenant_tender",
    "ix_submission_logistics_tenant_milestone",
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


def _seed_tenant(db, code="l39"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _tender(db, tenant_id, code="LT-1", deadline="2026-11-05 09:00"):
    row = models.Tender(tenant_id=tenant_id, code=code, title=f"招标{code}",
                        bid_deadline=deadline)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _milestone(db, tenant_id, tender_id, mtype="submit"):
    row = models.ProjectMilestone(
        tenant_id=tenant_id, tender_id=tender_id, milestone_type=mtype,
        title="递交投标文件", planned_at="2026-11-05 09:00",
        buffer_minutes=0, status="pending", created_by="user:1",
        created_at="2026-10-24 09:00")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _setup_actor(api_env, code="l39api",
                 perms=("logistics.read", "logistics.write")):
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

    def test_tables_and_constants(self):
        assert TABLE in Base.metadata.tables
        assert models.LOGISTICS_RECORD_TYPES == (
            "package", "upload_receipt", "final_submit", "opening")
        assert models.LOGISTICS_STATUSES == ("planned", "done", "cancelled")
        assert models.LOGISTICS_CHANNELS == ("electronic", "onsite", "courier")

    def test_valid_record_persists(self, db):
        t = _seed_tenant(db, "l39m")
        tender = _tender(db, t.id)
        row = models.SubmissionLogistics(
            tenant_id=t.id, tender_id=tender.id, record_type="package",
            status="planned", created_by="user:1", created_at="2026-10-24 09:00")
        db.add(row)
        db.commit()
        db.refresh(row)
        assert row.id is not None and row.confirmed_by is None

    @pytest.mark.parametrize("bad_type", ["", "deliver", "PACKAGE", "upload"])
    def test_invalid_type_rejected(self, db, bad_type):
        t = _seed_tenant(db, "l39m2")
        tender = _tender(db, t.id)
        db.add(models.SubmissionLogistics(
            tenant_id=t.id, tender_id=tender.id, record_type=bad_type,
            created_by="user:1", created_at="2026-10-24 09:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    @pytest.mark.parametrize("bad_status", ["", "open", "DONE", "finished"])
    def test_invalid_status_rejected(self, db, bad_status):
        t = _seed_tenant(db, "l39m3")
        tender = _tender(db, t.id)
        db.add(models.SubmissionLogistics(
            tenant_id=t.id, tender_id=tender.id, record_type="package",
            status=bad_status, created_by="user:1",
            created_at="2026-10-24 09:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    @pytest.mark.parametrize("bad_channel", ["", "email", "fax", "ELECTRONIC"])
    def test_invalid_channel_rejected(self, db, bad_channel):
        t = _seed_tenant(db, "l39m4")
        tender = _tender(db, t.id)
        db.add(models.SubmissionLogistics(
            tenant_id=t.id, tender_id=tender.id, record_type="upload_receipt",
            receipt_channel=bad_channel, created_by="user:1",
            created_at="2026-10-24 09:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_tenant_required(self, db):
        db.add(models.SubmissionLogistics(
            record_type="package", created_by="user:1",
            created_at="2026-10-24 09:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# ======================================================================
# B. 迁移 140002
# ======================================================================

class TestMigration140002:

    @pytest.fixture()
    def env(self, tmp_path):
        url = f"sqlite:///{(tmp_path / 'l39.db').as_posix()}"
        cfg = Config(str(INI_PATH))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        cfg.set_main_option("sqlalchemy.url", url)
        eng = create_engine(url, connect_args={"check_same_thread": False},
                            poolclass=StaticPool)
        try:
            yield cfg, eng
        finally:
            eng.dispose()

    def test_upgrade_creates_table_and_indexes(self, env):
        cfg, eng = env
        command.upgrade(cfg, "140001")
        assert TABLE not in inspect(eng).get_table_names()
        command.upgrade(cfg, "140002")
        assert TABLE in inspect(eng).get_table_names()
        ix = {i["name"] for i in inspect(eng).get_indexes(TABLE)}
        assert INDEXES <= ix, ix

    def test_downgrade_is_symmetric(self, env):
        cfg, eng = env
        command.upgrade(cfg, "140002")
        command.downgrade(cfg, "140001")
        assert TABLE not in inspect(eng).get_table_names()
        command.upgrade(cfg, "140002")
        assert TABLE in inspect(eng).get_table_names()

    def test_upgrade_idempotent_on_legacy_db(self, env):
        cfg, eng = env
        command.upgrade(cfg, "140001")
        Base.metadata.create_all(bind=eng)      # legacy stamped 分支：表已建
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) VALUES (811, 'l39x', 'L39X')"))
            conn.execute(text(
                "INSERT INTO submission_logistics "
                "(id, tenant_id, record_type, status, created_by, created_at) "
                "VALUES (811, 811, 'package', 'planned', 'user:1', '2026-10-24 09:00')"))
        command.upgrade(cfg, "140002")
        with eng.connect() as conn:
            got = conn.execute(text(
                "SELECT record_type FROM submission_logistics WHERE id=811")).scalar()
        assert got == "package"

    def test_zero_drift(self, env):
        cfg, eng = env
        command.upgrade(cfg, "140002")
        meta = {c.name for c in Base.metadata.tables[TABLE].columns}
        cols = {c["name"] for c in inspect(eng).get_columns(TABLE)}
        assert meta == cols

    def test_revision_chain(self):
        import importlib.util
        path = BACKEND_DIR / "alembic" / "versions" / "140002_submission_logistics.py"
        spec = importlib.util.spec_from_file_location("mig_140002", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        assert mod.revision == "140002"
        assert mod.down_revision == "140001"


# ======================================================================
# C. 服务层
# ======================================================================

PHASE39_PERMS = ("logistics.read", "logistics.write",
                 "inquiry.read", "inquiry.write")


class TestRbacPhase39:

    def test_permissions_declared_and_in_biz_admin(self):
        for code in PHASE39_PERMS:
            assert code in rbac_service.SYSTEM_PERMISSIONS, code
            assert code in rbac_service.BIZ_ADMIN_PERMISSIONS, code
            assert code not in rbac_service.SYSTEM_ONLY_PERMISSIONS, code


class TestLogisticsService:

    def test_create_requires_parent(self, db):
        t = _seed_tenant(db, "l39s1")
        with pytest.raises(svc.LogisticsValidationError):
            svc.create_record(db, t.id, actor="user:1", record_type="package")

    def test_create_rejects_cross_tenant_tender(self, db):
        t1 = _seed_tenant(db, "l39s2a")
        t2 = _seed_tenant(db, "l39s2b")
        tender = _tender(db, t1.id)
        with pytest.raises(svc.LogisticsTenancyError):
            svc.create_record(db, t2.id, actor="user:2",
                              record_type="package", tender_id=tender.id)

    def test_milestone_derives_tender_and_rejects_mismatch(self, db):
        t = _seed_tenant(db, "l39s3")
        tender = _tender(db, t.id)
        other = _tender(db, t.id, code="LT-2")
        m = _milestone(db, t.id, tender.id)

        row = svc.create_record(db, t.id, actor="user:1",
                                record_type="package", milestone_id=m.id)
        db.commit()
        assert row.tender_id == tender.id

        with pytest.raises(svc.LogisticsValidationError):
            svc.create_record(db, t.id, actor="user:1",
                              record_type="package", milestone_id=m.id,
                              tender_id=other.id)

    def test_confirm_requires_type_evidence(self, db):
        t = _seed_tenant(db, "l39s4")
        tender = _tender(db, t.id)

        upload = svc.create_record(db, t.id, actor="user:1",
                                   record_type="upload_receipt",
                                   tender_id=tender.id)
        db.commit()
        with pytest.raises(svc.LogisticsValidationError):
            svc.confirm_record(db, t.id, upload.id, actor="user:1")

        pkg = svc.create_record(db, t.id, actor="user:1",
                                record_type="package", tender_id=tender.id)
        db.commit()
        with pytest.raises(svc.LogisticsValidationError):
            svc.confirm_record(db, t.id, pkg.id, actor="user:1")

    def test_sequence_final_submit_and_opening(self, db):
        t = _seed_tenant(db, "l39s5")
        tender = _tender(db, t.id)
        submit = svc.create_record(db, t.id, actor="user:1",
                                   record_type="final_submit",
                                   tender_id=tender.id, receipt_no="R-1",
                                   receipt_channel="onsite")
        db.commit()
        with pytest.raises(svc.LogisticsLifecycleError) as exc:
            svc.confirm_record(db, t.id, submit.id, actor="user:1")
        assert "封装" in str(exc.value)

        pkg = svc.create_record(db, t.id, actor="user:1",
                                record_type="package", tender_id=tender.id,
                                carrier="顺丰", tracking_no="SF123")
        db.commit()
        svc.confirm_record(db, t.id, pkg.id, actor="user:1")
        db.commit()
        svc.confirm_record(db, t.id, submit.id, actor="user:1")
        db.commit()
        assert submit.status == "done" and submit.confirmed_by == "user:1"

        opening = svc.create_record(db, t.id, actor="user:1",
                                    record_type="opening", tender_id=tender.id)
        db.commit()
        svc.confirm_record(db, t.id, opening.id, actor="user:1")
        db.commit()
        assert opening.status == "done"

    def test_confirm_is_not_repeatable_and_cancel_rules(self, db):
        t = _seed_tenant(db, "l39s6")
        tender = _tender(db, t.id)
        row = svc.create_record(db, t.id, actor="user:1",
                                record_type="upload_receipt",
                                tender_id=tender.id, receipt_no="E-9",
                                receipt_channel="electronic")
        db.commit()
        svc.confirm_record(db, t.id, row.id, actor="user:1")
        db.commit()
        with pytest.raises(svc.LogisticsLifecycleError):
            svc.confirm_record(db, t.id, row.id, actor="user:1")
        with pytest.raises(svc.LogisticsLifecycleError):
            svc.cancel_record(db, t.id, row.id, actor="user:1")

        planned = svc.create_record(db, t.id, actor="user:1",
                                    record_type="package",
                                    tender_id=tender.id, carrier="自送")
        db.commit()
        svc.cancel_record(db, t.id, planned.id, actor="user:1")
        db.commit()
        assert planned.status == "cancelled"

    def test_progress_reports_missing_steps(self, db):
        t = _seed_tenant(db, "l39s7")
        tender = _tender(db, t.id)
        p = svc.sequence_progress(db, t.id, tender.id)
        assert p["done_count"] == 0 and p["complete"] is False
        assert p["next_missing"] == "封装"

        row = svc.create_record(db, t.id, actor="user:1", record_type="package",
                                tender_id=tender.id, carrier="自送")
        db.commit()
        svc.confirm_record(db, t.id, row.id, actor="user:1")
        db.commit()
        p = svc.sequence_progress(db, t.id, tender.id)
        assert p["done_count"] == 1
        assert p["next_missing"] == "电子上传回执"

    def test_list_is_tenant_scoped_and_filterable(self, db):
        t1 = _seed_tenant(db, "l39s8a")
        t2 = _seed_tenant(db, "l39s8b")
        tender = _tender(db, t1.id)
        svc.create_record(db, t1.id, actor="user:1", record_type="package",
                          tender_id=tender.id, carrier="A")
        svc.create_record(db, t1.id, actor="user:1", record_type="opening",
                          tender_id=tender.id)
        db.commit()

        assert len(svc.list_records(db, t1.id, tender_id=tender.id)) == 2
        assert len(svc.list_records(db, t1.id, tender_id=tender.id,
                                    record_type="package")) == 1
        assert svc.list_records(db, t2.id, tender_id=tender.id) == []


# ======================================================================
# D. HTTP 面
# ======================================================================

class TestLogisticsApi:

    def _tender(self, db, tenant_id):
        return _tender(db, tenant_id, code="LAPI")

    def test_requires_auth(self, api_env):
        client, _ = api_env
        assert client.get("/api/logistics/records").status_code in (401, 403)
        assert client.post("/api/logistics/records", json={}).status_code in (401, 403)

    def test_create_confirm_progress_flow(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env)
        tender = self._tender(db, tenant.id)

        r = client.post("/api/logistics/records", headers=headers, json={
            "record_type": "upload_receipt", "tender_id": tender.id,
            "receipt_no": "E-2026-001", "receipt_channel": "electronic",
            # 伪造身份字段：必须被忽略
            "confirmed_by": "hacker", "status": "done",
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "planned"
        assert body["confirmed_by"] is None
        assert body["created_by"] == "admin"
        rid = body["id"]

        c = client.post(f"/api/logistics/records/{rid}/confirm",
                        headers=headers, json={"occurred_at": "2026-11-05 08:30"})
        assert c.status_code == 200, c.text
        assert c.json()["status"] == "done"
        assert c.json()["confirmed_by"] == "admin"
        assert c.json()["occurred_at"] == "2026-11-05 08:30"

        # 重复确认 → 409
        assert client.post(f"/api/logistics/records/{rid}/confirm",
                           headers=headers, json={}).status_code == 409

        p = client.get("/api/logistics/progress", headers=headers,
                       params={"tender_id": tender.id})
        assert p.status_code == 200
        assert p.json()["done_count"] == 1

        lst = client.get("/api/logistics/records", headers=headers,
                         params={"tender_id": tender.id})
        assert lst.json()["total"] == 1

    def test_permission_denied(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, code="l39ro", perms=("logistics.read",))
        tender = self._tender(db, tenant.id)
        r = client.post("/api/logistics/records", headers=headers,
                        json={"record_type": "package", "tender_id": tender.id})
        assert r.status_code == 403
        assert "logistics.write" in r.json()["detail"]

    def test_cross_tenant_404(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="l39x")
        other = tenant_service.create_tenant(db, "l39y", "L39Y")
        foreign = _tender(db, other.id, code="L-F")
        r = client.post("/api/logistics/records", headers=headers,
                        json={"record_type": "package", "tender_id": foreign.id})
        assert r.status_code == 404
        assert client.get("/api/logistics/records/999999", headers=headers).status_code in (404, 405)

    def test_invalid_payloads_400(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="l39bad")
        tender = self._tender(db, tenant.id)
        assert client.post("/api/logistics/records", headers=headers,
                           json=["x"]).status_code == 400
        assert client.post("/api/logistics/records", headers=headers,
                           json={"record_type": "deliver",
                                 "tender_id": tender.id}).status_code == 400
        assert client.post("/api/logistics/records", headers=headers,
                           json={"record_type": "package"}).status_code == 400
        assert client.post("/api/logistics/records", headers=headers,
                           json={"record_type": "package",
                                 "tender_id": "abc"}).status_code == 400

    def test_audit_rows_written(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="l39audit")
        tender = self._tender(db, tenant.id)
        rid = client.post("/api/logistics/records", headers=headers, json={
            "record_type": "package", "tender_id": tender.id,
            "carrier": "自送"}).json()["id"]
        client.post(f"/api/logistics/records/{rid}/confirm", headers=headers,
                    json={})
        rows = db.execute(text(
            "SELECT action, entity_type FROM audit_logs WHERE tenant_id=:t"),
            {"t": tenant.id}).fetchall()
        actions = {r[0] for r in rows}
        assert {"create", "confirm"} <= actions, rows
        assert all(r[1] == "submission_logistics" for r in rows)
