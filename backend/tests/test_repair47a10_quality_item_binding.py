"""REPAIR-47A-10 — 评分项覆盖分析的「评分项—项目」归属绑定。

## 复现的缺陷

``score_items_v2`` 没有 ``biz_project_id`` 列，项目归属链是
``BizScoreItem.score_card_id → ScoreCard.tender_id → Tender.biz_project_id``。
``quality_analysis.analyze_item`` 原先只按 ``(id, tenant_id)`` 取评分项，
**不校验项目归属**，而紧接着的 ``_proposal_for_item`` 是按**路径里的
project_id** 取方案正文：

```
GET /api/quality/projects/{projectA}/items/{projectB 的评分项}
```

→ 200，并且拿 **projectA 的方案正文**去比对 **projectB 的评分项**，
算出一个既不属于 A 也不属于 B 的覆盖率。不落库，但数字是伪造的，
前端会当作 projectA 的覆盖分析展示。

## 判定

同租户、只读、不落库 → P2（错误结论）而非数据污染。修复策略是
"能证明不一致才拒"：归属链解析出确定的 ``biz_project_id`` 且与路径不符 → 404；
归属链缺失或 ``biz_project_id IS NULL``（legacy 招标未绑定 canonical 项目）
→ 保持原行为。若一律强制 JOIN 相等，会把所有未绑定项目的评分项打成 404，
属于过度收紧并破坏既有可用性。
"""
from __future__ import annotations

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
    BizProject, BizScoreItem, LegacyUserMembership, Membership, Organization,
    Role, ScoreCard, Tender, TenantUser, User,
)
import main as app_main

PERMS = ("project.read", "project.write")


@pytest.fixture()
def fresh(monkeypatch):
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
    role_code = f"q-ops-{principal.id}"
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
    t = _tenant(db, "t-qa-item")
    p = _principal(db, t.id, "principal-qa")
    _join(db, t.id, p)
    return auth, t


def _project(db, tenant_id, name):
    p = BizProject(tenant_id=tenant_id, name=name, code=f"P-{name}",
                   description="")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _item_of_project(db, tenant_id, project, name="评分项X", project_bound=True):
    """建 Tender → ScoreCard → BizScoreItem，project_bound=False 时招标不绑项目。"""
    t = Tender(tenant_id=tenant_id, title=f"招标-{name}", tenderer="业主",
               status="analyzing",
               biz_project_id=project.id if project_bound else None)
    db.add(t)
    db.commit()
    db.refresh(t)
    card = ScoreCard(tenant_id=tenant_id, tender_id=t.id, name=f"卡-{name}")
    db.add(card)
    db.commit()
    db.refresh(card)
    item = BizScoreItem(tenant_id=tenant_id, score_card_id=card.id, category="technical",
                        name=name, weight=10.0, max_score=10.0)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def test_item_of_other_project_is_404(fresh):
    """用 projectA 的 URL 取 projectB 的评分项 → 404，不得返回伪造覆盖率。"""
    c, db = fresh
    auth, tenant = _setup(c, db)
    proj_a = _project(db, tenant.id, "A")
    proj_b = _project(db, tenant.id, "B")
    item_b = _item_of_project(db, tenant.id, proj_b, "B评分项")

    r = c.get(f"/api/quality/projects/{proj_a.id}/items/{item_b.id}",
              headers=_hdr(auth, tenant.id))
    assert r.status_code == 404, (
        f"projectA 的 URL 读到了 projectB 的评分项：{r.status_code} {r.text[:300]}")


def test_item_of_same_project_still_ok(fresh):
    """防过度收紧：本项目评分项照旧 200。"""
    c, db = fresh
    auth, tenant = _setup(c, db)
    proj_a = _project(db, tenant.id, "A2")
    item_a = _item_of_project(db, tenant.id, proj_a, "A评分项")
    r = c.get(f"/api/quality/projects/{proj_a.id}/items/{item_a.id}",
              headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    assert r.json()["item"]["id"] == item_a.id


def test_item_of_unbound_tender_still_ok(fresh):
    """legacy 招标未绑定 canonical 项目（biz_project_id 为 NULL）→ 保持原行为。

    这条用例防止把"无法证明归属"当成"归属不符"，否则所有历史评分项都会 404。
    """
    c, db = fresh
    auth, tenant = _setup(c, db)
    proj_a = _project(db, tenant.id, "A3")
    item = _item_of_project(db, tenant.id, proj_a, "无绑定", project_bound=False)
    r = c.get(f"/api/quality/projects/{proj_a.id}/items/{item.id}",
              headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text


def test_brief_of_other_project_item_is_404(fresh):
    """``/brief`` 与 ``/items`` 同源，必须同样拒绝跨项目取数。"""
    c, db = fresh
    auth, tenant = _setup(c, db)
    proj_a = _project(db, tenant.id, "A4")
    proj_b = _project(db, tenant.id, "B4")
    item_b = _item_of_project(db, tenant.id, proj_b, "B4评分项")

    r = c.post(f"/api/quality/projects/{proj_a.id}/items/{item_b.id}/brief",
               headers=_hdr(auth, tenant.id))
    assert r.status_code == 404, r.text


def test_cross_tenant_item_is_404(fresh):
    """跨租户评分项一律 404（既有语义不得放宽）。"""
    c, db = fresh
    auth, tenant = _setup(c, db)
    other = _tenant(db, "t-qa-other")
    proj_o = _project(db, other.id, "O")
    item_o = _item_of_project(db, other.id, proj_o, "O评分项")
    proj_a = _project(db, tenant.id, "A5")

    r = c.get(f"/api/quality/projects/{proj_a.id}/items/{item_o.id}",
              headers=_hdr(auth, tenant.id))
    assert r.status_code == 404, r.text
