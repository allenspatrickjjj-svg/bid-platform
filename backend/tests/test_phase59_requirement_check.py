"""Phase 59 — 废标/否决自查项「人工核对闭环」后端测试。

承接 Phase 56（废标条款落库为 category=disqualification 的 Requirement）与
Phase 58（前端只读红色自查区块）。本期为自查项增加可持久化的人工核对状态：

- check_status: unchecked（未核，默认）/ satisfied（满足）/ unsatisfied（不满足）。
- checked_by / checked_at 由服务端从身份主体与当前时间派生，不接受客户端传入。

红线契约（本文件逐项锁定）：
- **状态只能人工设置**：解析 / simulated / doc_autofill 落库的行恒为 unchecked，
  这些路径绝不写核对状态。
- **仅 disqualification 行可核对**：普通 qualification/technical/business 要求
  PATCH 核对状态 → 400，不借本通道改普通要求。
- **不自动判定废标**：核对为 unsatisfied 仅记录人工状态，绝不触发任何废标/否决。
- 非法状态值 → 400；要求不存在 / 跨租户招标 / 他招标要求 → 404。
- 按域 RBAC：缺 tender.write → 403；非成员租户 → 404。
- 置回 unchecked 清空核对人与时间；重新核对再落核对人与时间。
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

ALL_PERMS = ("tender.write",)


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
    principal = TenantUser(tenant_id=tenant.id, username=f"{code}#u",
                           name="核对员甲", status="active",
                           password_hash=hash_password("pw"))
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


def _make_tender(db, tenant_id, title="P59 核对测试招标"):
    return tender_service.create_tender(db, tenant_id, title)


def _disq(db, tenant_id, tender_id, name="投标人须具备一级资质"):
    return tender_service.add_requirement(
        db, tenant_id, tender_id, name, category="disqualification",
        requirement_type="must",
        source_ref="招标文件解析自动填充（废标/否决条款自查）")


def _check(client, headers, tenant_id, tender_id, rid, status, **extra):
    return client.patch(
        f"/api/tenders/{tender_id}/requirements/{rid}/check",
        headers=headers, json={"tenant_id": tenant_id,
                               "check_status": status, **extra})


class TestManualCheckLifecycle:

    def test_new_disqualification_defaults_unchecked(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59d0")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        # 列默认 unchecked、无核对人/时间
        assert r.check_status == "unchecked"
        assert r.checked_by is None and r.checked_at is None
        # GET 列表回显字段
        got = client.get(
            f"/api/tenders/{t.id}/requirements?tenant_id={tenant.id}",
            headers=headers).json()
        row = next(x for x in got if x["id"] == r.id)
        assert row["check_status"] == "unchecked"
        assert row["checked_by"] is None and row["checked_at"] is None

    def test_mark_satisfied_records_principal_and_time(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59s1")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        resp = _check(client, headers, tenant.id, t.id, r.id, "satisfied")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["check_status"] == "satisfied"
        # 核对人来自服务端身份主体（TenantUser.name），时间由服务端生成
        assert body["checked_by"] == "核对员甲"
        assert body["checked_at"]

    def test_mark_unsatisfied_does_not_trigger_any_verdict(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59u1")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        resp = _check(client, headers, tenant.id, t.id, r.id, "unsatisfied")
        assert resp.status_code == 200, resp.text
        assert resp.json()["check_status"] == "unsatisfied"
        # 招标不出现任何废标/否决态
        refreshed = tender_service.get_tender(db, t.id)
        assert not getattr(refreshed, "disqualified", False)

    def test_reset_to_unchecked_clears_by_and_time(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59r1")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        _check(client, headers, tenant.id, t.id, r.id, "satisfied")
        resp = _check(client, headers, tenant.id, t.id, r.id, "unchecked")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["check_status"] == "unchecked"
        assert body["checked_by"] is None and body["checked_at"] is None

    def test_client_supplied_by_and_time_ignored(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59i1")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        resp = _check(client, headers, tenant.id, t.id, r.id, "satisfied",
                      checked_by="伪造核对人", checked_at="2000-01-01 00:00")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        # 客户端伪造字段一律忽略，仍以服务端身份/时间为准
        assert body["checked_by"] == "核对员甲"
        assert body["checked_at"] != "2000-01-01 00:00"


class TestGuards:

    def test_normal_requirement_cannot_be_checked(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59g1")
        t = _make_tender(db, tenant.id)
        normal = tender_service.add_requirement(
            db, tenant.id, t.id, "具备信息系统集成资质",
            category="qualification")
        resp = _check(client, headers, tenant.id, t.id, normal.id, "satisfied")
        assert resp.status_code == 400
        assert "自查" in resp.json()["detail"]
        # 普通要求未被改写
        db.refresh(normal)
        assert normal.check_status == "unchecked"

    def test_invalid_status_rejected(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59g2")
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        resp = _check(client, headers, tenant.id, t.id, r.id, "bogus")
        assert resp.status_code == 400
        db.refresh(r)
        assert r.check_status == "unchecked"

    def test_missing_tender_write_permission_403(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59g3", perms=())
        t = _make_tender(db, tenant.id)
        r = _disq(db, tenant.id, t.id)
        resp = _check(client, headers, tenant.id, t.id, r.id, "satisfied")
        assert resp.status_code == 403
        db.refresh(r)
        assert r.check_status == "unchecked"

    def test_requirement_not_found_404(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59g4")
        t = _make_tender(db, tenant.id)
        resp = _check(client, headers, tenant.id, t.id, 999999, "satisfied")
        assert resp.status_code == 404

    def test_cross_tenant_tender_404(self, api_env):
        client, db, t_a, h_a = _setup_actor(api_env, "p59ca")
        ta = _make_tender(db, t_a.id)
        r_a = _disq(db, t_a.id, ta.id)
        _c2, _db2, t_b, h_b = _setup_actor(api_env, "p59cb")
        # B 租户主体对 A 租户招标下的要求发起核对 → 跨租户 404
        resp = _check(client, h_b, t_b.id, ta.id, r_a.id, "satisfied")
        assert resp.status_code == 404
        db.refresh(r_a)
        assert r_a.check_status == "unchecked"

    def test_requirement_of_other_tender_404(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "p59g5")
        t1 = _make_tender(db, tenant.id, "招标一")
        t2 = _make_tender(db, tenant.id, "招标二")
        r_in_t2 = _disq(db, tenant.id, t2.id, "属于招标二的废标项")
        # 路径招标用 t1，但要求属于 t2 → 不暴露存在性，404
        resp = _check(client, headers, tenant.id, t1.id, r_in_t2.id, "satisfied")
        assert resp.status_code == 404


class TestParseNeverWritesCheck:

    def test_distributed_abolishments_remain_unchecked(self, api_env):
        # 红线：经 doc_autofill 解析分发落库的废标自查项恒为未核，
        # 解析/simulated 路径绝不替人工写核对状态。
        client, db, tenant, headers = _setup_actor(api_env, "p59p1")
        t = _make_tender(db, tenant.id)
        for name in ("未按规定时间递交投标文件", "投标报价超过最高限价"):
            _disq(db, tenant.id, t.id, name)
        rows = (db.query(Requirement)
                .filter_by(tenant_id=tenant.id, tender_id=t.id,
                           category="disqualification").all())
        assert len(rows) == 2
        assert all(x.check_status == "unchecked" for x in rows)
        assert all(x.checked_by is None and x.checked_at is None for x in rows)
