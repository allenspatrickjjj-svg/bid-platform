"""BP-SEC-FIX-07 — tenant-path 跨租户读取防护回归。

根因：`/api/tenants/{tenant_id}/...` 系列读端点把路径里的 tenant_id 直接
交给查询层，未校验"认证主体是否属于该租户"。认证（PROTECTED）只能证明
"是某个合法用户"，不能证明"属于这个租户"。

本文件覆盖：
- jobs：GET /api/tenants/{tid}/jobs
- traces：GET /api/tenants/{tid}/traces、/traces/summary、/ai/metrics、/ai/alerts、/audits

断言要求（与 POLICY-12 一致）：
1. 跨租户必须 403/404，不得 200；
2. 响应体不得泄露受害者租户任何标识或数据片段；
3. 同租户合法请求必须保持原有行为（不得用"全部拒绝"伪装成修复）。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import LegacyUserMembership, User

PWD = "123456"

TENANT_PATH_GETS = [
    "/api/tenants/{tid}/jobs",
    "/api/tenants/{tid}/traces",
    "/api/tenants/{tid}/traces/summary",
    "/api/tenants/{tid}/ai/metrics",
    "/api/tenants/{tid}/ai/alerts",
    "/api/tenants/{tid}/audits",
]


@pytest.fixture()
def world():
    """两个互不相干的租户 + 各自成员用户。"""
    eng = create_engine("sqlite:///:memory:",
                        connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()

    def _user(name):
        u = User(username=name, name=name, role="member",
                 password_hash=hash_password(PWD))
        db.add(u); db.flush()
        return u

    def _tenant(code, user):
        t = tenant_service.create_tenant(db, code, f"T{code}")
        tenant_service.create_organization(db, t.id, f"o-{code}", "d")
        tu = tenant_service.create_tenant_user(db, t.id, f"u-{code}", "pw", name=f"u{code}")
        db.add(LegacyUserMembership(user_id=user.id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=tu.id))
        db.commit()
        return t

    ua = _user("alpha")
    ub = _user("bravo")
    ta = _tenant("ta", ua)
    tb = _tenant("tb", ub)

    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    try:
        yield c, db, {"A": (ua, ta), "B": (ub, tb)}
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)
        db.close(); eng.dispose()


def _login(c, username):
    r = c.post("/api/auth/login", json={"username": username, "password": PWD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.mark.parametrize("path", TENANT_PATH_GETS)
def test_cross_tenant_read_rejected(world, path):
    """A 用户用 B 的 tenant_id 请求：必须拒绝且不泄露 B 的数据。"""
    c, db, ids = world
    ua, ta = ids["A"]
    _, tb = ids["B"]
    auth = _login(c, "alpha")

    r = c.get(path.format(tid=tb.id), headers=auth)
    assert r.status_code in (403, 404), f"{path} 跨租户未被拒绝: {r.status_code} {r.text[:200]}"

    body = r.text
    assert str(tb.id) not in body
    assert "tb" not in body.replace("ta", "")  # 不出现受害者租户 code


@pytest.mark.parametrize("path", TENANT_PATH_GETS)
def test_same_tenant_read_still_allowed(world, path):
    """同租户合法读取必须保持可用，避免"全部拒绝"式假修复。"""
    c, db, ids = world
    ua, ta = ids["A"]
    auth = _login(c, "alpha")

    r = c.get(path.format(tid=ta.id), headers=auth)
    assert r.status_code == 200, f"{path} 同租户被误拒: {r.status_code} {r.text[:200]}"


def test_cross_tenant_read_does_not_write(world):
    """拒绝路径必须零写入。"""
    c, db, ids = world
    ua, ta = ids["A"]
    ub, tb = ids["B"]
    auth = _login(c, "alpha")

    from models import AIJob as JobModel
    before = db.query(JobModel).count()
    for path in TENANT_PATH_GETS:
        c.get(path.format(tid=tb.id), headers=auth)
    db.expire_all()
    assert db.query(JobModel).count() == before
