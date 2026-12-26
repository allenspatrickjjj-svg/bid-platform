"""REPAIR-47A-10 — 方案正文写入的「小节—方案」归属绑定。

## 复现的缺陷

``solution.write_content(db, tenant_id, solution_id, section_id, ...)`` 只做了两道校验：

1. ``_assert_solution_tenant``：``solution_id`` 属于本租户；
2. ``sec.tenant_id == tenant_id``：``section_id`` 属于本租户。

**从未校验该 section 是否属于该 solution**（真实链路是
``solution_sections.chapter_id → solution_chapters.solution_id``）。于是在同租户内：

```
POST /api/solutions/{solA}/sections/{solB 的 section}/content
```

会 200 并同时造成三处污染：

- ``solution_contents`` 落进 **solB 的小节**（内容写错对象）；
- ``SolutionVersion`` 记在 **solA** 名下（版本与正文分属两个方案）；
- ``_next_version_no`` 递增 **solA.current_version**（版本号与正文错位，
  之后按 section 查版本会看到不连续编号）。

同函数族的 ``list_section_versions`` 与 ``map_requirement`` 有同一缺口：
前者能把 solB 的小节正文当成 solA 的读出来（同租户对象级越界），
后者能把映射指向别的方案的小节。

## 判定

同租户 → 不是租户越界（不构成 45 域的跨租户泄露），但属于
**对象级授权缺失 + 数据完整性破坏**：持有 solA 权限的人可以改写 solB 的正文，
且写入方与被写方不一致。修复方向是补归属校验并 fail closed 404
（与 ``get_biz_project_api`` 一致：不泄露存在性），**不放宽任何既有校验**。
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
    LegacyUserMembership, Membership, Organization, Role, Solution, Tender,
    TenantUser, User,
)
import main as app_main

PERMS = ("solution.write", "project.read", "project.write")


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
    role_code = f"sol-ops-{principal.id}"
    role = Role(tenant_id=tenant_id, code=role_code, name=role_code, is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in codes:
        rbac_service.assign_permission_to_role(db, role.id, code)
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=principal.id, role_code=role_code))
    db.commit()


def _tender(db, tenant_id, title):
    t = Tender(tenant_id=tenant_id, title=title, tenderer="业主", status="analyzing")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _setup(client, db):
    auth = _login(client)
    t = _tenant(db, "t-sol-bind")
    p = _principal(db, t.id, "principal-sol")
    _join(db, t.id, p)
    tender = _tender(db, t.id, "招标-方案绑定")
    return auth, t, tender


def _mk_solution(client, auth, tenant, tender, name):
    r = client.post(f"/api/tenants/{tenant.id}/solutions",
                    json={"tender_id": tender.id, "name": name},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return r.json()


def _mk_section(client, auth, tenant, solution_id, *, chapter="章", section="节"):
    r = client.post(f"/api/solutions/{solution_id}/chapters",
                    json={"tenant_id": tenant.id, "title": chapter},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    chapter_id = r.json()["id"]
    r = client.post(f"/api/chapters/{chapter_id}/sections",
                    json={"tenant_id": tenant.id, "title": section},
                    headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    return chapter_id, r.json()["id"]


def test_write_content_rejects_section_of_another_solution(fresh):
    """跨方案写正文必须被拒（404），且不得污染任何一张表。

    这是本轮的核心复现：修复前返回 200，正文落进 solB 的小节、
    版本记在 solA 名下、solA.current_version 被无意义递增。
    """
    c, db = fresh
    auth, tenant, tender = _setup(c, db)
    sol_a = _mk_solution(c, auth, tenant, tender, "方案A")
    sol_b = _mk_solution(c, auth, tenant, tender, "方案B")
    _, sec_b = _mk_section(c, auth, tenant, sol_b["id"], chapter="B章", section="B节")

    before_a = (db.query(Solution).filter(Solution.id == sol_a["id"]).first())
    ver_a_before = before_a.current_version or 0

    r = c.post(f"/api/solutions/{sol_a['id']}/sections/{sec_b}/content",
               json={"tenant_id": tenant.id, "content": "越界正文",
                     "content_type": "ai_draft"},
               headers=_hdr(auth, tenant.id))

    from models import SolutionContent, SolutionVersion
    leaked = (db.query(SolutionContent)
              .filter(SolutionContent.section_id == sec_b).all())
    ver_rows = (db.query(SolutionVersion)
                .filter(SolutionVersion.solution_id == sol_a["id"]).all())
    db.expire_all()
    after_a = (db.query(Solution).filter(Solution.id == sol_a["id"]).first())

    assert r.status_code == 404, (
        f"跨方案写正文未被拒：{r.status_code} {r.text}\n"
        f"已落库正文 {len(leaked)} 条、方案A版本 {len(ver_rows)} 条、"
        f"current_version {ver_a_before}→{after_a.current_version}")
    assert leaked == [], "越界正文仍落进了其它方案的小节"
    assert ver_rows == [], "越界请求仍生成了方案A的版本行"
    assert (after_a.current_version or 0) == ver_a_before, "方案A版本号被无意义递增"


def test_list_section_versions_rejects_foreign_section(fresh):
    """按 solA 取 solB 小节版本必须 404，不得把别人的正文当自己的读出来。"""
    c, db = fresh
    auth, tenant, tender = _setup(c, db)
    sol_a = _mk_solution(c, auth, tenant, tender, "方案A2")
    sol_b = _mk_solution(c, auth, tenant, tender, "方案B2")
    _, sec_b = _mk_section(c, auth, tenant, sol_b["id"], chapter="B章", section="B节")

    # 先给 solB 的小节写一版合法正文
    r = c.post(f"/api/solutions/{sol_b['id']}/sections/{sec_b}/content",
               json={"tenant_id": tenant.id, "content": "B 的正文",
                     "content_type": "ai_draft"},
               headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text

    r = c.get(f"/api/solutions/{sol_a['id']}/sections/{sec_b}/versions",
              params={"tenant_id": tenant.id}, headers=_hdr(auth, tenant.id))
    assert r.status_code == 404, (
        f"按方案A 读到了方案B 小节的版本：{r.status_code} {r.text}")
    assert "B 的正文" not in r.text


def test_map_requirement_rejects_foreign_section(fresh):
    """把 solA 的需求映射指向 solB 的小节必须被拒。"""
    c, db = fresh
    auth, tenant, tender = _setup(c, db)
    sol_a = _mk_solution(c, auth, tenant, tender, "方案A3")
    sol_b = _mk_solution(c, auth, tenant, tender, "方案B3")
    _, sec_b = _mk_section(c, auth, tenant, sol_b["id"], chapter="B章", section="B节")

    from models import Requirement
    req = Requirement(tenant_id=tenant.id, tender_id=tender.id,
                      name="需求X", content="需求X 内容", category="technical")
    db.add(req)
    db.commit()
    db.refresh(req)

    r = c.post(f"/api/solutions/{sol_a['id']}/mappings",
               json={"tenant_id": tenant.id, "section_id": sec_b,
                     "requirement_id": req.id},
               headers=_hdr(auth, tenant.id))
    from models import SolutionRequirementMapping
    rows = (db.query(SolutionRequirementMapping)
            .filter(SolutionRequirementMapping.section_id == sec_b).all())
    assert r.status_code == 404, (
        f"跨方案需求映射未被拒：{r.status_code} {r.text}")
    assert rows == [], "错位映射仍落库"


def test_same_solution_write_still_ok(fresh):
    """防过度收紧：同方案内写正文/读版本/建映射必须照旧 200。"""
    c, db = fresh
    auth, tenant, tender = _setup(c, db)
    sol = _mk_solution(c, auth, tenant, tender, "方案-正常")
    _, sec = _mk_section(c, auth, tenant, sol["id"])

    r = c.post(f"/api/solutions/{sol['id']}/sections/{sec}/content",
               json={"tenant_id": tenant.id, "content": "正常正文",
                     "content_type": "ai_draft"},
               headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    assert r.json()["version_no"] == 1

    r = c.post(f"/api/solutions/{sol['id']}/sections/{sec}/content",
               json={"tenant_id": tenant.id, "content": "人工修改",
                     "content_type": "human_edit"},
               headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    assert r.json()["version_no"] == 2

    r = c.get(f"/api/solutions/{sol['id']}/sections/{sec}/versions",
              params={"tenant_id": tenant.id}, headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
    assert len(r.json()) == 2

    from models import Requirement
    req = Requirement(tenant_id=tenant.id, tender_id=tender.id,
                      name="需求Y", content="需求Y 内容", category="technical")
    db.add(req)
    db.commit()
    db.refresh(req)
    r = c.post(f"/api/solutions/{sol['id']}/mappings",
               json={"tenant_id": tenant.id, "section_id": sec,
                     "requirement_id": req.id},
               headers=_hdr(auth, tenant.id))
    assert r.status_code == 200, r.text
