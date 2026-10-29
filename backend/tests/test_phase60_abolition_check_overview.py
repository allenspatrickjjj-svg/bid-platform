"""Phase 60 — 废标/否决自查项核对状态「招标级」汇总后端测试。

承接 Phase 56（废标条款落库 category=disqualification）、Phase 58（只读红色
自查区块）、Phase 59（人工核对三态闭环）。本期把核对状态汇总到招标列表层：

- 新增只读端点 ``GET /api/tenants/{tid}/tenders/abolition-check-overview``
  （canonical 授权链 + tender.read），零写操作、零审计、零迁移。

红线契约（本文件逐项锁定）：
- **只读**：聚合不改任何行、不触发任何废标/否决判定；汇总仅作人工把关提示。
- **仅 disqualification 计入**：同招标下的资格/技术/商务要求不进统计。
- **无自查项的招标不出现**（不制造「零项=已清」假象）。
- **租户隔离**：只能看到本租户招标；非成员 → 404；未认证 → 401。
- **缺 tender.read → 403**（成员但无权限点，fail-closed）。
- last_checked_at 取该招标非空 checked_at 的最大值；全部置回未核 → None。
- totals 为全局聚合（tenders 数 + 四态计数）。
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
                    Requirement, Role, TenantUser, User)

ALL_PERMS = ("tender.read",)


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


def _make_tender(db, tenant_id, title="P60 汇总测试招标"):
    return tender_service.create_tender(db, tenant_id, title)


def _disq(db, tenant_id, tender_id, name="投标人须具备一级资质"):
    return tender_service.add_requirement(
        db, tenant_id, tender_id, name, category="disqualification",
        requirement_type="must",
        source_ref="招标文件解析自动填充（废标/否决条款自查）")


def _normal(db, tenant_id, tender_id, name="具备信息系统集成资质",
            category="qualification"):
    return tender_service.add_requirement(
        db, tenant_id, tender_id, name, category=category)


def _overview(client, headers, tenant_id):
    return client.get(
        f"/api/tenants/{tenant_id}/tenders/abolition-check-overview",
        headers=headers)


def _stamp(db, requirement, status, checked_at):
    """直写 DB 模拟历史人工核对（聚合只读，时间戳由 Phase 59 写路径负责）。"""
    requirement.check_status = status
    requirement.checked_by = "核对员甲"
    requirement.checked_at = checked_at
    db.commit()
    db.refresh(requirement)


class TestOverviewAggregation:

    def test_empty_when_no_disqualification_rows(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p60e0")
        resp = _overview(client, headers, tenant.id)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["tenders"] == []
        assert body["totals"] == {"tenders": 0, "total": 0, "satisfied": 0,
                                  "unsatisfied": 0, "unchecked": 0}

    def test_tender_without_self_check_items_excluded(self, api_env):
        # 只挂普通要求的招标不列入（不制造「零项=已清」假象）
        client, db, tenant, headers = _setup_actor(api_env, "p60x0")
        t = _make_tender(db, tenant.id, "无自查项招标")
        _normal(db, tenant.id, t.id)
        body = _overview(client, headers, tenant.id).json()
        assert body["tenders"] == []
        assert body["totals"]["tenders"] == 0

    def test_per_tender_counts(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p60c1")
        t = _make_tender(db, tenant.id, "招标甲")
        r1 = _disq(db, tenant.id, t.id, "按时递交")
        r2 = _disq(db, tenant.id, t.id, "未超限价")
        r3 = _disq(db, tenant.id, t.id, "资质有效")
        _stamp(db, r1, "satisfied", "2026-10-28 09:00")
        _stamp(db, r2, "unsatisfied", "2026-10-28 09:05")
        # r3 保持 unchecked
        body = _overview(client, headers, tenant.id).json()
        assert len(body["tenders"]) == 1
        row = body["tenders"][0]
        assert row["tender_id"] == t.id
        assert row["tender_title"] == "招标甲"
        assert (row["total"], row["satisfied"], row["unsatisfied"],
                row["unchecked"]) == (3, 1, 1, 1)

    def test_only_disqualification_counted(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p60d1")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        _stamp(db, r, "satisfied", "2026-10-28 10:00")
        # 同招标下三种普通要求 + 一条被他招标普通项均不计入
        _normal(db, tenant.id, t.id, "资格项", category="qualification")
        _normal(db, tenant.id, t.id, "技术项", category="technical")
        _normal(db, tenant.id, t.id, "商务项", category="business")
        body = _overview(client, headers, tenant.id).json()
        row = body["tenders"][0]
        assert row["total"] == 1 and row["satisfied"] == 1

    def test_last_checked_at_takes_max(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p60t1")
        t = _make_tender(db, tenant.id)
        r1 = _disq(db, tenant.id, t.id, "较早核对")
        r2 = _disq(db, tenant.id, t.id, "较晚核对")
        r3 = _disq(db, tenant.id, t.id, "尚未核对")
        _stamp(db, r1, "satisfied", "2026-10-28 09:15")
        _stamp(db, r2, "unsatisfied", "2026-10-29 14:30")
        body = _overview(client, headers, tenant.id).json()
        # 字典序即时序（服务端定长 "%Y-%m-%d %H:%M"），取最大
        assert body["tenders"][0]["last_checked_at"] == "2026-10-29 14:30"

    def test_last_checked_at_none_after_all_reset(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p60t2")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        _stamp(db, r, "satisfied", "2026-10-28 09:15")
        _stamp(db, r, "unchecked", None)  # 置回未核 → 清空人/时
        body = _overview(client, headers, tenant.id).json()
        row = body["tenders"][0]
        assert row["last_checked_at"] is None
        assert row["unchecked"] == 1

    def test_totals_aggregate_across_tenders(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p60g1")
        ta = _make_tender(db, tenant.id, "招标甲")
        tb = _make_tender(db, tenant.id, "招标乙")
        ra = _disq(db, tenant.id, ta.id)
        rb1 = _disq(db, tenant.id, tb.id, "乙项一")
        rb2 = _disq(db, tenant.id, tb.id, "乙项二")
        _stamp(db, ra, "satisfied", "2026-10-28 08:00")
        _stamp(db, rb1, "unsatisfied", "2026-10-28 08:10")
        # rb2 未核
        body = _overview(client, headers, tenant.id).json()
        assert [x["tender_id"] for x in body["tenders"]] == [ta.id, tb.id]
        assert body["totals"] == {"tenders": 2, "total": 3, "satisfied": 1,
                                  "unsatisfied": 1, "unchecked": 1}

    def test_overview_is_read_only(self, api_env):
        # 只读聚合：调用前后 disqualification 行三列零改动
        client, db, tenant, headers = _setup_actor(api_env, "p60ro")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        _stamp(db, r, "satisfied", "2026-10-28 09:15")
        before = (r.check_status, r.checked_by, r.checked_at)
        _overview(client, headers, tenant.id)
        db.refresh(r)
        assert (r.check_status, r.checked_by, r.checked_at) == before


class TestOverviewSecurity:

    def test_cross_tenant_404(self, api_env):
        client, db, t_a, _h_a = _setup_actor(api_env, "p60ca")
        ta = _make_tender(db, t_a.id, "A 租户招标")
        _disq(db, t_a.id, ta.id)
        _c2, _db2, t_b, h_b = _setup_actor(api_env, "p60cb")
        # B 租户成员请求 A 租户汇总 → 非成员 404（不暴露存在性）
        resp = _overview(client, h_b, t_a.id)
        assert resp.status_code == 404

    def test_tenant_isolation_in_results(self, api_env):
        client, db, t_a, h_a = _setup_actor(api_env, "p60ia")
        _c2, db2, t_b, h_b = _setup_actor(api_env, "p60ib")
        ta = _make_tender(db, t_a.id, "A 招标")
        tb = _make_tender(db2, t_b.id, "B 招标")
        _disq(db, t_a.id, ta.id)
        _disq(db2, t_b.id, tb.id)
        body_a = _overview(client, h_a, t_a.id).json()
        body_b = _overview(client, h_b, t_b.id).json()
        assert [x["tender_id"] for x in body_a["tenders"]] == [ta.id]
        assert [x["tender_id"] for x in body_b["tenders"]] == [tb.id]

    def test_missing_tender_read_permission_403(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p60p0", perms=())
        t = _make_tender(db, tenant.id)
        _disq(db, tenant.id, t.id)
        resp = _overview(client, headers, tenant.id)
        assert resp.status_code == 403

    def test_unauthenticated_401(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p60a1")
        resp = client.get(
            f"/api/tenants/{tenant.id}/tenders/abolition-check-overview")
        assert resp.status_code == 401
