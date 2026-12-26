"""REPAIR-47A-10 — 模板跨页合并决策的 template_id 必须被校验。

## 复现的缺陷

路由 ``POST /api/templates/{template_id}/continuations/{merge_id}/decide``
（``routers/template_library_api.py:101``）把 ``template_id`` 收进签名后
**从未使用**，直接调 ``lib.decide_continuation(db, tenant_id, merge_id, ...)``，
而该服务只按 ``(id, tenant_id)`` 定位 ``doc_template_merges``。

于是路径与本体的归属可以对不上：``doc_template_merges.template_id``
明明有列，却没人核对。``POST /api/templates/999/continuations/{属于模板A的 merge}/decide``
会 200 并真的把模板 A 的跨页表格合并掉 —— 路径声明的是模板 999。

## 判定

同租户，且合并动作本身由 merge 记录派生（prev/next section 来自该 merge），
所以**不产生跨租户或跨方案的数据污染**，属路径契约违约（P3）：
调用方（前端按模板页发起）会以为自己在操作模板 X。修复为校验后返回 404，
与 ``_assert_section_in_solution`` 同一语义（不泄露他模板 merge 的存在性）。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (
    DocTemplate, DocTemplateMerge, DocTemplateSection, LegacyUserMembership,
    Membership, Organization, Role, TenantUser, User,
)
import main as app_main

PERMS = ("project.read", "project.write")


@pytest.fixture()
def fresh(monkeypatch):
    # 引擎变量名必须是 tmp_engine：tests/test_test_isolation.py 静态扫描
    # 禁止把 create_all 绑到名为 engine 的变量（那是"绑真实开发库"的历史事故写法）。
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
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


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _hdr(auth, tenant_id):
    return {**auth, "X-Tenant-ID": str(tenant_id)}


def _tenant(db, code):
    import tenant as tenant_service
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _principal(db, tenant_id, username):
    row = TenantUser(tenant_id=tenant_id, username=username, name=username,
                     password_hash=hash_password("pw"), status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _join(db, tenant_id, principal, codes=PERMS):
    admin = db.query(User).filter(User.username == "admin").first()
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
    org = Organization(tenant_id=tenant_id,
                       code=f"org-{tenant_id}-{principal.id}", name="org")
    db.add(org)
    db.commit()
    db.refresh(org)
    role_code = f"tpl-ops-{principal.id}"
    role = Role(tenant_id=tenant_id, code=role_code, name=role_code, is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in codes:
        rbac_service.assign_permission_to_role(db, role.id, code)
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=principal.id, role_code=role_code))
    db.commit()


def _setup(client, db):
    auth = _login(client)
    t = _tenant(db, "t-tpl")
    p = _principal(db, t.id, "principal-tpl")
    _join(db, t.id, p)
    return auth, t


def _template(db, tenant_id, name, sha):
    tpl = DocTemplate(tenant_id=tenant_id, name=name, kind="technical", sha256=sha)
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


def _section(db, tenant_id, template_id, title, matrix):
    sec = DocTemplateSection(tenant_id=tenant_id, template_id=template_id,
                             title=title, order_no=0, kind="table",
                             meta_json=json.dumps({"matrix": matrix, "page": 1}))
    db.add(sec)
    db.commit()
    db.refresh(sec)
    return sec


def _merge(db, tenant_id, template_id, prev_id, next_id):
    m = DocTemplateMerge(tenant_id=tenant_id, template_id=template_id,
                         prev_section_id=prev_id, next_section_id=next_id,
                         status="pending", mode="possible")
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def _build_pair(db, tenant_id, name, sha):
    tpl = _template(db, tenant_id, name, sha)
    p = _section(db, tenant_id, tpl.id, "上页表", [["列A", "列B"], ["1", "2"]])
    n = _section(db, tenant_id, tpl.id, "下页表", [["列A", "列B"], ["3", "4"]])
    m = _merge(db, tenant_id, tpl.id, p.id, n.id)
    return tpl, m


def test_decide_rejects_merge_of_another_template(fresh):
    """路径 template_id 与 merge 所属模板不一致 → 404，且 merge 仍是 pending。"""
    c, db = fresh
    auth, tenant = _setup(c, db)
    tpl_a, merge_a = _build_pair(db, tenant.id, "模板A", "sha-a")
    tpl_b = _template(db, tenant.id, "模板B", "sha-b")

    r = c.post(f"/api/templates/{tpl_b.id}/continuations/{merge_a.id}/decide",
               json={"action": "merge", "note": "错模板"},
               headers=_hdr(auth, tenant.id))

    db.expire_all()
    row = db.query(DocTemplateMerge).filter(DocTemplateMerge.id == merge_a.id).first()
    assert r.status_code == 404, (
        f"路径模板 {tpl_b.id} 却决策了模板 {tpl_a.id} 的 merge：{r.status_code} {r.text}")
    assert row.status == "pending", "错模板请求仍改变了 merge 状态"
    assert row.decided_by is None


def test_decide_same_template_still_ok(fresh):
    """防过度收紧：路径模板与 merge 一致时照旧 200 并落库。"""
    c, db = fresh
    auth, tenant = _setup(c, db)
    tpl_a, merge_a = _build_pair(db, tenant.id, "模板A2", "sha-a2")

    r = c.post(f"/api/templates/{tpl_a.id}/continuations/{merge_a.id}/decide",
               json={"action": "keep", "note": "保持分开"},
               headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text

    db.expire_all()
    row = db.query(DocTemplateMerge).filter(DocTemplateMerge.id == merge_a.id).first()
    assert row.status == "kept"
    assert row.decided_by


def test_decide_cross_tenant_merge_not_found(fresh):
    """跨租户的 merge 一律 404（既有语义不得放宽）。"""
    c, db = fresh
    auth, tenant = _setup(c, db)
    other = _tenant(db, "t-tpl-other")
    tpl_other, merge_other = _build_pair(db, other.id, "他租户模板", "sha-o")

    r = c.post(f"/api/templates/{tpl_other.id}/continuations/{merge_other.id}/decide",
               json={"action": "merge"},
               headers=_hdr(auth, tenant.id))
    assert r.status_code == 404, r.text
    db.expire_all()
    row = (db.query(DocTemplateMerge)
           .filter(DocTemplateMerge.id == merge_other.id).first())
    assert row.status == "pending"
