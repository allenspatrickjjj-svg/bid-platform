"""V1.0-07 — 投标作战新域 REST API 测试（Enterprise + Tender）。

覆盖：
- 租户下创建/列出企业、项目、招标。
- 招标章节 / 要求 / 文档 的创建与列出。
- 跨租户访问拒绝（返回 404 不暴露存在性）。
- 认证保护（未登录 → 401）。
- 租户成员校验（V1.2.1 交付安全项 D2③，用户裁决「发布前补齐」）：
  请求中的 tenant_id 只是「选择项」，成员关系只信服务端会话推导；
  非成员 → 404 fail closed（不泄露存在性）；无 tenant_id 的详情端点按
  资源自身租户校验；多成员用户不被误伤。

测试隔离（V1.0-05 红线）：独立临时 SQLite :memory: + StaticPool + dependency_overrides，
绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from auth import hash_password
from database import Base, get_db
from enterprise import create_biz_project, create_enterprise
from models import LegacyUserMembership, TenantUser, User
from tender import create_tender
import tenant as tenant_service
import main as app_main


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
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _make_tenant(db, code="t1"):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    return t


def _make_tenant2(db, code="t2"):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    return t


def _bind_admin(db, tenant):
    """把演示账号 admin 绑到指定租户（member 桥只证明身份，不授权）。

    D2③ 后 bidops 全部端点要求调用方是租户成员；成功路径测试须先绑
    membership，否则会被 fail-closed 成员校验拒绝（404）。
    """
    admin = db.query(User).filter_by(username="admin").first()
    db.add(LegacyUserMembership(user_id=admin.id, tenant_id=tenant.id,
                                role_code="member"))
    db.commit()


def _make_tenant_user(db, tenant, username):
    """建 TenantUser（add_project_member 的服务层主体）。"""
    tu = TenantUser(tenant_id=tenant.id, username=username, name=username,
                    password_hash=hash_password("pw"), status="active")
    db.add(tu)
    db.commit()
    db.refresh(tu)
    return tu


# =====================================================================
# 企业（Enterprise）
# =====================================================================

class TestEnterpriseApi:

    def test_create_and_list_enterprise(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        _bind_admin(db, t)
        r = c.post(f"/api/tenants/{t.id}/enterprises",
                   json={"code": "ent-a", "name": "测试企业A", "industry": "政务"},
                   headers=auth)
        assert r.status_code == 200, r.text
        eid = r.json()["id"]
        assert r.json()["name"] == "测试企业A"
        r2 = c.get(f"/api/tenants/{t.id}/enterprises", headers=auth)
        assert r2.status_code == 200
        names = [e["name"] for e in r2.json()]
        assert "测试企业A" in names
        r3 = c.get(f"/api/enterprises/{eid}", headers=auth)
        assert r3.status_code == 200
        assert r3.json()["id"] == eid

    def test_enterprise_cross_tenant_404(self, client):
        """D2③：admin 仅是 t1 成员 → t1 内读写 200；以非成员租户 t2 访问 404。"""
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "ta")
        t2 = _make_tenant(db, "tb")
        _bind_admin(db, t1)  # 仅绑 t1
        # 租户A 创建企业
        ent = c.post(f"/api/tenants/{t1.id}/enterprises",
                     json={"code": "e1", "name": "A企业"}, headers=auth).json()
        # 详情：资源属 t1、调用方是 t1 成员 → 200
        r = c.get(f"/api/enterprises/{ent['id']}", headers=auth)
        assert r.status_code == 200, r.text
        # 列表：以非成员租户 t2 访问 → 404（成员校验先于服务层，不泄露存在性）
        rb = c.get(f"/api/tenants/{t2.id}/enterprises", headers=auth)
        assert rb.status_code == 404, rb.text

    def test_unauthenticated_401(self, client):
        c, db = client
        t = _make_tenant(db)
        r = c.get(f"/api/tenants/{t.id}/enterprises")
        assert r.status_code == 401


# =====================================================================
# 项目（BizProject）
# =====================================================================

class TestBizProjectApi:

    def test_create_and_list_project(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        _bind_admin(db, t)
        ent = c.post(f"/api/tenants/{t.id}/enterprises",
                     json={"code": "ent-p", "name": "P企业"}, headers=auth).json()
        r = c.post(f"/api/tenants/{t.id}/projects",
                   json={"name": "某市智慧城市项目", "enterprise_id": ent["id"],
                         "code": "ZB-001"}, headers=auth)
        assert r.status_code == 200, r.text
        pid = r.json()["id"]
        assert r.json()["name"] == "某市智慧城市项目"
        r2 = c.get(f"/api/tenants/{t.id}/projects", headers=auth)
        assert r2.status_code == 200
        assert any(p["id"] == pid for p in r2.json())
        r3 = c.get(f"/api/projects/{pid}", headers=auth)
        assert r3.status_code == 200
        assert r3.json()["enterprise_id"] == ent["id"]

    def test_project_tenant_isolation(self, client):
        """D2③：admin 仅绑 t1；以非成员租户 t2 列项目 → 404（不泄露存在性）。"""
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "pa")
        t2 = _make_tenant(db, "pb")
        _bind_admin(db, t1)
        c.post(f"/api/tenants/{t1.id}/projects", json={"name": "A项目"},
               headers=auth)
        rb = c.get(f"/api/tenants/{t2.id}/projects", headers=auth)
        assert rb.status_code == 404, rb.text

    # ---- V1.0-42：canonical update / delete（legacy 页写收敛面） ----

    def test_update_and_delete_project(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db, "upd")
        _bind_admin(db, t)
        pid = c.post(f"/api/tenants/{t.id}/projects", json={"name": "原名"},
                     headers=auth).json()["id"]
        r = c.patch(f"/api/tenants/{t.id}/projects/{pid}",
                    json={"name": "新名", "code": "ZB-9", "description": "描述"},
                    headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "新名" and r.json()["code"] == "ZB-9"
        r2 = c.delete(f"/api/tenants/{t.id}/projects/{pid}", headers=auth)
        assert r2.status_code == 200, r2.text
        assert r2.json()["deleted"] is True
        # 删除后：列表不再含该项目；GET 单项目按 bidops 既有错误契约返回
        # 400（BizProjectNotFoundError ⊂ EnterpriseError → _err 400）。
        rl = c.get(f"/api/tenants/{t.id}/projects", headers=auth)
        assert all(p["id"] != pid for p in rl.json())
        r3 = c.get(f"/api/projects/{pid}", headers=auth)
        assert r3.status_code == 400

    def test_update_project_non_member_404(self, client):
        """调用方非该租户成员 → 404（不泄露资源存在性）。"""
        c, db = client
        auth = _login(c)
        t = _make_tenant(db, "nomem")
        # 不经 API 建项目：admin 对 t 无成员关系，服务层直建排除成员校验干扰
        p = create_biz_project(db, t.id, name="P")
        r = c.patch(f"/api/tenants/{t.id}/projects/{p.id}",
                    json={"name": "越权"}, headers=auth)
        assert r.status_code == 404, r.text

    def test_delete_project_non_member_404(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db, "nomem2")
        p = create_biz_project(db, t.id, name="P")
        r = c.delete(f"/api/tenants/{t.id}/projects/{p.id}", headers=auth)
        assert r.status_code == 404, r.text

    def test_update_project_unauthenticated_401(self, client):
        c, db = client
        t = _make_tenant(db, "noauth")
        r = c.patch(f"/api/tenants/{t.id}/projects/1", json={"name": "x"})
        assert r.status_code == 401
        r2 = c.delete(f"/api/tenants/{t.id}/projects/1")
        assert r2.status_code == 401


# =====================================================================
# 招标（Tender）+ 章节/要求/文档
# =====================================================================

class TestTenderApi:

    def test_full_tender_flow(self, client):
        c, db = client
        auth = _login(c)
        t = _make_tenant(db)
        _bind_admin(db, t)
        # 建招标
        r = c.post(f"/api/tenants/{t.id}/tenders",
                   json={"title": "某市政务云招标", "tenderer": "某市大数据局",
                         "budget": 1280.0}, headers=auth)
        assert r.status_code == 200, r.text
        tid = r.json()["id"]
        # 章节
        r = c.post(f"/api/tenders/{tid}/sections",
                   json={"tenant_id": t.id, "title": "第一章 技术规格"}, headers=auth)
        assert r.status_code == 200, r.text
        sec_id = r.json()["id"]
        # 要求
        r = c.post(f"/api/tenders/{tid}/requirements",
                   json={"tenant_id": t.id, "name": "国产化率不低于60%",
                         "category": "technical", "section_id": sec_id}, headers=auth)
        assert r.status_code == 200, r.text
        # 文档
        r = c.post(f"/api/tenders/{tid}/documents",
                   json={"tenant_id": t.id, "title": "招标文件.pdf",
                         "file_type": "pdf", "content": "PDF内容"}, headers=auth)
        assert r.status_code == 200, r.text
        # 列表校验
        assert c.get(f"/api/tenants/{t.id}/tenders", headers=auth).status_code == 200
        assert c.get(f"/api/tenders/{tid}", headers=auth).status_code == 200
        r = c.get(f"/api/tenders/{tid}/sections?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1
        r = c.get(f"/api/tenders/{tid}/requirements?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1
        r = c.get(f"/api/tenders/{tid}/documents?tenant_id={t.id}", headers=auth)
        assert r.status_code == 200 and len(r.json()) == 1

    def test_tender_cross_tenant_rejected(self, client):
        """D2③：admin 同时是 t1/t2 成员（成员校验放行），但招标属 t1
        → 以 t2 的 tenant_id 访问章节由服务层跨租户断言拒绝 → 404。"""
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "ta")
        t2 = _make_tenant(db, "tb")
        _bind_admin(db, t1)
        _bind_admin(db, t2)
        tid = c.post(f"/api/tenants/{t1.id}/tenders",
                     json={"title": "A招标"}, headers=auth).json()["id"]
        # 用 t2 的 tenant 查 t1 的招标章节 → 404（服务层断言）
        r2 = c.get(f"/api/tenders/{tid}/sections?tenant_id={t2.id}", headers=auth)
        assert r2.status_code == 404
        # 详情端点按资源自身租户（t1）校验：admin 是 t1 成员 → 200
        assert c.get(f"/api/tenders/{tid}", headers=auth).status_code == 200


# =====================================================================
# 租户成员校验（V1.2.1 D2③ 回归）
# =====================================================================

class TestTenantMemberEnforcement:
    """bidops 全部端点按 canonical 授权链补 resolve_tenant_for_user 的回归。

    安全语义：请求中的 tenant_id（path/query/body）只能作为「选择项」，
    成员关系只信服务端会话推导；非成员 → 404 不泄露存在性；无 tenant_id
    的详情端点按资源自身租户校验。
    """

    def test_path_tenant_non_member_404(self, client):
        """tenant_id 来自 path：调用方非成员 → 404（先于服务层）。"""
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "p1")
        _bind_admin(db, t1)
        assert c.post(f"/api/tenants/{t1.id}/enterprises",
                      json={"code": "e-p", "name": "P企业"},
                      headers=auth).status_code == 200
        t2 = _make_tenant(db, "p2")
        assert c.get(f"/api/tenants/{t2.id}/enterprises",
                     headers=auth).status_code == 404
        assert c.post(f"/api/tenants/{t2.id}/enterprises",
                      json={"code": "e-p2", "name": "越权企业"},
                      headers=auth).status_code == 404
        assert c.get(f"/api/tenants/{t2.id}/projects",
                     headers=auth).status_code == 404
        assert c.post(f"/api/tenants/{t2.id}/projects",
                      json={"name": "越权项目"}, headers=auth).status_code == 404
        assert c.get(f"/api/tenants/{t2.id}/tenders",
                     headers=auth).status_code == 404
        assert c.post(f"/api/tenants/{t2.id}/tenders",
                      json={"title": "越权招标"}, headers=auth).status_code == 404

    def test_query_tenant_non_member_404(self, client):
        """tenant_id 来自 query：调用方非成员 → 404（先于服务层断言）。"""
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "q1")
        _bind_admin(db, t1)
        tid = c.post(f"/api/tenants/{t1.id}/tenders", json={"title": "Q招标"},
                     headers=auth).json()["id"]
        t2 = _make_tenant(db, "q2")
        for path in (f"/api/tenders/{tid}/sections?tenant_id={t2.id}",
                     f"/api/tenders/{tid}/requirements?tenant_id={t2.id}",
                     f"/api/tenders/{tid}/documents?tenant_id={t2.id}"):
            r = c.get(path, headers=auth)
            assert r.status_code == 404, f"{path} → {r.status_code}"

    def test_body_tenant_non_member_404(self, client):
        """tenant_id 来自 body：调用方非成员 → 404（先于服务层断言）。"""
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "b1")
        _bind_admin(db, t1)
        tid = c.post(f"/api/tenants/{t1.id}/tenders", json={"title": "B招标"},
                     headers=auth).json()["id"]
        t2 = _make_tenant(db, "b2")
        for path, payload in (
            (f"/api/tenders/{tid}/sections",
             {"tenant_id": t2.id, "title": "越权章节"}),
            (f"/api/tenders/{tid}/requirements",
             {"tenant_id": t2.id, "name": "越权要求"}),
            (f"/api/tenders/{tid}/documents",
             {"tenant_id": t2.id, "title": "越权文档"}),
        ):
            r = c.post(path, json=payload, headers=auth)
            assert r.status_code == 404, f"{path} → {r.status_code}"

    def test_detail_endpoint_non_member_404(self, client):
        """详情端点无 tenant_id：按资源自身租户校验，非成员 → 404。"""
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "d1")
        # 不经 API 造数：admin 对 t1 无成员关系（服务层直建排除成员校验干扰）
        ent = create_enterprise(db, t1.id, code="e-d", name="D企业")
        p = create_biz_project(db, t1.id, name="D项目")
        t = create_tender(db, t1.id, title="D招标")
        assert c.get(f"/api/enterprises/{ent.id}", headers=auth).status_code == 404
        assert c.get(f"/api/projects/{p.id}", headers=auth).status_code == 404
        assert c.get(f"/api/tenders/{t.id}", headers=auth).status_code == 404

    def test_multi_member_positive(self, client):
        """多成员用户：两个租户的读写均放行（成员校验不误伤）。"""
        c, db = client
        auth = _login(c)
        t1 = _make_tenant(db, "m1")
        t2 = _make_tenant(db, "m2")
        _bind_admin(db, t1)
        _bind_admin(db, t2)
        for t in (t1, t2):
            r = c.post(f"/api/tenants/{t.id}/tenders",
                       json={"title": f"多成员招标{t.id}"}, headers=auth)
            assert r.status_code == 200, r.text
            tid = r.json()["id"]
            assert c.get(f"/api/tenants/{t.id}/tenders",
                         headers=auth).status_code == 200
            assert c.get(f"/api/tenders/{tid}", headers=auth).status_code == 200
            rs = c.post(f"/api/tenders/{tid}/sections",
                        json={"tenant_id": t.id, "title": "章节"}, headers=auth)
            assert rs.status_code == 200, rs.text
            rl = c.get(f"/api/tenders/{tid}/sections?tenant_id={t.id}",
                       headers=auth)
            assert rl.status_code == 200 and len(rl.json()) == 1

    def test_project_members_endpoints(self, client):
        """项目成员端点：成员可列可增；非成员租户 → 404。"""
        c, db = client
        auth = _login(c)
        t = _make_tenant(db, "mem")
        _bind_admin(db, t)
        pid = c.post(f"/api/tenants/{t.id}/projects", json={"name": "成员项目"},
                     headers=auth).json()["id"]
        tu = _make_tenant_user(db, t, "tu-mem")
        r = c.post(f"/api/projects/{pid}/members",
                   json={"tenant_id": t.id, "user_id": tu.id,
                         "role_code": "member"}, headers=auth)
        assert r.status_code == 200, r.text
        rl = c.get(f"/api/projects/{pid}/members?tenant_id={t.id}", headers=auth)
        assert rl.status_code == 200
        assert any(m["user_id"] == tu.id for m in rl.json())
        # 非成员租户 → 404（成员校验先于服务层断言）
        t2 = _make_tenant(db, "mem2")
        r2 = c.get(f"/api/projects/{pid}/members?tenant_id={t2.id}", headers=auth)
        assert r2.status_code == 404, r2.text
        r3 = c.post(f"/api/projects/{pid}/members",
                    json={"tenant_id": t2.id, "user_id": tu.id}, headers=auth)
        assert r3.status_code == 404, r3.text
