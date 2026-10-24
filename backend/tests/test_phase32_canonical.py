"""Phase 32 — canonical 域收敛：桥 / 读收敛 / 写切换 安全矩阵。

强制覆盖（docs/phase-32-canonical-domain-convergence-spec.md §11）：

    cross-tenant bridge        DENY
    forged tenant              DENY
    ID-equality inference      DENY
    duplicate conflicting link DENY
    guessed/unsupported source DENY
    unauthorized bridge.manage DENY
    canonical write            PASS
    legacy write after cutover 409
    flag rollback              PASS
    no dual-write              PASS

隔离纪律：内存 SQLite + StaticPool + dependency_overrides，不触碰真实库。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, UniqueConstraint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import canonical_bridge as bridge
import canonical_cutover as cutover
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    AuditLog, BizProject, CanonicalEntityLink, CanonicalProduct, LegacyUserMembership,
    Membership, Organization, Product, Project, Role, SchemeModule, TenantUser, User,
)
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
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    # 本套件使用独立内存库：rbac.system 权限点也必须在该库幂等落库，
    # 否则新权限点（bridge.manage / product.write / ...）不存在 → 授权判定失败。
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
    """带上 X-Tenant-ID：路由级 require_legacy_tenant 只认该头作为「选择项」。"""
    return {**auth, "X-Tenant-ID": str(tenant_id)}


def _tenant(db, code):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _principal(db, tenant_id, username):
    row = TenantUser(tenant_id=tenant_id, username=username, name=username,
                     password_hash=hash_password("pw"), status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _admin(db):
    return db.query(User).filter(User.username == "admin").first()


def _join(db, tenant_id, principal, codes=(), role_code="canon-ops", bind=True):
    """把 admin（legacy 会话身份）绑定到 principal，并授予指定权限点。

    ``bind=False`` 用于构造「成员关系存在但身份桥未绑定」的 fail-closed 场景。
    """
    admin = _admin(db)
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id,
                          LegacyUserMembership.tenant_id == tenant_id)
                  .first())
    if membership is None:
        membership = LegacyUserMembership(user_id=admin.id, tenant_id=tenant_id,
                                          role_code="member")
        db.add(membership)
    membership.tenant_user_id = principal.id if (principal is not None and bind) else None
    db.commit()
    if codes:
        org = Organization(tenant_id=tenant_id,
                           code=f"org-{tenant_id}-{principal.id}", name="org")
        db.add(org)
        db.commit()
        db.refresh(org)
        role = Role(tenant_id=tenant_id, code=role_code, name=role_code,
                    is_system=False)
        db.add(role)
        db.commit()
        db.refresh(role)
        for code in codes:
            rbac_service.assign_permission_to_role(db, role.id, code)
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=principal.id, role_code=role_code))
    db.commit()


def _legacy_project(db, tenant_id, name="历史项目"):
    p = Project(tenant_id=tenant_id, name=name, status="进行中")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _biz_project(db, tenant_id, name="canonical 项目"):
    bp = BizProject(tenant_id=tenant_id, name=name, status="active")
    db.add(bp)
    db.commit()
    db.refresh(bp)
    return bp


def _setup(client, db, codes=("bridge.manage", "product.write",
                              "sourcing.write")):
    auth = _login(client)
    t = _tenant(db, "t-canonical")
    principal = _principal(db, t.id, "principal-canonical")
    _join(db, t.id, principal, codes)
    return auth, t, principal


# ----------------------------------------------------------------------
# 安全矩阵 1-6：全部 DENY
# ----------------------------------------------------------------------

class TestBridgeDenials:

    def test_cross_tenant_bridge_denied(self, client):
        """1) cross-tenant bridge → DENY。"""
        c, db = client
        auth = _login(c)
        t1 = _tenant(db, "t-ct-a")
        t2 = _tenant(db, "t-ct-b")
        p1 = _principal(db, t1.id, "principal-ct-a")
        _join(db, t1.id, p1, ("bridge.manage",))
        # 攻击者同时是另一租户成员（能选中该租户），但实体跨租户 → 仍拒绝
        _join(db, t2.id, _principal(db, t2.id, "principal-ct-b"), ("bridge.manage",))
        project = _legacy_project(db, t1.id)
        foreign = _biz_project(db, t2.id, "他人 canonical 项目")
        pid, fid = project.id, foreign.id   # HTTP 请求后 ORM 对象会被 bind_tenant 摘出会话

        r = c.post("/api/canonical/links",
                   json={"tenant_id": t1.id, "legacy_type": "project",
                         "legacy_id": pid, "canonical_type": "biz_project",
                         "canonical_id": fid, "link_source": "manual",
                         "evidence": "attempt cross tenant"},
                   headers=_hdr(auth, t1.id))
        assert r.status_code == 404, r.text          # 不泄露存在性
        assert db.query(CanonicalEntityLink).count() == 0

    def test_forged_tenant_denied(self, client):
        """2) forged tenant → DENY（网关/请求体伪造租户身份都无效）。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-forged")
        p = _principal(db, t.id, "principal-forged")
        _join(db, t.id, p, ("bridge.manage",))
        other = _tenant(db, "t-forged-other")
        project = _legacy_project(db, t.id)
        bp = _biz_project(db, t.id)
        pid, bpid = project.id, bp.id

        # 请求体伪造成非成员租户
        r = c.post("/api/canonical/links",
                   json={"tenant_id": other.id, "legacy_type": "project",
                         "legacy_id": pid, "canonical_type": "biz_project",
                         "canonical_id": bpid, "link_source": "manual"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 404, r.text
        # 头部伪造同理
        r2 = c.get("/api/canonical/links", headers={**auth, "X-Tenant-ID": str(other.id)})
        assert r2.status_code == 404, r2.text
        assert db.query(CanonicalEntityLink).count() == 0

    def test_id_equality_inference_denied(self, client):
        """3) ID-equality inference → DENY（同租户同 ID 也不产生任何映射）。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-ideq")
        principal = _principal(db, t.id, "principal-ideq")
        _join(db, t.id, principal, ("bridge.manage",))
        # 刻意让 legacy 行与 canonical 行主键相同
        project = Project(id=4242, tenant_id=t.id, name="同ID历史项目")
        db.add(project)
        bp = BizProject(id=4242, tenant_id=t.id, name="同ID canonical 项目")
        db.add(bp)
        db.commit()

        # 读口径：没有显式桥 → 绝不投影
        view = c.get("/api/canonical/projects", headers=_hdr(auth, t.id)).json()
        projected = [i for i in view["items"] if i.get("legacy_project_id") == 4242]
        assert projected == [], "ID 相等不得产生隐式映射"
        mapped = bridge.resolve_canonical(db, t.id, "project", 4242)
        assert mapped == {}

        # 写口径：以 id_equality 规则声称 derived → 规则未注册 → DENY
        r = c.post("/api/canonical/links",
                   json={"tenant_id": t.id, "legacy_type": "project",
                         "legacy_id": 4242, "canonical_type": "biz_project",
                         "canonical_id": 4242, "link_source": "derived",
                         "link_source_ref": "id_equality",
                         "evidence": "ids are equal"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert db.query(CanonicalEntityLink).count() == 0

    def test_duplicate_conflicting_link_denied(self, client):
        """4) duplicate conflicting link → DENY（409）。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-dup")
        principal = _principal(db, t.id, "principal-dup")
        _join(db, t.id, principal, ("bridge.manage",))
        project = _legacy_project(db, t.id)
        bp1 = _biz_project(db, t.id)
        bp2 = _biz_project(db, t.id, "第二个 canonical 项目")
        pid, bp1id, bp2id = project.id, bp1.id, bp2.id

        ok = c.post("/api/canonical/links",
                    json={"tenant_id": t.id, "legacy_type": "project",
                          "legacy_id": pid, "canonical_type": "biz_project",
                          "canonical_id": bp1id, "link_source": "manual",
                          "evidence": "人工确认"}, headers=_hdr(auth, t.id))
        assert ok.status_code == 200, ok.text
        dup = c.post("/api/canonical/links",
                     json={"tenant_id": t.id, "legacy_type": "project",
                           "legacy_id": pid, "canonical_type": "biz_project",
                           "canonical_id": bp2id, "link_source": "manual",
                           "evidence": "再次人工确认"}, headers=_hdr(auth, t.id))
        assert dup.status_code == 409, dup.text
        assert db.query(CanonicalEntityLink).count() == 1

    def test_guessed_and_unsupported_source_denied(self, client):
        """5) guessed / unsupported source → DENY。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-guess")
        principal = _principal(db, t.id, "principal-guess")
        _join(db, t.id, principal, ("bridge.manage",))
        project = _legacy_project(db, t.id)
        bp = _biz_project(db, t.id)
        pid, bpid = project.id, bp.id

        base = {"tenant_id": t.id, "legacy_type": "project",
                "legacy_id": pid, "canonical_type": "biz_project",
                "canonical_id": bpid}
        for source in ("guessed", "auto", "", None, "name-fuzzy"):
            r = c.post("/api/canonical/links",
                       json={**base, "link_source": source}, headers=_hdr(auth, t.id))
            assert r.status_code == 400, (source, r.text)
        # 未登记关系（project → product）同样拒绝：不允许任意组合的猜测通路
        r = c.post("/api/canonical/links",
                   json={"tenant_id": t.id, "legacy_type": "project",
                         "legacy_id": pid, "canonical_type": "product",
                         "canonical_id": 1, "link_source": "manual"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 400, r.text
        assert db.query(CanonicalEntityLink).count() == 0

    def test_unauthorized_bridge_manage_denied(self, client):
        """6) unauthorized bridge.manage → DENY（403）。"""
        c, db = client
        auth = _login(c)
        t = _tenant(db, "t-noperm")
        # 未绑定 principal（无 TenantUser 对应）→ fail closed
        _principal(db, t.id, "principal-unused")
        db.add(LegacyUserMembership(user_id=_admin(db).id, tenant_id=t.id,
                                    role_code="member", tenant_user_id=None))
        db.commit()
        project = _legacy_project(db, t.id)
        bp = _biz_project(db, t.id)
        pid, bpid = project.id, bp.id   # 首个请求后 bind_tenant 会 expunge legacy 实体
        r = c.post("/api/canonical/links",
                   json={"tenant_id": t.id, "legacy_type": "project",
                         "legacy_id": pid, "canonical_type": "biz_project",
                         "canonical_id": bpid, "link_source": "manual"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text

        # 有 principal 但角色无 bridge.manage 权限 → 仍然 403
        p2 = _principal(db, t.id, "principal-no-perm")
        membership = (db.query(LegacyUserMembership)
                      .filter(LegacyUserMembership.tenant_id == t.id).first())
        membership.tenant_user_id = p2.id
        _join(db, t.id, p2, ("product.write",))
        db.commit()
        r2 = c.post("/api/canonical/links",
                    json={"tenant_id": t.id, "legacy_type": "project",
                          "legacy_id": pid, "canonical_type": "biz_project",
                          "canonical_id": bpid, "link_source": "manual"},
                    headers=_hdr(auth, t.id))
        assert r2.status_code == 403, r2.text


# ----------------------------------------------------------------------
# 安全矩阵 7-10：写切换行为
# ----------------------------------------------------------------------

class TestWriteCutover:

    def test_canonical_write_pass(self, client):
        """7) canonical write → PASS（product.write + principal）。"""
        c, db = client
        auth, t, _p = _setup(c, db, ("product.write", "task.write", "inquiry.write", "sourcing.write"))
        r = c.post("/api/canonical/products",
                   json={"tenant_id": t.id, "name": "canonical 产品 A",
                         "brand": "B", "model": "M"}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["tenant_id"] == t.id
        assert db.query(CanonicalProduct).count() == 1

    def test_canonical_write_without_permission_denied(self, client):
        """canonical 写缺权限 → 403（同一端点未授权路径）。"""
        c, db = client
        auth, t, _p = _setup(c, db, ())
        r = c.post("/api/canonical/products",
                   json={"tenant_id": t.id, "name": "无权限产品"}, headers=_hdr(auth, t.id))
        assert r.status_code == 403, r.text
        assert db.query(CanonicalProduct).count() == 0

    def test_legacy_write_409_then_rollback_pass(self, client):
        """8) legacy write after cutover → 409；9) flag rollback → PASS。"""
        c, db = client
        auth, t, _p = _setup(c, db, ("bridge.manage", "product.write", "sourcing.write"))
        legacy_ok = c.post("/api/crud/product",
                           json={"tenant_id": t.id, "name": "历史产品",
                                 "project_id": None}, headers=_hdr(auth, t.id))
        assert legacy_ok.status_code == 200, legacy_ok.text

        cut = c.put(f"/api/canonical/cutover/product",
                    json={"tenant_id": t.id, "enabled": True}, headers=_hdr(auth, t.id))
        assert cut.status_code == 200 and cut.json()["enabled"] is True, cut.text

        blocked = c.post("/api/crud/product",
                         json={"tenant_id": t.id, "name": "切换后产品"},
                         headers=_hdr(auth, t.id))
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["error_code"] == "LEGACY_WRITE_DISABLED"
        assert blocked.json()["domain"] == "product"

        rolled = c.put(f"/api/canonical/cutover/product",
                       json={"tenant_id": t.id, "enabled": False}, headers=_hdr(auth, t.id))
        assert rolled.status_code == 200 and rolled.json()["enabled"] is False
        again = c.post("/api/crud/product",
                       json={"tenant_id": t.id, "name": "回退后产品"}, headers=_hdr(auth, t.id))
        assert again.status_code == 200, again.text

    def test_no_dual_write(self, client):
        """10) NO dual-write → PASS：任一时刻只有一侧写入生效。"""
        c, db = client
        auth, t, _p = _setup(c, db, ("bridge.manage", "product.write", "sourcing.write"))

        c.put("/api/canonical/cutover/product",
              json={"tenant_id": t.id, "enabled": True}, headers=_hdr(auth, t.id))
        legacy_before = db.query(Product).filter(Product.tenant_id == t.id).count()
        canon_before = db.query(CanonicalProduct).filter(
            CanonicalProduct.tenant_id == t.id).count()

        ok = c.post("/api/canonical/products",
                    json={"tenant_id": t.id, "name": "canonical 产品 B"},
                    headers=_hdr(auth, t.id))
        assert ok.status_code == 200, ok.text
        assert db.query(CanonicalProduct).filter(
            CanonicalProduct.tenant_id == t.id).count() == canon_before + 1
        assert db.query(Product).filter(Product.tenant_id == t.id).count() == legacy_before

        c.put("/api/canonical/cutover/product",
              json={"tenant_id": t.id, "enabled": False}, headers=_hdr(auth, t.id))
        legacy_ok = c.post("/api/crud/product",
                           json={"tenant_id": t.id, "name": "回退后历史产品"},
                           headers=_hdr(auth, t.id))
        assert legacy_ok.status_code == 200, legacy_ok.text
        assert db.query(Product).filter(Product.tenant_id == t.id).count() == legacy_before + 1
        assert db.query(CanonicalProduct).filter(
            CanonicalProduct.tenant_id == t.id).count() == canon_before + 1


# ----------------------------------------------------------------------
# 交付态收敛：legacy 集合写靶 canonical 项目 → 409（替代静默 500）
# ----------------------------------------------------------------------

class TestLegacyProjectTargetGate:
    """集合表外键锁死 projects.id：canonical-only project_id 作父键 → 409 指引。

    覆盖面（对应 E2E 5 个 legacy 闭环 spec 的二次根因）：
    - create 集合实体（product/scheme）靶 canonical 项目 → 409 + error_code；
    - update 改父键指向 canonical 项目 → 409 且行不被改动；
    - legacy 靶 / None 靶 / id 两表碰撞 → 放行（不误伤合法写）；
    - 跨租户 canonical 靶 → 409（FK 全局失败面，不按租户放宽）；
    - entity=project 不归本闸（归 cutover 旗标管辖）。
    """

    def test_create_collection_canonical_target_409(self, client):
        c, db = client
        auth, t, _p = _setup(c, db)
        bp = _biz_project(db, t.id)
        bpid = bp.id
        r = c.post("/api/crud/product",
                   json={"tenant_id": t.id, "name": "canonical 靶产品",
                         "project_id": bpid}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text
        body = r.json()
        assert body["error_code"] == "LEGACY_PROJECT_CANONICAL"
        assert body["project_id"] == bpid
        assert body["canonical_write_endpoint"]
        assert db.query(Product).filter(Product.project_id == bpid).count() == 0

    def test_create_scheme_canonical_target_409(self, client):
        """scheme（solution 域集合）同一闸面——E2E scheme-closed-loop 步骤2 根因。"""
        c, db = client
        auth, t, _p = _setup(c, db)
        bp = _biz_project(db, t.id)
        bpid = bp.id
        r = c.post("/api/crud/scheme",
                   json={"tenant_id": t.id, "name": "技术方案模块",
                         "project_id": bpid}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text
        assert r.json()["error_code"] == "LEGACY_PROJECT_CANONICAL"
        assert db.query(SchemeModule).filter(
            SchemeModule.project_id == bpid).count() == 0

    def test_update_reparent_to_canonical_409(self, client):
        c, db = client
        auth, t, _p = _setup(c, db)
        p = _legacy_project(db, t.id)
        pid = p.id
        created = c.post("/api/crud/product",
                         json={"tenant_id": t.id, "name": "待搬迁产品",
                               "project_id": pid}, headers=_hdr(auth, t.id))
        assert created.status_code == 200, created.text
        prod_id = created.json()["id"]
        # 显式取与 legacy projects 序列不碰撞的 id（两表各自独立自增，默认会同为 1）
        bp = BizProject(id=9001, tenant_id=t.id, name="canonical 项目", status="active")
        db.add(bp)
        db.commit()
        bpid = bp.id
        r = c.patch(f"/api/crud/product/{prod_id}",
                    json={"project_id": bpid}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text
        assert r.json()["project_id"] == bpid
        row = db.query(Product).filter(Product.id == prod_id).first()
        assert row is not None and row.project_id == pid, "闸必须在改动前拦截"

    def test_create_collection_legacy_target_pass(self, client):
        c, db = client
        auth, t, _p = _setup(c, db)
        p = _legacy_project(db, t.id)
        pid = p.id
        r = c.post("/api/crud/product",
                   json={"tenant_id": t.id, "name": "legacy 靶产品",
                         "project_id": pid}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["project_id"] == pid

    def test_null_project_target_pass(self, client):
        c, db = client
        auth, t, _p = _setup(c, db)
        r = c.post("/api/crud/product",
                   json={"tenant_id": t.id, "name": "无靶产品",
                         "project_id": None}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text

    def test_id_collision_both_tables_pass(self, client):
        """biz_projects 与 projects 同 id（序列碰撞）→ 放行：FK 指向 projects.id。"""
        c, db = client
        auth, t, _p = _setup(c, db)
        coll = 4242
        db.add(Project(id=coll, tenant_id=t.id, name="碰撞历史项目", status="进行中"))
        db.add(BizProject(id=coll, tenant_id=t.id, name="碰撞 canonical 项目"))
        db.commit()
        r = c.post("/api/crud/product",
                   json={"tenant_id": t.id, "name": "碰撞靶产品",
                         "project_id": coll}, headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text
        assert r.json()["project_id"] == coll

    def test_cross_tenant_canonical_target_409(self, client):
        """他租户 canonical id 作靶同样开闸：FK 全局失败面不按租户放宽。"""
        c, db = client
        auth, t, _p = _setup(c, db)
        other = _tenant(db, "t-canon-other")
        foreign = _biz_project(db, other.id, "他人 canonical 项目")
        fid = foreign.id
        r = c.post("/api/crud/product",
                   json={"tenant_id": t.id, "name": "跨租户靶产品",
                         "project_id": fid}, headers=_hdr(auth, t.id))
        assert r.status_code == 409, r.text
        assert r.json()["project_id"] == fid
        assert db.query(Product).filter(Product.project_id == fid).count() == 0

    def test_project_entity_not_gated(self, client):
        """entity=project 不归本闸（legacy 项目壳归 cutover 旗标管辖）。"""
        c, db = client
        auth, t, _p = _setup(c, db)
        r = c.post("/api/crud/project",
                   json={"tenant_id": t.id, "name": "legacy 新建项目"},
                   headers=_hdr(auth, t.id))
        assert r.status_code == 200, r.text


# ----------------------------------------------------------------------
# 桥服务：AM-1 / AM-2 / 撤销 / 审计
# ----------------------------------------------------------------------

class TestBridgeSemantics:

    def test_tenant_id_participates_in_uniqueness(self, client):
        """AM-1：桥唯一约束含 tenant_id —— 同租户同三元组不可重复，跨租户各自可建。"""
        c, db = client
        auth = _login(c)
        t1 = _tenant(db, "t-unique-a")
        t2 = _tenant(db, "t-unique-b")
        _join(db, t1.id, _principal(db, t1.id, "principal-uniq-a"), ("bridge.manage",))
        _join(db, t2.id, _principal(db, t2.id, "principal-uniq-b"), ("bridge.manage",))
        # 两租户各自拥有独立主键的实体（同表 PK 不可碰撞，故用不同 id）
        p1 = _legacy_project(db, t1.id, "A 项目")
        b1 = _biz_project(db, t1.id, "A canonical")
        p2 = _legacy_project(db, t2.id, "B 项目")
        b2 = _biz_project(db, t2.id, "B canonical")
        pid1, bid1 = p1.id, b1.id
        pid2, bid2 = p2.id, b2.id

        r1 = c.post("/api/canonical/links",
                    json={"tenant_id": t1.id, "legacy_type": "project",
                          "legacy_id": pid1, "canonical_type": "biz_project",
                          "canonical_id": bid1, "link_source": "manual",
                          "evidence": "同租户人工确认"}, headers=_hdr(auth, t1.id))
        assert r1.status_code == 200, r1.text
        r2 = c.post("/api/canonical/links",
                    json={"tenant_id": t2.id, "legacy_type": "project",
                          "legacy_id": pid2, "canonical_type": "biz_project",
                          "canonical_id": bid2, "link_source": "manual",
                          "evidence": "同租户人工确认"}, headers=_hdr(auth, t2.id))
        assert r2.status_code == 200, r2.text

        rows = db.query(CanonicalEntityLink).order_by(CanonicalEntityLink.id).all()
        assert [(r.tenant_id, r.legacy_id, r.canonical_id) for r in rows] == \
               [(t1.id, pid1, bid1), (t2.id, pid2, bid2)]

        # 同租户内重复同类权威链 → 409（证明唯一约束按 (tenant, type, legacy, canonical) 生效）
        dup = c.post("/api/canonical/links",
                     json={"tenant_id": t1.id, "legacy_type": "project",
                           "legacy_id": pid1, "canonical_type": "biz_project",
                           "canonical_id": bid1, "link_source": "manual",
                           "evidence": "再次确认"}, headers=_hdr(auth, t1.id))
        assert dup.status_code == 409, dup.text

        # 约束本身包含 tenant_id（防止把 tenant 当作「仅数据字段」而非隔离键）
        cols = set()
        for constr in CanonicalEntityLink.__table_args__:
            if isinstance(constr, UniqueConstraint):
                cols = {c.name for c in constr.columns}
                break
        assert {"tenant_id", "legacy_type", "legacy_id", "canonical_type"} <= cols

    def test_derived_link_requires_registered_rule(self, client, monkeypatch):
        """AM-2：derived = deterministic + server-owned + auditable。"""
        c, db = client
        auth, t, principal = _setup(c, db, ("bridge.manage",))
        project = _legacy_project(db, t.id)
        bp = _biz_project(db, t.id)
        pid, bpid = project.id, bp.id   # bind_tenant 会在首个请求后 expunge legacy 实体

        bad = c.post("/api/canonical/links",
                     json={"tenant_id": t.id, "legacy_type": "project",
                           "legacy_id": pid, "canonical_type": "biz_project",
                           "canonical_id": bpid, "link_source": "derived",
                           "evidence": "无规则ID"}, headers=_hdr(auth, t.id))
        assert bad.status_code == 400, bad.text

        bridge.register_derived_rule("tender-name-exact-v1", "招标名称精确一致且唯一")
        good = c.post("/api/canonical/links",
                      json={"tenant_id": t.id, "legacy_type": "project",
                            "legacy_id": pid, "canonical_type": "biz_project",
                            "canonical_id": bpid, "link_source": "derived",
                            "link_source_ref": "tender-name-exact-v1",
                            "evidence": "名称 'P' 全库唯一匹配"}, headers=_hdr(auth, t.id))
        assert good.status_code == 200, good.text
        assert good.json()["link_source_ref"] == "tender-name-exact-v1"

    def test_link_void_is_soft_and_audited(self, client):
        c, db = client
        auth, t, principal = _setup(c, db, ("bridge.manage",))
        project = _legacy_project(db, t.id)
        bp = _biz_project(db, t.id)
        pid = project.id   # bind_tenant 会在请求后 expunge legacy 实体
        created = c.post("/api/canonical/links",
                         json={"tenant_id": t.id, "legacy_type": "project",
                               "legacy_id": pid, "canonical_type": "biz_project",
                               "canonical_id": bp.id, "link_source": "manual",
                               "evidence": "人工确认"}, headers=_hdr(auth, t.id)).json()
        voided = c.post(f"/api/canonical/links/{created['id']}/void",
                        json={"tenant_id": t.id}, headers=_hdr(auth, t.id))
        assert voided.status_code == 200, voided.text
        assert voided.json()["voided_at"] is not None
        # 行保留（append-only 语义），但对读收敛已失效
        assert db.query(CanonicalEntityLink).count() == 1
        assert bridge.resolve_canonical(db, t.id, "project", pid) == {}
        audit = db.query(AuditLog).filter(
            AuditLog.entity_type == "canonical_entity_link").all()
        assert {a.action for a in audit} >= {"link", "unlink"}

    def test_db_rejects_guessed_source(self, client):
        """数据库层 CK：'guessed' 及其余取值物理不可落库。"""
        c, db = client
        auth, t, principal = _setup(c, db, ("bridge.manage",))
        project = _legacy_project(db, t.id)
        bp = _biz_project(db, t.id)
        with pytest.raises(IntegrityError):
            db.begin_nested()
            db.add(CanonicalEntityLink(
                tenant_id=t.id, legacy_type="project", legacy_id=project.id,
                canonical_type="biz_project", canonical_id=bp.id,
                link_source="guessed", created_by="test", created_at="now"))
            db.commit()
        db.rollback()

    def test_read_convergence_projects_only_linked_rows(self, client):
        """32.3：已桥接才投影，UNRESOLVED 不入 canonical 视图。"""
        c, db = client
        auth, t, principal = _setup(c, db, ("bridge.manage",))
        linked = _legacy_project(db, t.id, "已桥接历史项目")
        orphan = _legacy_project(db, t.id, "未映射历史项目")
        bp = _biz_project(db, t.id)
        # bind_tenant 会在请求后 expunge legacy 实体；提前捕获标量
        orphan_name, linked_id, bp_id, bp_name = orphan.name, linked.id, bp.id, bp.name
        c.post("/api/canonical/links",
               json={"tenant_id": t.id, "legacy_type": "project",
                     "legacy_id": linked_id, "canonical_type": "biz_project",
                     "canonical_id": bp_id, "link_source": "manual",
                     "evidence": "人工确认"}, headers=_hdr(auth, t.id))

        view = c.get("/api/canonical/projects", headers=_hdr(auth, t.id)).json()
        names = {i["name"] for i in view["items"]}
        assert bp_name in names
        assert orphan_name not in names
        row = [i for i in view["items"] if i["biz_project_id"] == bp_id][0]
        assert row["legacy_project_id"] == linked_id
        assert row["resolution"] == "resolved"

        summary = c.get("/api/canonical/convergence", headers=_hdr(auth, t.id)).json()
        assert summary["guessed_links"] == 0
        assert summary["manual_links"] == 1
        assert summary["unresolved"]["project_to_biz_project"] == 1  # orphan


# ----------------------------------------------------------------------
# 32.4 导航 / 32.5 轻量 canonical 域
# ----------------------------------------------------------------------

class TestNavigationAndDomains:

    def test_navigation_hides_cutover_domains(self, client):
        """AM-4：切换完成的域 → legacy 导航对普通用户隐藏（不删页面/路由）。"""
        c, db = client
        auth, t, principal = _setup(c, db, ("bridge.manage",))
        before = c.get("/api/canonical/navigation", headers=_hdr(auth, t.id)).json()
        assert before["hidden_domains"] == []
        c.put("/api/canonical/cutover/product",
              json={"tenant_id": t.id, "enabled": True}, headers=_hdr(auth, t.id))
        after = c.get("/api/canonical/navigation", headers=_hdr(auth, t.id)).json()
        assert after["hidden_domains"] == ["product"]

    def test_canonical_domains_write_and_domain_isolation(self, client):
        """32.5：Product / BidTask / Inquiry 三个轻量域写 + 租户隔离。"""
        c, db = client
        auth, t, principal = _setup(c, db, ("product.write", "task.write", "inquiry.write", "sourcing.write"))
        other = _tenant(db, "t-other-domain")

        product = c.post("/api/canonical/products",
                         json={"tenant_id": t.id, "name": "canonical 设备"},
                         headers=_hdr(auth, t.id)).json()
        spec = c.post(f"/api/canonical/products/{product['id']}/specs",
                      json={"tenant_id": t.id, "spec_name": "吞吐量",
                            "our_value": "10G"}, headers=_hdr(auth, t.id))
        assert spec.status_code == 200, spec.text

        task = c.post("/api/canonical/tasks",
                      json={"tenant_id": t.id, "name": "编制技术方案"},
                      headers=_hdr(auth, t.id))
        assert task.status_code == 200, task.text
        inquiry = c.post("/api/canonical/inquiries",
                         json={"tenant_id": t.id, "question": "是否接受联合体？"},
                         headers=_hdr(auth, t.id))
        assert inquiry.status_code == 200, inquiry.text

        listed = c.get("/api/canonical/products", headers=_hdr(auth, t.id)).json()
        assert listed["count"] == 1 and listed["items"][0]["tenant_id"] == t.id
        # 他租户 rows 不出现在本租户读结果里
        assert c.get("/api/canonical/tasks", headers=_hdr(auth, t.id)).json()["count"] == 1
        assert c.get("/api/canonical/inquiries", headers=_hdr(auth, t.id)).json()["count"] == 1

    def test_missing_product_write_permission_denied_for_domains(self, client):
        c, db = client
        auth, t, principal = _setup(c, db, ())
        assert c.post("/api/canonical/tasks",
                      json={"tenant_id": t.id, "name": "x"}, headers=_hdr(auth, t.id)).status_code == 403
        assert c.post("/api/canonical/inquiries",
                      json={"tenant_id": t.id, "question": "x"},
                      headers=_hdr(auth, t.id)).status_code == 403
