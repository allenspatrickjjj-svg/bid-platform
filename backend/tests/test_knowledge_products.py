"""知识库产品检索（/api/knowledge/products）— canonical 收敛与租户隔离。

背景：该端点原实现为 ``db.query(Product).all()``（legacy 表 + **无任何租户过滤**），
在 canonical 部署中永远返回空，且会跨租户全量泄露。本测试锁定修复后的语义：
- 读 canonical ``CanonicalProduct`` / ``CanonicalProductSpec``；
- 严格按服务端解析租户过滤（跨租户不可见）；
- 关键词检索对名称/品牌/型号/类别/制造商与指标生效；
- 缺失语义（project/quantity）诚实置空，不伪造。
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
import tenant as tenant_service
from database import Base, get_db
from models import CanonicalProduct, CanonicalProductSpec, LegacyUserMembership


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _member(db, tenant_id):
    """把 admin 挂到租户（LegacyUserMembership，服务端据此解析成员关系）。"""
    from models import User

    u = db.query(User).filter_by(username="admin").first()
    exists = (
        db.query(LegacyUserMembership)
        .filter(
            LegacyUserMembership.user_id == u.id,
            LegacyUserMembership.tenant_id == tenant_id,
        )
        .first()
    )
    if not exists:
        db.add(LegacyUserMembership(
            user_id=u.id, tenant_id=tenant_id, tenant_user_id=None, role_code="member"))
        db.commit()


def _product(db, tenant_id, name, brand="B", model="M", category="C"):
    p = CanonicalProduct(tenant_id=tenant_id, name=name, brand=brand,
                         model=model, category=category, status="active",
                         created_by="tester", created_at="2026-01-01 00:00:00")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def test_returns_canonical_products_for_current_tenant(env):
    client, db = env
    ta = tenant_service.create_tenant(db, "ka", "KA")
    _member(db, ta.id)
    p = _product(db, ta.id, "智慧政务服务器")
    db.add(CanonicalProductSpec(tenant_id=ta.id, product_id=p.id, spec_type="TECHNICAL",
                                spec_name="CPU", requirement_value="16C", our_value="32C"))
    db.commit()

    auth = _login(client)
    r = client.get("/api/knowledge/products", headers={**auth, "X-Tenant-ID": str(ta.id)})
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1, rows
    assert rows[0]["name"] == "智慧政务服务器"
    assert rows[0]["source"] == "canonical:canonical_products"
    assert len(rows[0]["specs"]) == 1
    # canonical 产品无 legacy 项目语义 → 置空而非伪造
    assert rows[0]["project_name"] == ""


def test_cross_tenant_products_not_visible(env):
    """修复前为无租户过滤的全量查询（跨租户泄露）；此处锁定隔离语义。"""
    client, db = env
    ta = tenant_service.create_tenant(db, "ka", "KA")
    tb = tenant_service.create_tenant(db, "kb", "KB")
    _member(db, ta.id)
    _product(db, ta.id, "A-产品")
    _product(db, tb.id, "B-产品")
    db.commit()

    auth = _login(client)
    rows = client.get(
        "/api/knowledge/products", headers={**auth, "X-Tenant-ID": str(ta.id)}
    ).json()
    assert [r["name"] for r in rows] == ["A-产品"], rows


def test_keyword_search_filters(env):
    client, db = env
    ta = tenant_service.create_tenant(db, "ka", "KA")
    _member(db, ta.id)
    _product(db, ta.id, "服务器", brand="华为", model="2288H", category="计算")
    _product(db, ta.id, "存储", brand="曙光", model="ParaStor", category="存储")
    db.commit()

    auth = _login(client)
    headers = {**auth, "X-Tenant-ID": str(ta.id)}
    assert len(client.get("/api/knowledge/products", headers=headers).json()) == 2
    hit = client.get("/api/knowledge/products?q=华为", headers=headers).json()
    assert [r["name"] for r in hit] == ["服务器"]
    miss = client.get("/api/knowledge/products?q=不存在的关键字", headers=headers).json()
    assert miss == []
