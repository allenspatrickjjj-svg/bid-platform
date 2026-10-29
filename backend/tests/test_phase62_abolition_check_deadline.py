"""Phase 62 — 投标截止倒计时 × 自查核对临期风险投影 后端测试。

承接 Phase 60（abolition_check_overview 只读汇总）+ Phase 61（前端筛选排序）。
本期在 Phase 60 overview 上做 **additive** 扩展：每招标附
``bid_deadline`` / ``days_left`` / ``pressure`` 倒计时投影。

红线契约（本文件逐项锁定）：
- **只读**：投影不改任何行、不触发任何提醒/推送/废标判定。
- **存量字段与 totals 不变**：Phase 60 契约（toMatchObject 面）零破坏。
- days_left 为日历日差（截止日 − 注入的 now；负数=已过），None=无截止/不可解析。
- pressure 档位：overdue <0 / critical 0–3 / soon 4–7 / normal >7 / none。
- 仅 disqualification 自查项所在招标列入；无自查项不出现。
- 跨租户隔离：B 租户看不到 A 租户的倒计时投影。
- 端点响应含新字段（HTTP 面）。
"""
from __future__ import annotations

import datetime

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
                    Requirement, Role, TenantUser, User)

ALL_PERMS = ("tender.read",)

# 固定「现在」：所有 days_left/pressure 断言以此锚定，保证确定性
NOW = datetime.datetime(2026, 11, 10, 12, 0)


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
    # 每个 actor 独立登录用户（不复用种子 admin）：保证「非成员」场景真实——
    # 若多 actor 复用同一用户，该用户会同时是多租户成员，成员校验恒通过。
    user = User(username=f"{code}#admin", name=f"{code} 观察员",
                role="member", password_hash=hash_password("pw"))
    db.add(user)
    db.commit()
    db.refresh(user)
    auth = client.post("/api/auth/login",
                       json={"username": f"{code}#admin",
                             "password": "pw"}).json()
    tenant = tenant_service.create_tenant(db, code, code.upper())
    principal = TenantUser(tenant_id=tenant.id, username=f"{code}#u",
                           name="汇总观察员", status="active",
                           password_hash=hash_password("pw"))
    db.add(principal)
    db.commit()
    db.refresh(principal)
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


def _make_tender(db, tenant_id, title="P62 倒计时测试招标", deadline=""):
    return tender_service.create_tender(db, tenant_id, title,
                                        bid_deadline=deadline)


def _disq(db, tenant_id, tender_id, name="投标人须具备一级资质"):
    return tender_service.add_requirement(
        db, tenant_id, tender_id, name, category="disqualification",
        requirement_type="must",
        source_ref="招标文件解析自动填充（废标/否决条款自查）")


def _stamp(db, requirement, status, checked_at):
    """直写 DB 模拟历史人工核对（聚合只读，时间戳由 Phase 59 写路径负责）。"""
    requirement.check_status = status
    requirement.checked_by = "核对员甲"
    requirement.checked_at = checked_at
    db.commit()
    db.refresh(requirement)


def _overview(client, headers, tenant_id):
    return client.get(
        f"/api/tenants/{tenant_id}/tenders/abolition-check-overview",
        headers=headers)


def _row_by_title(body, title):
    return next(r for r in body["tenders"] if r["tender_title"] == title)


class TestDeadlineProjection:
    """倒计时投影的 additive 字段与压力档边界。"""

    def test_pressure_boundaries_with_injected_now(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p62b1")
        cases = [
            ("已过1天", "2026-11-09", -1, "overdue"),
            ("今天截止", "2026-11-10", 0, "critical"),
            ("3天后", "2026-11-13", 3, "critical"),
            ("4天后", "2026-11-14", 4, "soon"),
            ("7天后", "2026-11-17", 7, "soon"),
            ("8天后", "2026-11-18", 8, "normal"),
        ]
        for i, (label, deadline, exp_days, exp_pressure) in enumerate(cases):
            t = _make_tender(db, tenant.id, f"招标-{label}", deadline)
            _disq(db, tenant.id, t.id, label)
            body = tender_service.abolition_check_overview(
                db, tenant.id, now=NOW)
            row = _row_by_title(body, f"招标-{label}")
            assert row["days_left"] == exp_days, label
            assert row["pressure"] == exp_pressure, label

    def test_datetime_string_and_date_only_both_parse(self, api_env):
        # 'YYYY-MM-DD HH:mm' 与日期-only 均取前 10 字符归一（与 home.py 同口径）
        client, db, tenant, headers = _setup_actor(api_env, "p62f1")
        t1 = _make_tender(db, tenant.id, "带时刻", "2026-11-13 09:30")
        t2 = _make_tender(db, tenant.id, "仅日期", "2026-11-13")
        _disq(db, tenant.id, t1.id)
        _disq(db, tenant.id, t2.id)
        body = tender_service.abolition_check_overview(db, tenant.id, now=NOW)
        r1 = _row_by_title(body, "带时刻")
        r2 = _row_by_title(body, "仅日期")
        assert r1["bid_deadline"] == "2026-11-13 09:30"   # 原文回显
        assert r1["days_left"] == 3 and r1["pressure"] == "critical"
        assert r2["bid_deadline"] == "2026-11-13"
        assert r2["days_left"] == 3 and r2["pressure"] == "critical"

    def test_invalid_deadline_string_fails_closed_to_none(self, api_env):
        # 非法文本（如自由输入的「下周三」）→ None/none，不猜、不抛错
        client, db, tenant, headers = _setup_actor(api_env, "p62i1")
        t = _make_tender(db, tenant.id, "坏截止", "下周三")
        _disq(db, tenant.id, t.id)
        body = tender_service.abolition_check_overview(db, tenant.id, now=NOW)
        row = _row_by_title(body, "坏截止")
        assert row["days_left"] is None
        assert row["pressure"] == "none"

    def test_blank_and_missing_deadline_is_none(self, api_env):
        # 空白串与 None 同口径：无截止 → days_left None / pressure none
        client, db, tenant, headers = _setup_actor(api_env, "p62n1")
        t1 = _make_tender(db, tenant.id, "空白截止", "   ")
        t2 = _make_tender(db, tenant.id, "无截止", "")
        _disq(db, tenant.id, t1.id)
        _disq(db, tenant.id, t2.id)
        body = tender_service.abolition_check_overview(db, tenant.id, now=NOW)
        for title in ("空白截止", "无截止"):
            row = _row_by_title(body, title)
            assert row["days_left"] is None, title
            assert row["pressure"] == "none", title
            assert row["bid_deadline"] is None, title

    def test_now_injection_is_deterministic(self, api_env):
        # 同一 now → 字节级相同；换 now → days_left 随日历平移
        client, db, tenant, headers = _setup_actor(api_env, "p62d1")
        t = _make_tender(db, tenant.id, "确定性", "2026-11-13 09:30")
        _disq(db, tenant.id, t.id)
        a = tender_service.abolition_check_overview(db, tenant.id, now=NOW)
        b = tender_service.abolition_check_overview(db, tenant.id, now=NOW)
        assert a == b
        later = NOW + datetime.timedelta(days=5)
        c = tender_service.abolition_check_overview(db, tenant.id, now=later)
        row = _row_by_title(c, "确定性")
        assert row["days_left"] == 3 - 5
        assert row["pressure"] == "overdue"

    def test_pressure_helper_units(self):
        # 纯函数档位表（None 兜底 none）
        assert tender_service._deadline_pressure(None) == "none"
        assert tender_service._deadline_pressure(-100) == "overdue"
        assert tender_service._deadline_pressure(-1) == "overdue"
        assert tender_service._deadline_pressure(0) == "critical"
        assert tender_service._deadline_pressure(3) == "critical"
        assert tender_service._deadline_pressure(4) == "soon"
        assert tender_service._deadline_pressure(7) == "soon"
        assert tender_service._deadline_pressure(8) == "normal"
        assert tender_service._deadline_pressure(365) == "normal"

    def test_existing_phase60_fields_and_totals_unchanged(self, api_env):
        # additive 契约：存量字段键集合与 totals 键集合与 Phase 60 完全一致
        client, db, tenant, headers = _setup_actor(api_env, "p62c1")
        t = _make_tender(db, tenant.id, "存量契约", "2026-11-13 09:30")
        r1 = _disq(db, tenant.id, t.id, "按时递交")
        r2 = _disq(db, tenant.id, t.id, "未超限价")
        _stamp(db, r1, "satisfied", "2026-11-10 08:00")
        # r2 未核
        body = tender_service.abolition_check_overview(db, tenant.id, now=NOW)
        row = body["tenders"][0]
        assert {"tender_id", "tender_title", "total", "satisfied",
                "unsatisfied", "unchecked", "last_checked_at",
                "bid_deadline", "days_left", "pressure"} <= set(row)
        assert (row["total"], row["satisfied"], row["unsatisfied"],
                row["unchecked"]) == (2, 1, 0, 1)
        assert row["last_checked_at"] == "2026-11-10 08:00"
        assert body["totals"] == {"tenders": 1, "total": 2, "satisfied": 1,
                                  "unsatisfied": 0, "unchecked": 1}

    def test_tender_without_self_check_items_still_excluded(self, api_env):
        # 有截止但无自查项的招标不列入（不制造「零项=已清」假象）
        client, db, tenant, headers = _setup_actor(api_env, "p62x0")
        _make_tender(db, tenant.id, "无自查项", "2026-11-13 09:30")
        body = tender_service.abolition_check_overview(db, tenant.id, now=NOW)
        assert body["tenders"] == []

    def test_projection_is_read_only(self, api_env):
        # 投影只读：调用前后 Tender.bid_deadline 与自查行三列零改动
        client, db, tenant, headers = _setup_actor(api_env, "p62ro")
        t = _make_tender(db, tenant.id, "只读", "2026-11-13 09:30")
        r = _disq(db, tenant.id, t.id)
        _stamp(db, r, "satisfied", "2026-11-10 08:00")
        before_row = (r.check_status, r.checked_by, r.checked_at)
        before_deadline = t.bid_deadline
        tender_service.abolition_check_overview(db, tenant.id, now=NOW)
        db.refresh(r)
        db.refresh(t)
        assert (r.check_status, r.checked_by, r.checked_at) == before_row
        assert t.bid_deadline == before_deadline


class TestDeadlineProjectionSecurity:

    def test_endpoint_response_contains_deadline_fields(self, api_env):
        # HTTP 面：additive 字段出现在端点响应里（无需 now 注入，走真实时钟）
        client, db, tenant, headers = _setup_actor(api_env, "p62e1")
        t = _make_tender(db, tenant.id, "端点面", "2030-01-01 09:00")
        _disq(db, tenant.id, t.id)
        resp = _overview(client, headers, tenant.id)
        assert resp.status_code == 200, resp.text
        row = resp.json()["tenders"][0]
        assert row["bid_deadline"] == "2030-01-01 09:00"
        assert isinstance(row["days_left"], int) and row["days_left"] > 0
        assert row["pressure"] == "normal"

    def test_cross_tenant_projection_isolated(self, api_env):
        # B 租户的临期倒计时投影不泄漏进 A 租户 overview
        client, db, t_a, h_a = _setup_actor(api_env, "p62ca")
        ta = _make_tender(db, t_a.id, "A 临期招标", "2026-11-12 09:00")
        _disq(db, t_a.id, ta.id)
        _c2, db2, t_b, h_b = _setup_actor(api_env, "p62cb")
        tb = _make_tender(db2, t_b.id, "B 临期招标", "2026-11-12 09:00")
        _disq(db2, t_b.id, tb.id)
        body_a = tender_service.abolition_check_overview(db, t_a.id, now=NOW)
        assert [r["tender_title"] for r in body_a["tenders"]] == ["A 临期招标"]
        body_b = tender_service.abolition_check_overview(db2, t_b.id, now=NOW)
        assert [r["tender_title"] for r in body_b["tenders"]] == ["B 临期招标"]
        assert body_a["tenders"][0]["days_left"] == 2
        assert body_b["tenders"][0]["days_left"] == 2
