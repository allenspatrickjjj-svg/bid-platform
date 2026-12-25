"""REPAIR-32 — 并发建项的 409 契约（数据库唯一索引为最终防线）。

并发压测见 `.tmp/repair32/conc.py`（真实 PG + 真实 HTTP，12/12 PASS）。
本文件覆盖可重复的确定性路径：重复编号必须抛领域异常并映射 409，
而不是把 IntegrityError 冒泡成 500。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import enterprise
import main as app_main
import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (BizProject, LegacyUserMembership, Membership, Organization,
                    Role, TenantUser, User)


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    # 生产由迁移 144027 建唯一索引；SQLite create_all 不建索引，测试里显式补齐，
    # 否则测的是"没有数据库防线"的假场景。
    from sqlalchemy import text
    with tmp_engine.begin() as conn:
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_biz_projects_tenant_code "
                          "ON biz_projects (tenant_id, code)"))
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


def _hdr(c, tenant_id=1):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Tenant-ID": str(tenant_id)}


def test_duplicate_code_returns_409_not_500(env):
    c, db = env
    h = _hdr(c)
    r1 = c.post("/api/tenants/1/projects", headers=h,
                json={"name": "并发项目A", "code": "R32-DUP"})
    assert r1.status_code == 200, r1.text

    r2 = c.post("/api/tenants/1/projects", headers=h,
                json={"name": "并发项目B", "code": "R32-DUP"})
    assert r2.status_code == 409, f"重复编号应 409，实际 {r2.status_code}: {r2.text}"
    assert "R32-DUP" in r2.text
    assert r2.headers.get("x-error-code") == "DUPLICATE_PROJECT_CODE"

    assert db.query(BizProject).filter_by(code="R32-DUP").count() == 1


def test_service_raises_domain_error_on_duplicate(env):
    c, db = env
    enterprise.create_biz_project(db, 1, name="A", code="R32-SVC")
    with pytest.raises(enterprise.DuplicateProjectCode):
        enterprise.create_biz_project(db, 1, name="B", code="R32-SVC")
    # 失败后会话可用（已 rollback），不会污染后续写入
    p = enterprise.create_biz_project(db, 1, name="C", code="R32-SVC-2")
    assert p.id


def test_same_code_allowed_across_tenants(env):
    """唯一性契约是 (tenant_id, code)：跨租户同编号互不影响。"""
    c, db = env
    import tenant as tenant_service
    t2 = tenant_service.create_tenant(db, "r32t2", "租户2")
    admin = db.query(User).filter(User.username == "admin").first()
    tu = TenantUser(tenant_id=t2.id, username="u2", name="u",
                    password_hash=hash_password("pw"), status="active")
    db.add(tu); db.commit(); db.refresh(tu)
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=t2.id,
                                role_code="member", tenant_user_id=tu.id))
    org = Organization(tenant_id=t2.id, code="o2", name="o")
    db.add(org); db.commit(); db.refresh(org)
    role = Role(tenant_id=t2.id, code="r2", name="r", is_system=False)
    db.add(role); db.commit(); db.refresh(role)
    for p in ("project.write", "project.read"):
        rbac_service.assign_permission_to_role(db, role.id, p)
    db.add(Membership(tenant_id=t2.id, organization_id=org.id,
                      user_id=tu.id, role_code=role.code))
    db.commit()

    assert c.post("/api/tenants/1/projects", headers=_hdr(c),
                  json={"name": "P1", "code": "R32-XTEN"}).status_code == 200
    assert c.post("/api/tenants/2/projects", headers=_hdr(c, t2.id),
                  json={"name": "P2", "code": "R32-XTEN"}).status_code == 200
    assert db.query(BizProject).filter_by(code="R32-XTEN").count() == 2


def test_blank_code_normalized_to_null(env):
    """144027 唯一索引契约：空/空白编号落 NULL，可并存多个未编号项目。

    回归：E2E（clarification-letter.spec.ts）同一租户连续建两个未填 code 的项目，
    若空串被原样落库，第二个会被 (tenant_id, code) 唯一索引判重复（409/500）。
    """
    c, db = env
    h = _hdr(c)
    r1 = c.post("/api/tenants/1/projects", headers=h, json={"name": "未编号项目A"})
    assert r1.status_code == 200, r1.text
    r2 = c.post("/api/tenants/1/projects", headers=h,
                json={"name": "未编号项目B", "code": "   "})
    assert r2.status_code == 200, r2.text
    rows = db.query(BizProject).filter(
        BizProject.name.in_(["未编号项目A", "未编号项目B"])).all()
    assert len(rows) == 2
    assert all(r.code is None for r in rows), [r.code for r in rows]
