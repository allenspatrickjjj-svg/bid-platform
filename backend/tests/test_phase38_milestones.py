"""Phase 38.1 — 项目时间控制 + 提醒基础设施的持久化层测试。

覆盖范围（本 Phase 只做持久化 + RBAC 基础，倒排/API/扫描在 38.2–38.4）：

A. ORM 模型与库层约束
   - 两表在 Base.metadata 注册且可正常插入；
   - milestone_type 七类枚举、status 四态、buffer_minutes 非负
     均由 CheckConstraint 在库层 fail closed；
   - Reminder channel 仅 in_app（spec Non-goals：不接外部邮件/短信）、
     status 四态、lead_minutes 非负同样库层兜底；
   - tenant_id 非空（跨租户拒绝的前提）。
B. 迁移 140001（140001_project_milestones_reminders）
   - 139011 → 140001 建出两表 + 四个索引；
   - 140001 → 139011 对称降级（表与索引全部移除）；
   - 幂等：legacy 库已被 create_all 建表时 upgrade 不报错、不丢数据；
   - 迁移产物与 ORM metadata 列集合零漂移。
C. RBAC 四点
   - SYSTEM_PERMISSIONS 含 milestone.read/write、reminder.read/write；
   - BIZ_ADMIN_PERMISSIONS 含上述四点（租户业务管理员最小授权）；
   - ensure_system_rbac 真实播种四点；provision_tenant_business_admin
     首调授予、再调幂等。

隔离纪律：ORM 测试用独立内存 SQLite（StaticPool）；迁移测试用独立临时文件
SQLite（迁移经 NullPool 自建连接，内存库会丢表）；绝不触碰真实
backend/bid_platform.db。
"""
from __future__ import annotations

import datetime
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
import milestone_service as ms
import models
import rbac as rbac_service
import reminder_service as rs
import seed as seed_mod
import tenant as tenant_service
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

BACKEND_DIR = Path(__file__).resolve().parent.parent
INI_PATH = BACKEND_DIR / "alembic.ini"

MILESTONES = "project_milestones"
REMINDERS = "reminders"
MILESTONE_INDEXES = {
    "ix_project_milestone_tenant_tender",
    "ix_project_milestone_tenant_project",
}
REMINDER_INDEXES = {"ix_reminder_tenant_due", "ix_reminder_milestone"}


# ----------------------------------------------------------------------
# fixtures
# ----------------------------------------------------------------------

@pytest.fixture()
def db():
    """独立内存 SQLite（StaticPool 单连接共享），只建 metadata 不跑迁移。"""
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    try:
        yield s
    finally:
        s.close()
        tmp_engine.dispose()


@pytest.fixture()
def migration_env(tmp_path):
    """临时文件 SQLite + Alembic Config（每个测试独立空库）。"""
    db_file = tmp_path / "phase38_mig.db"
    url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(INI_PATH))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    eng = create_engine(url, connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    try:
        yield cfg, eng
    finally:
        eng.dispose()


def _biz_tables(eng) -> set[str]:
    return {t for t in inspect(eng).get_table_names()
            if t != "alembic_version" and not t.startswith("sqlite_")}


def _seed_tenant(db, code="p38"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_milestone(db, tenant_id, **over):
    payload = dict(
        tenant_id=tenant_id,
        milestone_type="submit",
        title="递交投标文件",
        planned_at="2026-11-01 09:00",
        buffer_minutes=30,
        status="pending",
        created_by="user:1",
        created_at="2026-10-23 21:00",
    )
    payload.update(over)
    return models.ProjectMilestone(**payload)


def _make_reminder(db, tenant_id, milestone_id, **over):
    payload = dict(
        tenant_id=tenant_id,
        milestone_id=milestone_id,
        remind_at="2026-10-31 09:00",
        lead_minutes=1440,
        channel="in_app",
        status="pending",
        message="递交投标文件 还有 1 天",
        created_by="user:1",
        created_at="2026-10-23 21:00",
    )
    payload.update(over)
    return models.Reminder(**payload)


# ======================================================================
# A. ORM 模型与库层约束
# ======================================================================

class TestModelRegistration:

    def test_tables_registered_in_metadata(self):
        assert MILESTONES in Base.metadata.tables
        assert REMINDERS in Base.metadata.tables

    def test_enum_constants_match_check_constraint(self):
        """模块常量与 CheckConstraint 的枚举必须一致（防两处口径漂移）。"""
        assert models.MILESTONE_TYPES == (
            "finalize", "print", "package", "depart", "arrive", "upload", "submit")
        assert models.MILESTONE_STATUSES == (
            "pending", "done", "missed", "cancelled")
        assert models.REMINDER_STATUSES == (
            "pending", "sent", "cancelled", "dismissed")
        # Non-goals：外部渠道不开放
        assert models.REMINDER_CHANNELS == ("in_app",)

    def test_valid_milestone_and_reminder_persist(self, db):
        t = _seed_tenant(db)
        m = _make_milestone(db, t.id)
        db.add(m)
        db.commit()
        db.refresh(m)
        assert m.id is not None
        assert m.status == "pending"
        assert m.buffer_minutes == 30

        r = _make_reminder(db, t.id, m.id)
        db.add(r)
        db.commit()
        db.refresh(r)
        assert r.id is not None
        assert r.channel == "in_app"
        assert r.status == "pending"
        assert r.sent_at is None

    def test_default_status_and_channel_applied(self, db):
        t = _seed_tenant(db)
        m = models.ProjectMilestone(
            tenant_id=t.id, milestone_type="finalize", title="定稿",
            created_by="user:1", created_at="2026-10-23 21:00")
        db.add(m)
        db.commit()
        db.refresh(m)
        assert m.status == "pending"

        r = models.Reminder(
            tenant_id=t.id, milestone_id=m.id, remind_at="2026-10-30 08:00",
            created_by="user:1", created_at="2026-10-23 21:00")
        db.add(r)
        db.commit()
        db.refresh(r)
        assert r.channel == "in_app"
        assert r.status == "pending"

    @pytest.mark.parametrize("bad_type", ["", "sign", "SUBMIT", "deliver"])
    def test_invalid_milestone_type_rejected(self, db, bad_type):
        t = _seed_tenant(db)
        db.add(_make_milestone(db, t.id, milestone_type=bad_type))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    @pytest.mark.parametrize("bad_status", ["", "open", "PENDING", "finished"])
    def test_invalid_milestone_status_rejected(self, db, bad_status):
        t = _seed_tenant(db)
        db.add(_make_milestone(db, t.id, status=bad_status))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_negative_buffer_rejected(self, db):
        t = _seed_tenant(db)
        db.add(_make_milestone(db, t.id, buffer_minutes=-1))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_milestone_tenant_id_required(self, db):
        db.add(models.ProjectMilestone(
            milestone_type="print", title="打印",
            created_by="user:1", created_at="2026-10-23 21:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    @pytest.mark.parametrize("bad_channel", ["email", "sms", "webhook", ""])
    def test_reminder_channel_restricted_to_in_app(self, db, bad_channel):
        """spec Non-goals：不接外部邮件/短信 → 库层固化 fail closed。"""
        t = _seed_tenant(db)
        m = _make_milestone(db, t.id)
        db.add(m)
        db.commit()
        db.add(_make_reminder(db, t.id, m.id, channel=bad_channel))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    @pytest.mark.parametrize("bad_status", ["", "fired", "PENDING", "failed"])
    def test_invalid_reminder_status_rejected(self, db, bad_status):
        t = _seed_tenant(db)
        m = _make_milestone(db, t.id)
        db.add(m)
        db.commit()
        db.add(_make_reminder(db, t.id, m.id, status=bad_status))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_negative_lead_minutes_rejected(self, db):
        t = _seed_tenant(db)
        m = _make_milestone(db, t.id)
        db.add(m)
        db.commit()
        db.add(_make_reminder(db, t.id, m.id, lead_minutes=-5))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_reminder_requires_milestone_and_tenant(self, db):
        t = _seed_tenant(db)
        db.add(models.Reminder(tenant_id=t.id, remind_at="2026-10-30 08:00",
                               created_by="user:1",
                               created_at="2026-10-23 21:00"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_metadata_columns_cover_spec_fields(self, db):
        """spec 要求的 metadata[地点/交通/住宿/CA-UKey] 必须是真实列。"""
        cols = {c.name for c in models.ProjectMilestone.__table__.columns}
        assert {"location", "transport", "lodging", "ca_ukey"} <= cols
        assert {"planned_at", "actual_at", "buffer_minutes"} <= cols
        assert {"milestone_type", "status", "tenant_id", "tender_id",
                "biz_project_id"} <= cols


# ======================================================================
# B. 迁移 140001
# ======================================================================

class TestMigration140001:

    def test_upgrade_creates_tables_and_indexes(self, migration_env):
        cfg, eng = migration_env
        command.upgrade(cfg, "139011")
        assert MILESTONES not in _biz_tables(eng)
        assert REMINDERS not in _biz_tables(eng)

        command.upgrade(cfg, "140001")
        tables = _biz_tables(eng)
        assert MILESTONES in tables and REMINDERS in tables
        m_ix = {ix["name"] for ix in inspect(eng).get_indexes(MILESTONES)}
        r_ix = {ix["name"] for ix in inspect(eng).get_indexes(REMINDERS)}
        assert MILESTONE_INDEXES <= m_ix, m_ix
        assert REMINDER_INDEXES <= r_ix, r_ix

    def test_downgrade_is_symmetric(self, migration_env):
        cfg, eng = migration_env
        command.upgrade(cfg, "140001")
        command.downgrade(cfg, "139011")
        tables = _biz_tables(eng)
        assert MILESTONES not in tables
        assert REMINDERS not in tables

        # 再升级：回滚路径可逆
        command.upgrade(cfg, "140001")
        tables = _biz_tables(eng)
        assert MILESTONES in tables and REMINDERS in tables

    def test_upgrade_is_idempotent_on_legacy_db(self, migration_env):
        """legacy 库已由 create_all 建表（init_db 的 stamped 分支）：upgrade 不报错、不丢数据。"""
        cfg, eng = migration_env
        command.upgrade(cfg, "139011")
        # 模拟旧库：业务表先由 create_all 建好（但 alembic 版本停在 139011）
        Base.metadata.create_all(bind=eng)
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO tenants (id, code, name) VALUES (801, 'legacy38', 'Legacy 38')"))
            conn.execute(text(
                "INSERT INTO project_milestones "
                "(id, tenant_id, milestone_type, title, status, created_by, created_at) "
                "VALUES (801, 801, 'submit', '存量节点', 'pending', 'user:1', '2026-10-23 21:00')"))

        command.upgrade(cfg, "140001")   # 幂等：表已存在则跳过 DDL
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT title FROM project_milestones WHERE id=801")).fetchall()
        assert rows and rows[0][0] == "存量节点", "幂等升级不得丢数据"

    def test_migration_matches_metadata_zero_drift(self, migration_env):
        cfg, eng = migration_env
        command.upgrade(cfg, "140001")
        insp = inspect(eng)
        for tbl in (MILESTONES, REMINDERS):
            meta_cols = {c.name for c in Base.metadata.tables[tbl].columns}
            db_cols = {c["name"] for c in insp.get_columns(tbl)}
            assert meta_cols == db_cols, (
                f"{tbl} 列漂移：仅 ORM={sorted(meta_cols - db_cols)} "
                f"仅迁移={sorted(db_cols - meta_cols)}")

    def test_revision_chain_attaches_to_139011(self):
        import importlib.util
        path = BACKEND_DIR / "alembic" / "versions" / \
            "140001_project_milestones_reminders.py"
        spec = importlib.util.spec_from_file_location("mig_140001", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        assert mod.revision == "140001"
        assert mod.down_revision == "139011"
        assert mod.branch_labels is None
        assert mod.depends_on is None


# ======================================================================
# C. RBAC 四点
# ======================================================================

PHASE38_PERMS = (
    "milestone.read", "milestone.write", "reminder.read", "reminder.write",
)


class TestRbacPhase38:

    def test_permission_points_declared(self):
        for code in PHASE38_PERMS:
            assert code in rbac_service.SYSTEM_PERMISSIONS, code
            assert rbac_service.SYSTEM_PERMISSIONS[code].strip(), code

    def test_biz_admin_minimal_set_includes_phase38(self):
        for code in PHASE38_PERMS:
            assert code in rbac_service.BIZ_ADMIN_PERMISSIONS, code

    def test_phase38_perms_are_not_system_only(self):
        """四点均为租户作用域业务权限，不得落入系统独占集（否则 biz_admin 永远拿不到）。"""
        assert not (set(PHASE38_PERMS) & rbac_service.SYSTEM_ONLY_PERMISSIONS)

    def test_ensure_system_rbac_seeds_phase38_permissions(self, db):
        rbac_service.ensure_system_rbac(db)
        codes = {p.code for p in db.query(models.Permission).all()}
        assert set(PHASE38_PERMS) <= codes

        # 幂等：重复初始化不新增、不报错
        before = db.query(models.Permission).count()
        rbac_service.ensure_system_rbac(db)
        assert db.query(models.Permission).count() == before

    def test_provision_biz_admin_grants_phase38_and_is_idempotent(self, db):
        rbac_service.ensure_system_rbac(db)
        t = _seed_tenant(db, "p38biz")
        role = rbac_service.create_role(db, t.id, "biz_admin", "业务管理员")

        first = rbac_service.provision_tenant_business_admin(db, t.id, role.id)
        assert set(PHASE38_PERMS) <= set(first["granted"])
        assert first["already"] == []

        granted_codes = rbac_service.role_permission_codes(db, role.id)
        assert set(PHASE38_PERMS) <= granted_codes

        # 幂等：第二次全部进 already，不再重复授予
        second = rbac_service.provision_tenant_business_admin(db, t.id, role.id)
        assert second["granted"] == []
        assert set(PHASE38_PERMS) <= set(second["already"])

    def test_provision_rejects_cross_tenant_role(self, db):
        rbac_service.ensure_system_rbac(db)
        t1 = _seed_tenant(db, "p38c1")
        t2 = _seed_tenant(db, "p38c2")
        role = rbac_service.create_role(db, t1.id, "biz_admin", "业务管理员")
        with pytest.raises(rbac_service.RbacError):
            rbac_service.provision_tenant_business_admin(db, t2.id, role.id)


# ======================================================================
# D. 倒排计划服务（Phase 38.2）
# ======================================================================

class TestBackplan:

    def _tender(self, db, tenant_id, deadline="2026-11-05 09:00", code="T-38"):
        row = models.Tender(tenant_id=tenant_id, code=code, title="测试招标",
                            bid_deadline=deadline, status="draft")
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    def test_compute_backplan_is_deterministic(self):
        anchor = ms.parse_dt("2026-11-05 09:00")
        a = ms.compute_backplan(anchor, dict(ms.DEFAULT_BUFFER_MINUTES))
        b = ms.compute_backplan(anchor, dict(ms.DEFAULT_BUFFER_MINUTES))
        assert a == b
        # 正序严格递增：finalize < print < ... < submit
        chain = [a[t] for t in ms.BACKPLAN_CHAIN]
        assert chain == sorted(chain)
        assert len(set(chain)) == len(chain)

    def test_compute_backplan_anchor_and_buffers(self):
        anchor = ms.parse_dt("2026-11-05 09:00")
        planned = ms.compute_backplan(anchor, dict(ms.DEFAULT_BUFFER_MINUTES))
        assert planned["submit"] == anchor
        assert planned["upload"] == anchor - datetime.timedelta(minutes=60)
        assert planned["arrive"] == anchor - datetime.timedelta(minutes=180)
        assert planned["finalize"] == anchor - datetime.timedelta(
            minutes=sum(v for k, v in ms.DEFAULT_BUFFER_MINUTES.items() if k != "submit"))

    def test_backplan_creates_seven_pending_milestones(self, db):
        t = _seed_tenant(db, "p38bp")
        tender = self._tender(db, t.id)
        out = ms.backplan(db, t.id, tender.id, actor="user:1")
        db.commit()

        assert out["created"] == 7 and out["updated"] == 0 and out["skipped"] == 0
        assert out["replanned"] is True
        assert out["anchor"] == "2026-11-05 09:00"
        types = [x["milestone_type"] for x in out["milestones"]]
        assert types == list(ms.BACKPLAN_CHAIN)
        assert all(x["status"] == "pending" for x in out["milestones"])
        # submit 计划时间 == bid_deadline
        submit = [x for x in out["milestones"] if x["milestone_type"] == "submit"][0]
        assert submit["planned_at"] == "2026-11-05 09:00"

    def test_backplan_without_replan_does_not_overwrite(self, db):
        t = _seed_tenant(db, "p38bp2")
        tender = self._tender(db, t.id)
        ms.backplan(db, t.id, tender.id, actor="user:1")
        db.commit()

        # 人工调整一个节点
        row = [m for m in ms.list_milestones(db, t.id, tender_id=tender.id)
               if m.milestone_type == "finalize"][0]
        ms.update_milestone(db, t.id, row.id, actor="user:1",
                            planned_at="2026-11-01 08:00")
        db.commit()

        out = ms.backplan(db, t.id, tender.id, actor="user:1", replan=False)
        db.commit()
        assert out["created"] == 0 and out["updated"] == 0 and out["skipped"] == 7
        assert out["replanned"] is False
        row = [m for m in ms.list_milestones(db, t.id, tender_id=tender.id)
               if m.milestone_type == "finalize"][0]
        assert row.planned_at == "2026-11-01 08:00", "默认倒排不得覆盖人工调整"

    def test_backplan_replan_updates_pending_but_preserves_done(self, db):
        t = _seed_tenant(db, "p38bp3")
        tender = self._tender(db, t.id)
        ms.backplan(db, t.id, tender.id, actor="user:1")
        db.commit()

        done_row = [m for m in ms.list_milestones(db, t.id, tender_id=tender.id)
                    if m.milestone_type == "finalize"][0]
        ms.complete_milestone(db, t.id, done_row.id, actor="user:1",
                              actual_at="2026-11-01 12:00")
        db.commit()
        frozen = done_row.planned_at

        out = ms.backplan(db, t.id, tender.id, actor="user:1", replan=True,
                          anchor="2026-11-08 09:00")
        db.commit()
        assert out["skipped"] == 1 and out["updated"] == 6 and out["created"] == 0
        done_row = ms.get_milestone(db, t.id, done_row.id)
        assert done_row.status == "done"
        assert done_row.planned_at == frozen, "done 节点的计划时间属历史证据，不得重排"

    def test_backplan_applies_buffer_overrides(self, db):
        t = _seed_tenant(db, "p38bp4")
        tender = self._tender(db, t.id)
        out = ms.backplan(db, t.id, tender.id, actor="user:1",
                          buffer_overrides={"upload": 30, "finalize": 600})
        db.commit()
        by_type = {x["milestone_type"]: x for x in out["milestones"]}
        assert by_type["upload"]["buffer_minutes"] == 30
        assert by_type["finalize"]["buffer_minutes"] == 600
        assert by_type["upload"]["planned_at"] == "2026-11-05 08:30"

    @pytest.mark.parametrize("bad", [{"nope": 10}, {"upload": -1}, {"upload": "x"}])
    def test_backplan_rejects_invalid_buffer_overrides(self, db, bad):
        t = _seed_tenant(db, "p38bp5")
        tender = self._tender(db, t.id)
        with pytest.raises(ms.MilestoneValidationError):
            ms.backplan(db, t.id, tender.id, actor="user:1", buffer_overrides=bad)

    def test_backplan_rejects_missing_or_invalid_deadline(self, db):
        t = _seed_tenant(db, "p38bp6")
        no_deadline = models.Tender(tenant_id=t.id, code="T-ND", title="无截止",
                                    bid_deadline=None)
        db.add(no_deadline)
        bad_deadline = models.Tender(tenant_id=t.id, code="T-BD", title="坏截止",
                                     bid_deadline="下周三")
        db.add(bad_deadline)
        db.commit()

        with pytest.raises(ms.MilestoneValidationError):
            ms.backplan(db, t.id, no_deadline.id, actor="user:1")
        with pytest.raises(ms.MilestoneValidationError):
            ms.backplan(db, t.id, bad_deadline.id, actor="user:1")

    def test_backplan_uses_explicit_anchor_over_tender_deadline(self, db):
        t = _seed_tenant(db, "p38bp7")
        tender = self._tender(db, t.id, deadline="2026-11-05 09:00")
        out = ms.backplan(db, t.id, tender.id, actor="user:1",
                          anchor="2026-12-01 10:00")
        db.commit()
        assert out["anchor"] == "2026-12-01 10:00"
        submit = [x for x in out["milestones"] if x["milestone_type"] == "submit"][0]
        assert submit["planned_at"] == "2026-12-01 10:00"

    def test_backplan_rejects_cross_tenant_tender(self, db):
        t1 = _seed_tenant(db, "p38bp8a")
        t2 = _seed_tenant(db, "p38bp8b")
        tender = self._tender(db, t1.id)
        with pytest.raises(ms.MilestoneTenancyError):
            ms.backplan(db, t2.id, tender.id, actor="user:2")


# ======================================================================
# E. 里程碑人工 CRUD 与状态机（Phase 38.2）
# ======================================================================

class TestMilestoneCrud:

    def _tender(self, db, tenant_id, deadline="2026-11-05 09:00"):
        row = models.Tender(tenant_id=tenant_id, code="T-C", title="CRUD 招标",
                            bid_deadline=deadline)
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    def test_create_uses_default_label_and_rejects_actual(self, db):
        t = _seed_tenant(db, "p38c1")
        tender = self._tender(db, t.id)
        row = ms.create_milestone(db, t.id, actor="user:1",
                                  milestone_type="submit", tender_id=tender.id,
                                  planned_at="2026-11-05 09:00")
        db.commit()
        assert row.title == ms.MILESTONE_LABELS["submit"]
        assert row.actual_at is None and row.status == "pending"
        assert row.biz_project_id is None  # tender 无 biz_project_id 时为 None

    @pytest.mark.parametrize("bad_type", ["", "sign", "Submit", "SUBMIT"])
    def test_create_rejects_invalid_type(self, db, bad_type):
        t = _seed_tenant(db, "p38c2")
        tender = self._tender(db, t.id)
        with pytest.raises(ms.MilestoneValidationError):
            ms.create_milestone(db, t.id, actor="user:1",
                                milestone_type=bad_type, tender_id=tender.id)

    def test_create_normalizes_surrounding_whitespace(self, db):
        """首尾空格属输入噪声，归一化后接受（不是非法类型）。"""
        t = _seed_tenant(db, "p38c2n")
        tender = self._tender(db, t.id)
        row = ms.create_milestone(db, t.id, actor="user:1",
                                  milestone_type=" submit ", tender_id=tender.id)
        db.commit()
        assert row.milestone_type == "submit"

    def test_create_requires_parent(self, db):
        t = _seed_tenant(db, "p38c3")
        with pytest.raises(ms.MilestoneValidationError):
            ms.create_milestone(db, t.id, actor="user:1", milestone_type="submit")

    def test_create_rejects_foreign_tender_and_project(self, db):
        t1 = _seed_tenant(db, "p38c4a")
        t2 = _seed_tenant(db, "p38c4b")
        tender = self._tender(db, t1.id)
        proj = models.BizProject(tenant_id=t1.id, name="外部项目")
        db.add(proj)
        db.commit()
        db.refresh(proj)

        with pytest.raises(ms.MilestoneTenancyError):
            ms.create_milestone(db, t2.id, actor="user:2",
                                milestone_type="print", tender_id=tender.id)
        with pytest.raises(ms.MilestoneTenancyError):
            ms.create_milestone(db, t2.id, actor="user:2",
                                milestone_type="print", biz_project_id=proj.id)

    def test_create_inherits_biz_project_from_tender(self, db):
        t = _seed_tenant(db, "p38c5")
        proj = models.BizProject(tenant_id=t.id, name="投标项目")
        db.add(proj)
        db.commit()
        db.refresh(proj)
        tender = self._tender(db, t.id)
        tender.biz_project_id = proj.id
        db.commit()

        row = ms.create_milestone(db, t.id, actor="user:1",
                                  milestone_type="arrive", tender_id=tender.id)
        db.commit()
        assert row.biz_project_id == proj.id

    def test_update_rejects_done_and_accepts_metadata(self, db):
        t = _seed_tenant(db, "p38c6")
        tender = self._tender(db, t.id)
        row = ms.create_milestone(db, t.id, actor="user:1",
                                  milestone_type="depart", tender_id=tender.id)
        db.commit()

        ms.update_milestone(db, t.id, row.id, actor="user:1",
                            location="市政务中心", transport="高铁 G123",
                            lodging="周边酒店", ca_ukey="CA-UKey 已携带")
        db.commit()
        assert row.location == "市政务中心" and row.ca_ukey == "CA-UKey 已携带"

        ms.complete_milestone(db, t.id, row.id, actor="user:1")
        db.commit()
        with pytest.raises(ms.MilestoneLifecycleError):
            ms.update_milestone(db, t.id, row.id, actor="user:1", location="改地点")

    def test_complete_is_server_timed_and_not_repeatable(self, db):
        t = _seed_tenant(db, "p38c7")
        tender = self._tender(db, t.id)
        row = ms.create_milestone(db, t.id, actor="user:1",
                                  milestone_type="package", tender_id=tender.id)
        db.commit()

        ms.complete_milestone(db, t.id, row.id, actor="user:1")
        db.commit()
        assert row.status == "done" and row.actual_at

        with pytest.raises(ms.MilestoneLifecycleError):
            ms.complete_milestone(db, t.id, row.id, actor="user:1")

    def test_cancel_then_complete_denied(self, db):
        t = _seed_tenant(db, "p38c8")
        tender = self._tender(db, t.id)
        row = ms.create_milestone(db, t.id, actor="user:1",
                                  milestone_type="upload", tender_id=tender.id)
        db.commit()
        ms.cancel_milestone(db, t.id, row.id, actor="user:1")
        db.commit()
        assert row.status == "cancelled"
        with pytest.raises(ms.MilestoneLifecycleError):
            ms.complete_milestone(db, t.id, row.id, actor="user:1")

    def test_list_is_tenant_scoped(self, db):
        t1 = _seed_tenant(db, "p38c9a")
        t2 = _seed_tenant(db, "p38c9b")
        tender = self._tender(db, t1.id)
        ms.create_milestone(db, t1.id, actor="user:1",
                            milestone_type="submit", tender_id=tender.id)
        db.commit()

        assert len(ms.list_milestones(db, t1.id, tender_id=tender.id)) == 1
        assert ms.list_milestones(db, t2.id, tender_id=tender.id) == []

        with pytest.raises(ms.MilestoneTenancyError):
            ms.get_milestone(db, t2.id, 1)


# ======================================================================
# F. HTTP 面（Phase 38.3）：认证 / 权限 / 跨租户 / 状态机绕过拒绝 / 审计
# ======================================================================

@pytest.fixture()
def api_env(monkeypatch):
    """独立内存库 + 依赖覆盖 + 已登录主会话（绝不触碰真实库）。"""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    engine.dispose()


def _setup_actor(api_env, code="p38api",
                 perms=("milestone.read", "milestone.write")):
    """已认证 admin + Identity Bridge + 租户内自定义角色授权（服务端身份链）。"""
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


def _make_tender(db, tenant_id, deadline="2026-11-05 09:00", code="T-API"):
    row = models.Tender(tenant_id=tenant_id, code=code, title=f"招标{code}",
                        bid_deadline=deadline)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestMilestoneApi:

    def test_requires_authentication(self, api_env):
        client, _ = api_env
        assert client.get("/api/milestones").status_code in (401, 403)
        assert client.post("/api/milestones", json={}).status_code in (401, 403)

    def test_create_and_list_with_server_identity(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env)
        tender = _make_tender(db, tenant.id)

        r = client.post("/api/milestones", headers=headers, json={
            "milestone_type": "submit", "tender_id": tender.id,
            "planned_at": "2026-11-05 09:00",
            # 伪造字段：服务端必须忽略
            "created_by": "hacker", "status": "done", "actual_at": "2020-01-01",
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["created_by"] == "admin"
        assert body["status"] == "pending"
        assert body["actual_at"] is None
        assert body["title"] == ms.MILESTONE_LABELS["submit"]

        r2 = client.get("/api/milestones", headers=headers,
                        params={"tender_id": tender.id})
        assert r2.status_code == 200
        assert r2.json()["total"] == 1

    def test_permission_denied_is_403(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, code="p38noperm", perms=("milestone.read",))
        tender = _make_tender(db, tenant.id)
        r = client.post("/api/milestones", headers=headers, json={
            "milestone_type": "submit", "tender_id": tender.id})
        assert r.status_code == 403
        assert "milestone.write" in r.json()["detail"]

    def test_patch_rejects_state_bypass(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="p38bypass")
        tender = _make_tender(db, tenant.id)
        mid = client.post("/api/milestones", headers=headers, json={
            "milestone_type": "print", "tender_id": tender.id}).json()["id"]

        for bad in ({"status": "done"}, {"actual_at": "2026-11-01 00:00"}):
            r = client.patch(f"/api/milestones/{mid}", headers=headers, json=bad)
            assert r.status_code == 400, r.text

        r = client.patch(f"/api/milestones/{mid}", headers=headers,
                         json={"planned_at": "2026-11-03 10:00",
                               "location": "打印店"})
        assert r.status_code == 200, r.text
        assert r.json()["planned_at"] == "2026-11-03 10:00"
        assert r.json()["location"] == "打印店"

    def test_complete_and_cancel_flow(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="p38flow")
        tender = _make_tender(db, tenant.id)
        mid = client.post("/api/milestones", headers=headers, json={
            "milestone_type": "depart", "tender_id": tender.id}).json()["id"]

        r = client.post(f"/api/milestones/{mid}/complete", headers=headers, json={})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "done" and r.json()["actual_at"]

        # 二次完成 → 409（不回退历史证据）
        assert client.post(f"/api/milestones/{mid}/complete",
                           headers=headers, json={}).status_code == 409

        mid2 = client.post("/api/milestones", headers=headers, json={
            "milestone_type": "upload", "tender_id": tender.id}).json()["id"]
        r = client.post(f"/api/milestones/{mid2}/cancel", headers=headers, json={})
        assert r.status_code == 200 and r.json()["status"] == "cancelled"

    def test_backplan_endpoint_and_idempotency(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="p38bp")
        tender = _make_tender(db, tenant.id)

        r = client.post("/api/milestones/backplan", headers=headers,
                        json={"tender_id": tender.id})
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["created"] == 7 and out["replanned"] is True
        assert [x["milestone_type"] for x in out["milestones"]] == \
            list(ms.BACKPLAN_CHAIN)

        r2 = client.post("/api/milestones/backplan", headers=headers,
                         json={"tender_id": tender.id})
        assert r2.status_code == 200
        assert r2.json()["created"] == 0 and r2.json()["skipped"] == 7

    def test_backplan_rejects_missing_deadline_400(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="p38nodead")
        tender = _make_tender(db, tenant.id, deadline=None)
        r = client.post("/api/milestones/backplan", headers=headers,
                        json={"tender_id": tender.id})
        assert r.status_code == 400
        assert "bid_deadline" in r.json()["detail"]

    def test_cross_tenant_tender_is_404(self, api_env):
        client, db, tenant_a, headers = _setup_actor(api_env, code="p38ta")
        tb = tenant_service.create_tenant(db, "p38tb", "P38TB")
        tender_b = _make_tender(db, tb.id, code="T-B")

        r = client.post("/api/milestones", headers=headers,
                        json={"milestone_type": "submit", "tender_id": tender_b.id})
        assert r.status_code == 404, r.text

        r2 = client.post("/api/milestones/backplan", headers=headers,
                         json={"tender_id": tender_b.id})
        assert r2.status_code == 404, r2.text

    def test_missing_milestone_is_404(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="p38gone")
        r = client.post("/api/milestones/999999/complete", headers=headers, json={})
        assert r.status_code == 404

    def test_invalid_payload_shapes_are_400(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="p38bad")
        tender = _make_tender(db, tenant.id)

        assert client.post("/api/milestones", headers=headers,
                           json=["not-an-object"]).status_code == 400
        assert client.post("/api/milestones", headers=headers,
                           json={"milestone_type": "sign",
                                 "tender_id": tender.id}).status_code == 400
        assert client.post("/api/milestones", headers=headers,
                           json={"milestone_type": "submit"}).status_code == 400
        assert client.post("/api/milestones/backplan", headers=headers,
                           json={"tender_id": "abc"}).status_code == 400
        assert client.post("/api/milestones/backplan", headers=headers,
                           json={"tender_id": tender.id,
                                 "buffer_overrides": [1, 2]}).status_code == 400

    def test_audit_rows_written(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, code="p38audit")
        tender = _make_tender(db, tenant.id)
        client.post("/api/milestones/backplan", headers=headers,
                    json={"tender_id": tender.id})
        rows = db.execute(text(
            "SELECT entity_type, action FROM audit_logs WHERE tenant_id=:t"),
            {"t": tenant.id}).fetchall()
        assert any(r[1] == "backplan" for r in rows), rows


# ======================================================================
# G. 提醒与到期扫描（Phase 38.4）
# ======================================================================

class TestReminderService:

    def _milestone(self, db, tenant_id, planned_at="2026-11-05 09:00",
                   mtype="submit"):
        t = _seed_tenant(db, f"r38-{tenant_id}")
        tender = models.Tender(tenant_id=t.id, code=f"RT-{tenant_id}",
                               title="提醒招标", bid_deadline=planned_at)
        db.add(tender)
        db.commit()
        db.refresh(tender)
        m = ms.create_milestone(db, t.id, actor="user:1", milestone_type=mtype,
                                tender_id=tender.id, planned_at=planned_at)
        db.commit()
        return t, tender, m

    def test_create_from_lead_minutes(self, db):
        t = _seed_tenant(db, "r38a")
        tender = models.Tender(tenant_id=t.id, code="R1", title="T",
                               bid_deadline="2026-11-05 09:00")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        m = ms.create_milestone(db, t.id, actor="user:1", milestone_type="submit",
                                tender_id=tender.id, planned_at="2026-11-05 09:00")
        db.commit()

        r = rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                               lead_minutes=1440)
        db.commit()
        assert r.remind_at == "2026-11-04 09:00"
        assert r.lead_minutes == 1440
        assert r.channel == "in_app" and r.status == "pending" and r.sent_at is None
        assert "递交投标文件" in r.message

    def test_create_requires_planned_at_or_explicit_time(self, db):
        t = _seed_tenant(db, "r38b")
        tender = models.Tender(tenant_id=t.id, code="R2", title="T")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        m = ms.create_milestone(db, t.id, actor="user:1", milestone_type="print",
                                tender_id=tender.id)   # planned_at=None
        db.commit()
        with pytest.raises(rs.ReminderValidationError):
            rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id)

        r = rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                               remind_at="2026-11-01 08:00")
        db.commit()
        assert r.remind_at == "2026-11-01 08:00"

    @pytest.mark.parametrize("bad_lead", [-1, "abc"])
    def test_create_rejects_invalid_lead(self, db, bad_lead):
        t = _seed_tenant(db, "r38c")
        tender = models.Tender(tenant_id=t.id, code="R3", title="T")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        m = ms.create_milestone(db, t.id, actor="user:1", milestone_type="print",
                                tender_id=tender.id, planned_at="2026-11-01 08:00")
        db.commit()
        with pytest.raises(rs.ReminderValidationError):
            rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                               lead_minutes=bad_lead)

    def test_create_rejects_cross_tenant_milestone(self, db):
        t1 = _seed_tenant(db, "r38d1")
        t2 = _seed_tenant(db, "r38d2")
        tender = models.Tender(tenant_id=t1.id, code="R4", title="T")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        m = ms.create_milestone(db, t1.id, actor="user:1", milestone_type="print",
                                tender_id=tender.id, planned_at="2026-11-01 08:00")
        db.commit()
        with pytest.raises(ms.MilestoneTenancyError):
            rs.create_reminder(db, t2.id, actor="user:2", milestone_id=m.id)

    def test_scan_is_idempotent_and_only_advances_pending(self, db):
        t = _seed_tenant(db, "r38e")
        tender = models.Tender(tenant_id=t.id, code="R5", title="T")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        m = ms.create_milestone(db, t.id, actor="user:1", milestone_type="upload",
                                tender_id=tender.id, planned_at="2026-11-10 09:00")
        db.commit()
        due = rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                                 remind_at="2026-11-01 08:00")
        future = rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                                    remind_at="2026-12-01 08:00")
        cancelled = rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                                       remind_at="2026-11-01 07:00")
        db.commit()
        rs.cancel_reminder(db, t.id, cancelled.id, actor="user:1")
        db.commit()

        fired = rs.scan_due_reminders(db, t.id, now="2026-11-02 00:00")
        db.commit()
        assert [x["id"] for x in fired] == [due.id]
        assert due.status == "sent" and due.sent_at == "2026-11-02 00:00"
        assert future.status == "pending"
        assert cancelled.status == "cancelled"

        # 幂等：再扫一次不重复发送
        assert rs.scan_due_reminders(db, t.id, now="2026-11-03 00:00") == []

    def test_scan_is_tenant_scoped(self, db):
        t1 = _seed_tenant(db, "r38f1")
        t2 = _seed_tenant(db, "r38f2")
        for t in (t1, t2):
            tender = models.Tender(tenant_id=t.id, code=f"R-{t.id}", title="T")
            db.add(tender)
            db.commit()
            db.refresh(tender)
            m = ms.create_milestone(db, t.id, actor="user:1",
                                    milestone_type="submit", tender_id=tender.id,
                                    planned_at="2026-11-05 09:00")
            db.commit()
            rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                               remind_at="2026-11-01 08:00")
            db.commit()

        fired = rs.scan_due_reminders(db, t1.id, now="2026-11-02 00:00")
        db.commit()
        assert len(fired) == 1
        # t2 的提醒不受影响
        assert len(rs.list_reminders(db, t2.id, status="pending")) == 1

    def test_mark_overdue_only_pending_without_actual(self, db):
        t = _seed_tenant(db, "r38g")
        tender = models.Tender(tenant_id=t.id, code="R6", title="T")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        late = ms.create_milestone(db, t.id, actor="user:1", milestone_type="print",
                                   tender_id=tender.id, planned_at="2026-11-01 08:00")
        done = ms.create_milestone(db, t.id, actor="user:1", milestone_type="finalize",
                                   tender_id=tender.id, planned_at="2026-11-01 08:00")
        future = ms.create_milestone(db, t.id, actor="user:1", milestone_type="submit",
                                     tender_id=tender.id, planned_at="2026-12-01 08:00")
        db.commit()
        ms.complete_milestone(db, t.id, done.id, actor="user:1")
        db.commit()

        assert rs.mark_overdue_milestones(db, t.id, now="2026-11-02 00:00") == 1
        db.commit()
        assert late.status == "missed"
        assert done.status == "done"
        assert future.status == "pending"

        # missed 仍可事后补登（保留迟到事实）
        ms.complete_milestone(db, t.id, late.id, actor="user:1",
                              actual_at="2026-11-02 10:00")
        db.commit()
        assert late.status == "done" and late.actual_at == "2026-11-02 10:00"

    def test_scan_all_tenants_aggregates(self, db):
        for i, code in enumerate(("r38h1", "r38h2")):
            t = _seed_tenant(db, code)
            tender = models.Tender(tenant_id=t.id, code=f"RA-{i}", title="T")
            db.add(tender)
            db.commit()
            db.refresh(tender)
            m = ms.create_milestone(db, t.id, actor="user:1",
                                    milestone_type="submit", tender_id=tender.id,
                                    planned_at="2026-11-01 08:00")
            db.commit()
            rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                               remind_at="2026-11-01 07:00")
            db.commit()

        out = rs.scan_all_tenants(db, now="2026-11-02 00:00")
        assert out["sent"] == 2 and out["missed"] == 2
        assert out["tenants"] >= 2
        assert rs.scan_all_tenants(db, now="2026-11-02 00:00")["sent"] == 0

    def test_cancel_and_dismiss_state_rules(self, db):
        t = _seed_tenant(db, "r38i")
        tender = models.Tender(tenant_id=t.id, code="R7", title="T")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        m = ms.create_milestone(db, t.id, actor="user:1", milestone_type="submit",
                                tender_id=tender.id, planned_at="2026-11-05 09:00")
        db.commit()
        r = rs.create_reminder(db, t.id, actor="user:1", milestone_id=m.id,
                               remind_at="2026-11-01 08:00")
        db.commit()
        rs.scan_due_reminders(db, t.id, now="2026-11-02 00:00")
        db.commit()

        # 已发送 → 不可取消，可忽略
        with pytest.raises(rs.ReminderLifecycleError):
            rs.cancel_reminder(db, t.id, r.id, actor="user:1")
        rs.dismiss_reminder(db, t.id, r.id, actor="user:1")
        db.commit()
        assert r.status == "dismissed"
        with pytest.raises(rs.ReminderLifecycleError):
            rs.dismiss_reminder(db, t.id, r.id, actor="user:1")


class TestReminderApi:

    def _seed(self, client, db, tenant, headers, planned_at="2026-11-05 09:00"):
        tender = _make_tender(db, tenant.id, deadline=planned_at)
        mid = client.post("/api/milestones", headers=headers, json={
            "milestone_type": "submit", "tender_id": tender.id,
            "planned_at": planned_at}).json()["id"]
        return tender, mid

    def test_create_list_and_scan_flow(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, code="r38api",
            perms=("milestone.read", "milestone.write",
                   "reminder.read", "reminder.write"))
        tender, mid = self._seed(client, db, tenant, headers)

        r = client.post("/api/reminders", headers=headers, json={
            "milestone_id": mid, "lead_minutes": 60,
            "created_by": "hacker"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["remind_at"] == "2026-11-05 08:00"
        assert body["status"] == "pending" and body["created_by"] == "admin"
        assert body["milestone_title"]

        lst = client.get("/api/reminders", headers=headers,
                         params={"milestone_id": mid})
        assert lst.status_code == 200 and lst.json()["total"] == 1

        # 手动触发扫描（now 显式晚于提醒时间）→ 幂等发送一次
        sc = client.post("/api/reminders/scan", headers=headers,
                         json={"now": "2026-11-06 00:00"})
        assert sc.status_code == 200, sc.text
        assert sc.json()["sent"] == 1
        assert sc.json()["missed"] >= 1     # submit 计划时间已过且未完成

        sc2 = client.post("/api/reminders/scan", headers=headers,
                          json={"now": "2026-11-06 00:00"})
        assert sc2.json()["sent"] == 0

    def test_reminder_requires_write_permission(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, code="r38ro", perms=("milestone.read", "milestone.write",
                                          "reminder.read"))
        _, mid = self._seed(client, db, tenant, headers)
        assert client.post("/api/reminders", headers=headers,
                           json={"milestone_id": mid}).status_code == 403
        assert client.get("/api/reminders",
                          headers=headers).status_code == 200

    def test_cancel_dismiss_and_cross_tenant(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, code="r38cc",
            perms=("milestone.read", "milestone.write",
                   "reminder.read", "reminder.write"))
        _, mid = self._seed(client, db, tenant, headers)
        rid = client.post("/api/reminders", headers=headers,
                          json={"milestone_id": mid,
                                "lead_minutes": 30}).json()["id"]

        assert client.post(f"/api/reminders/{rid}/cancel", headers=headers,
                           json={}).json()["status"] == "cancelled"
        assert client.post(f"/api/reminders/{rid}/cancel", headers=headers,
                           json={}).status_code == 409

        rid2 = client.post("/api/reminders", headers=headers,
                           json={"milestone_id": mid,
                                 "lead_minutes": 10}).json()["id"]
        assert client.post(f"/api/reminders/{rid2}/dismiss", headers=headers,
                           json={}).json()["status"] == "dismissed"

        # 其它租户主体访问本租户提醒 → 404
        other = tenant_service.create_tenant(db, "r38other", "OTHER")
        tender_other = _make_tender(db, other.id, code="T-O")
        r = client.post("/api/reminders", headers=headers, json={
            "milestone_id": mid, "remind_at": "2026-11-01 00:00",
            "tenant_id": other.id})
        assert r.status_code in (403, 404), r.text
        assert tender_other.id  # 保留引用，避免未使用告警

    def test_invalid_reminder_payloads(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, code="r38bad",
            perms=("milestone.read", "milestone.write",
                   "reminder.read", "reminder.write"))
        _, mid = self._seed(client, db, tenant, headers)
        assert client.post("/api/reminders", headers=headers,
                           json={"milestone_id": mid,
                                 "lead_minutes": -1}).status_code == 400
        assert client.post("/api/reminders", headers=headers,
                           json={}).status_code == 400
        assert client.post("/api/reminders", headers=headers,
                           json={"milestone_id": 999999}).status_code == 404
        assert client.post("/api/reminders/999999/cancel", headers=headers,
                           json={}).status_code == 404
