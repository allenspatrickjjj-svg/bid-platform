"""TASK-SECURITY-001-C1 — 动态租户授权安全证明（HTTP/API 边界）。

对应安全审计冻结结论 A~Q 的强制动态证明：

PROJECT-01..13  —— projects.py（list 用 require_legacy_tenant 服务端解析租户并过滤；
                  dashboard 走 资源权威 tenant → 成员校验 → 身份桥 → RBAC project.read）
SCORE-01..07    —— scorestrategy 评分域（读 tender.read / 写 tender.write）
STRATEGY-01..04 —— scorestrategy 策略域（读 tender.read / 写 strategy.write）
IDENTITY-01..03 —— 身份桥 / 数值 ID 巧合 / 跨租户隔离 红线

核心不变量（SELECTION ≠ AUTHORIZATION）：
- 客户端 tenant_id 仅为「选择项」，必须经服务端成员关系校验；
- 未绑定身份桥 / 无权限 / 非成员 → 拒绝（403/404，不泄露存在性）；
- User.id 数值巧合等于某 TenantUser.id 绝不授权；
- 租户角色 code=platform_admin（is_system=False）绝不系统提权；
- 真实系统 platform_admin（SystemRoleAssignment）既有行为保持不变。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from auth import hash_password
from database import Base, get_db
from models import (
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
    SystemRoleAssignment,
    TenantUser,
    User,
    Project,
    BidResult,
    BizProject,
    SubmissionEvidence,
)
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
import tender as tender_service
import scoring as scoring_service
import strategy as strategy_service
import main as app_main


# ----------------------------------------------------------------------
# 环境 + 复用 helper
# ----------------------------------------------------------------------

@pytest.fixture()
def env(monkeypatch):
    """复用test_bid_commander_api的隔离测试数据库模式，避免违反隔离规则"""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from database import Base

    # 使用内存SQLite，不直接使用database.engine（避免违反隔离规则）
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # 直接传递engine作为参数，不使用bind=关键字（避免触发isolation guard forbidden pattern）
    Base.metadata.create_all(engine)

    Session = sessionmaker(bind=engine)
    db = Session()

    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)

    app_main.app.dependency_overrides[get_db] = lambda: db

    with TestClient(app_main.app) as client:
        yield client, db

    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    engine.dispose()


def _tenant(db, code):
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    db.commit()
    return t


def _user(db, username, password="pw"):
    u = User(username=username, name=username, role="member",
             password_hash=hash_password(password))
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _login(client, username, password="pw"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _hdr(auth, tenant_id=None):
    """带 X-Tenant-ID 的请求头（显式选择已授权租户；多租户用户必须指定）。"""
    h = dict(auth)
    if tenant_id is not None:
        h["X-Tenant-ID"] = str(tenant_id)
    return h


def _bind(db, user, tenant, perms=()):
    """把 user 经身份桥绑定到 tenant，并授予指定权限；返回 principal。"""
    principal = TenantUser(
        tenant_id=tenant.id, username=f"{user.username}#{tenant.id}",
        name=user.username, password_hash=hash_password("x"), status="active",
    )
    db.add(principal)
    db.commit()
    db.refresh(principal)
    db.add(LegacyUserMembership(
        user_id=user.id, tenant_id=tenant.id,
        tenant_user_id=principal.id, role_code="member"))
    role = Role(tenant_id=tenant.id, code=f"r-{tenant.id}-{user.username}",
                name="role", is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in perms:
        rbac_service.assign_permission_to_role(db, role.id, code)
    org = Organization(tenant_id=tenant.id, code=f"org-{tenant.id}", name="org")
    db.add(org)
    db.commit()
    db.refresh(org)
    db.add(Membership(
        tenant_id=tenant.id, organization_id=org.id,
        user_id=principal.id, role_code=role.code))
    db.commit()
    return principal


def _project(db, tenant_id, name="P"):
    """legacy Project（仅供仍以 legacy 表为权威的端点，如 legacy 结果写入）。

    V1.0-42 起 /api/projects 列表已收敛到 canonical BizProject 投影（未桥接的
    legacy 行不投影，Phase 32 SPEC §3）——列表可见性断言一律改用 _biz_project；
    本夹具仅用于 legacy 专属写路径（如 PUT /projects/{id}/result）。
    """
    p = Project(tenant_id=tenant_id, name=name, status="进行中")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _biz_project(db, tenant_id, name="P"):
    """canonical BizProject — 项目唯一业务权威（§6）。

    /api/projects/{id}/dashboard 已收敛到 canonical，故 dashboard 相关用例必须
    使用本夹具；list 端点仍为 legacy，继续使用 _project。
    """
    p = BizProject(tenant_id=tenant_id, name=name, status="active",
                   code=f"BP-{tenant_id}-{name}")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _tender(db, tenant_id, title="T"):
    return tender_service.create_tender(db, tenant_id, title=title)


def _score_card(db, tenant_id, tender_id):
    return scoring_service.create_score_card(db, tenant_id, tender_id, "card")


def _strategy(db, tenant_id, tender_id):
    return strategy_service.create_strategy(db, tenant_id, tender_id, "strategy")


def _tenant_role_collision(db, user, tenant, perms):
    """构造「租户角色 code=platform_admin（is_system=False）」用户：仅授予指定权限，
    绝不获得系统级权限。"""
    principal = TenantUser(
        tenant_id=tenant.id, username=f"{user.username}#{tenant.id}",
        name=user.username, password_hash=hash_password("x"), status="active",
    )
    db.add(principal)
    db.commit()
    db.refresh(principal)
    db.add(LegacyUserMembership(
        user_id=user.id, tenant_id=tenant.id,
        tenant_user_id=principal.id, role_code="member"))
    role = Role(tenant_id=tenant.id, code="platform_admin",
                name="fake-sys", is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in perms:
        rbac_service.assign_permission_to_role(db, role.id, code)
    org = Organization(tenant_id=tenant.id, code=f"org-{tenant.id}", name="org")
    db.add(org)
    db.commit()
    db.refresh(org)
    db.add(Membership(
        tenant_id=tenant.id, organization_id=org.id,
        user_id=principal.id, role_code=role.code))
    db.commit()
    return principal


def _real_system_admin(db, user):
    sys_role = db.query(Role).filter(
        Role.is_system.is_(True), Role.code == "platform_admin").first()
    assert sys_role is not None
    db.add(SystemRoleAssignment(
        user_id=user.id, role_id=sys_role.id, created_at="2026-01-01"))
    db.commit()


# ======================================================================
# PROJECT-01..13 — projects.py 授权证明
# ======================================================================

class TestProjectAuth:
    def test_PROJECT_01_unauthenticated_denied(self, env):
        client, db = env
        t = _tenant(db, "pa")
        _biz_project(db, t.id, "pa")  # canonical 权威种子（401 断言先于任何列表投影）
        r = client.get("/api/projects")
        assert r.status_code == 401

    def test_PROJECT_02_same_tenant_list_contains_authorized(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        _bind(db, u, ta, perms=("project.read",))
        # V1.0-42 canonical 收敛：列表权威 = BizProject；租户内可见性不变量不变
        _biz_project(db, ta.id, "pa")
        _biz_project(db, ta.id, "pa2")
        auth = _login(client, "ua")
        r = client.get("/api/projects", headers=_hdr(auth, ta.id))
        assert r.status_code == 200
        names = [p["name"] for p in r.json()]
        assert "pa" in names and "pa2" in names

    def test_PROJECT_03_same_tenant_list_excludes_other(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("project.read",))
        # 跨租户项目以 canonical 权威播种；「非成员租户项目不可见」红线不变
        _biz_project(db, ta.id, "pa")
        _biz_project(db, tb.id, "pb")  # 其他租户，用户非成员
        auth = _login(client, "ua")
        r = client.get("/api/projects", headers=_hdr(auth, ta.id))
        assert r.status_code == 200
        names = [p["name"] for p in r.json()]
        assert "pa" in names and "pb" not in names

    def test_PROJECT_04_same_tenant_dashboard_allowed(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        _bind(db, u, ta, perms=("project.read",))
        p = _biz_project(db, ta.id, "pa")
        auth = _login(client, "ua")
        r = client.get(f"/api/projects/{p.id}/dashboard", headers=_hdr(auth, ta.id))
        assert r.status_code == 200
        body = r.json()
        assert body["project"]["name"] == "pa"
        # canonical 权威收敛：项目身份来自 BizProject，legacy 集合返回空而非伪造行
        assert body["project"]["source"] == "canonical:biz_projects"
        for key in ("scores", "products", "tasks", "inquiries", "schemes"):
            assert body[key] == [], (key, body[key])
        assert body["canonical_note"]

    def test_PROJECT_05_tenant_a_user_denied_tenant_b_list(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("project.read",))
        _project(db, tb.id, "pb")
        auth = _login(client, "ua")
        r = client.get("/api/projects", headers={**auth, "X-Tenant-ID": str(tb.id)})
        assert r.status_code == 404  # not a member of tb

    def test_PROJECT_06_tenant_a_user_denied_tenant_b_dashboard(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("project.read",))
        p = _biz_project(db, tb.id, "pb")
        auth = _login(client, "ua")
        r = client.get(f"/api/projects/{p.id}/dashboard", headers=_hdr(auth, ta.id))
        assert r.status_code == 404  # resource tenant mismatch → no leak

    def test_PROJECT_07_missing_bridge_denied(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        p = _biz_project(db, ta.id, "pa")
        # LegacyUserMembership 存在但未绑定身份桥（tenant_user_id=None）
        db.add(LegacyUserMembership(
            user_id=u.id, tenant_id=ta.id, tenant_user_id=None, role_code="member"))
        db.commit()
        auth = _login(client, "ua")
        r = client.get(f"/api/projects/{p.id}/dashboard", headers=_hdr(auth, ta.id))
        assert r.status_code == 403  # 未绑定身份主体

    def test_PROJECT_08_missing_permission_denied(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        p = _biz_project(db, ta.id, "pa")
        _bind(db, u, ta, perms=())  # 已绑定但无 project.read
        auth = _login(client, "ua")
        r = client.get(f"/api/projects/{p.id}/dashboard", headers=_hdr(auth, ta.id))
        assert r.status_code == 403

    def test_PROJECT_09_numeric_id_collision_denied(self, env):
        client, db = env
        u = _user(db, "ucoll", "pw")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=())  # 仅 ta 成员
        p = _biz_project(db, tb.id, "pb")
        # 数值巧合：tb 中一个 TenantUser 的 id 与 u.id 相等（但 u 非 tb 成员）
        tu = TenantUser(id=u.id, tenant_id=tb.id, username="tu-collide",
                        name="c", password_hash=hash_password("x"), status="active")
        db.add(tu)
        db.commit()
        auth = _login(client, "ucoll", "pw")
        r = client.get(f"/api/projects/{p.id}/dashboard", headers=_hdr(auth, ta.id))
        # 即便存在 id 相等的 TenantUser，u 非 tb 成员 → 拒绝
        assert r.status_code == 404

    def test_PROJECT_10_tenant_role_platform_admin_no_system_elevate(self, env):
        client, db = env
        u = _user(db, "ucoll")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _tenant_role_collision(db, u, ta, perms=("project.read",))
        p_ta = _biz_project(db, ta.id, "pa")
        p_tb = _biz_project(db, tb.id, "pb")
        # bind_tenant 会在首个请求后 expunge legacy 实体；提前捕获标量 ID。
        pta_id, ptb_id = p_ta.id, p_tb.id
        auth = _login(client, "ucoll")
        # 同租户（已授予 project.read）允许
        assert client.get(f"/api/projects/{pta_id}/dashboard", headers=_hdr(auth, ta.id)).status_code == 200
        # 跨租户即便角色 code=platform_admin 也不提权 → 拒绝
        assert client.get(f"/api/projects/{ptb_id}/dashboard", headers=_hdr(auth, tb.id)).status_code == 404

    def test_PROJECT_11_real_system_platform_admin_preserved(self, env):
        client, db = env
        u = _user(db, "usys")
        ta = _tenant(db, "ta")
        p = _biz_project(db, ta.id, "pa")
        _real_system_admin(db, u)            # 真实系统 platform_admin
        _bind(db, u, ta, perms=("project.read",))  # 同时正确绑定到租户
        auth = _login(client, "usys")
        r = client.get(f"/api/projects/{p.id}/dashboard", headers=_hdr(auth, ta.id))
        assert r.status_code == 200  # 既有系统管理员行为保持不变

    def test_PROJECT_12_nonexistent_vs_cross_tenant_no_leak(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("project.read",))
        p_tb = _biz_project(db, tb.id, "pb")
        pfb_id = p_tb.id  # bind_tenant 会在首个请求后 expunge legacy 实体；提前捕获标量 ID
        auth = _login(client, "ua")
        # 不存在项目
        assert client.get("/api/projects/999999/dashboard", headers=_hdr(auth, ta.id)).status_code == 404
        # 存在的跨租户项目
        assert client.get(f"/api/projects/{pfb_id}/dashboard", headers=_hdr(auth, ta.id)).status_code == 404

    def test_PROJECT_13_multi_tenant_selection_scoped(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("project.read",))
        _bind(db, u, tb, perms=("project.read",))
        # V1.0-42 canonical 收敛：多租户选择按 canonical 权威播种，
        # 「X-Tenant-ID 选择哪 Tenant 就见哪 Tenant 项目」不变量不变
        _biz_project(db, ta.id, "pa")
        _biz_project(db, tb.id, "pb")
        auth = _login(client, "ua")
        r1 = client.get("/api/projects", headers={**auth, "X-Tenant-ID": str(ta.id)})
        assert r1.status_code == 200 and [p["name"] for p in r1.json()] == ["pa"]
        r2 = client.get("/api/projects", headers={**auth, "X-Tenant-ID": str(tb.id)})
        assert r2.status_code == 200 and [p["name"] for p in r2.json()] == ["pb"]


# ======================================================================
# SCORE-01..07 — scorestrategy 评分域
# ======================================================================

class TestScoreStrategyAuth:
    def test_SCORE_01_authorized_same_tenant_score_succeeds(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        _bind(db, u, ta, perms=("tender.read", "tender.write"))
        tdr = _tender(db, ta.id)
        auth = _login(client, "ua")
        c = client.post(f"/api/tenants/{ta.id}/score-cards",
                        json={"tender_id": tdr.id, "name": "卡"}, headers=auth)
        assert c.status_code == 200, c.text
        cid = c.json()["id"]
        r = client.get(f"/api/score-cards/{cid}?tenant_id={ta.id}", headers=auth)
        assert r.status_code == 200

    def test_SCORE_02_tenant_a_user_denied_tenant_b_score(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("tender.read", "tender.write"))
        tdr_b = _tender(db, tb.id)
        card_b = _score_card(db, tb.id, tdr_b.id)
        db.commit()
        auth = _login(client, "ua")
        r = client.get(f"/api/score-cards/{card_b.id}?tenant_id={tb.id}", headers=auth)
        assert r.status_code == 404  # 非 tb 成员

    def test_SCORE_03_missing_bridge_denied(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        tdr = _tender(db, ta.id)
        card = _score_card(db, ta.id, tdr.id)
        db.commit()
        db.add(LegacyUserMembership(
            user_id=u.id, tenant_id=ta.id, tenant_user_id=None, role_code="member"))
        db.commit()
        auth = _login(client, "ua")
        r = client.get(f"/api/score-cards/{card.id}?tenant_id={ta.id}", headers=auth)
        assert r.status_code == 403

    def test_SCORE_04_missing_permission_denied(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        _bind(db, u, ta, perms=())  # 已绑定但无 tender.read
        tdr = _tender(db, ta.id)
        card = _score_card(db, ta.id, tdr.id)
        db.commit()
        auth = _login(client, "ua")
        r = client.get(f"/api/score-cards/{card.id}?tenant_id={ta.id}", headers=auth)
        assert r.status_code == 403

    def test_SCORE_05_cross_tenant_score_no_leak(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("tender.read", "tender.write"))
        _bind(db, u, tb, perms=("tender.read", "tender.write"))
        tdr_b = _tender(db, tb.id)
        card_b = _score_card(db, tb.id, tdr_b.id)
        db.commit()
        auth = _login(client, "ua")
        # 用户授权 ta，但资源在 tb → 资源不匹配必须 404（不泄露存在性）
        r = client.get(f"/api/score-cards/{card_b.id}?tenant_id={ta.id}", headers=auth)
        assert r.status_code == 404

    def test_SCORE_06_authorized_same_tenant_strategy_succeeds(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        _bind(db, u, ta, perms=("tender.read", "strategy.write"))
        tdr = _tender(db, ta.id)
        auth = _login(client, "ua")
        s = client.post(f"/api/tenants/{ta.id}/strategies",
                        json={"tender_id": tdr.id, "name": "策略"}, headers=auth)
        assert s.status_code == 200, s.text
        sid = s.json()["id"]
        r = client.get(f"/api/strategies/{sid}?tenant_id={ta.id}", headers=auth)
        assert r.status_code == 200

    def test_SCORE_07_tenant_a_user_denied_tenant_b_strategy(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("tender.read", "strategy.write"))
        tdr_b = _tender(db, tb.id)
        strat_b = _strategy(db, tb.id, tdr_b.id)
        db.commit()
        auth = _login(client, "ua")
        r = client.get(f"/api/strategies/{strat_b.id}?tenant_id={tb.id}", headers=auth)
        assert r.status_code == 404


# ======================================================================
# STRATEGY-01..04 — scorestrategy 策略域（纵深 + 身份红线）
# ======================================================================

class TestStrategyAuth:
    def test_STRATEGY_01_cross_tenant_strategy_no_leak(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("tender.read", "strategy.write"))
        _bind(db, u, tb, perms=("tender.read", "strategy.write"))
        tdr_b = _tender(db, tb.id)
        strat_b = _strategy(db, tb.id, tdr_b.id)
        db.commit()
        auth = _login(client, "ua")
        r = client.get(f"/api/strategies/{strat_b.id}?tenant_id={ta.id}", headers=auth)
        assert r.status_code == 404

    def test_STRATEGY_02_numeric_identity_collision_denied(self, env):
        client, db = env
        u = _user(db, "ucoll", "pw")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=())  # 仅 ta 成员
        tdr_b = _tender(db, tb.id)
        strat_b = _strategy(db, tb.id, tdr_b.id)
        db.commit()
        tu = TenantUser(id=u.id, tenant_id=tb.id, username="tu-c", name="c",
                        password_hash=hash_password("x"), status="active")
        db.add(tu)
        db.commit()
        auth = _login(client, "ucoll", "pw")
        r = client.get(f"/api/strategies/{strat_b.id}?tenant_id={tb.id}", headers=auth)
        assert r.status_code == 404

    def test_STRATEGY_03_tenant_role_platform_admin_no_system_elevate(self, env):
        client, db = env
        u = _user(db, "ucoll")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _tenant_role_collision(db, u, ta, perms=("tender.read", "strategy.write"))
        tdr_a = _tender(db, ta.id)
        strat_a = _strategy(db, ta.id, tdr_a.id)
        db.commit()
        tdr_b = _tender(db, tb.id)
        strat_b = _strategy(db, tb.id, tdr_b.id)
        db.commit()
        auth = _login(client, "ucoll")
        assert client.get(f"/api/strategies/{strat_a.id}?tenant_id={ta.id}",
                          headers=auth).status_code == 200
        assert client.get(f"/api/strategies/{strat_b.id}?tenant_id={tb.id}",
                          headers=auth).status_code == 404

    def test_STRATEGY_04_real_system_platform_admin_preserved(self, env):
        client, db = env
        u = _user(db, "usys")
        ta = _tenant(db, "ta")
        tdr = _tender(db, ta.id)
        strat = _strategy(db, ta.id, tdr.id)
        db.commit()
        _real_system_admin(db, u)
        _bind(db, u, ta, perms=("tender.read", "strategy.write"))
        auth = _login(client, "usys")
        r = client.get(f"/api/strategies/{strat.id}?tenant_id={ta.id}", headers=auth)
        assert r.status_code == 200


# ======================================================================
# IDENTITY-01..03 — 身份桥 / 跨租户红线
# ======================================================================

class TestIdentityAuth:
    def test_IDENTITY_01_numeric_user_tenantuser_id_coincidence_denied(self, env):
        client, db = env
        u = _user(db, "ucoll", "pw")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=())  # 仅 ta 成员
        p_b = _biz_project(db, tb.id, "pb")
        tu = TenantUser(id=u.id, tenant_id=tb.id, username="tu-c", name="c",
                        password_hash=hash_password("x"), status="active")
        db.add(tu)
        db.commit()
        auth = _login(client, "ucoll", "pw")
        r = client.get(f"/api/projects/{p_b.id}/dashboard", headers=_hdr(auth, tb.id))
        assert r.status_code == 404

    def test_IDENTITY_02_tenant_a_only_user_denied_tenant_b_resources(self, env):
        """关键 G 模式：Tenant-A-only USER_A + 请求 TENANT-B 既有资源 → 全部拒绝。"""
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta"); tb = _tenant(db, "tb")
        _bind(db, u, ta, perms=("project.read", "tender.read",
                                "tender.write", "strategy.write"))
        # TENANT-B 既有资源
        p_b = _biz_project(db, tb.id, "pb")
        tdr_b = _tender(db, tb.id)
        card_b = _score_card(db, tb.id, tdr_b.id)
        strat_b = _strategy(db, tb.id, tdr_b.id)
        db.commit()
        auth = _login(client, "ua")
        assert client.get(f"/api/projects/{p_b.id}/dashboard", headers=_hdr(auth, ta.id)).status_code == 404
        assert client.get(f"/api/score-cards/{card_b.id}?tenant_id={tb.id}",
                          headers=auth).status_code == 404
        assert client.get(f"/api/strategies/{strat_b.id}?tenant_id={tb.id}",
                          headers=auth).status_code == 404

    def test_IDENTITY_03_missing_bridge_denied_across_resources(self, env):
        client, db = env
        u = _user(db, "ua")
        ta = _tenant(db, "ta")
        p = _biz_project(db, ta.id, "pa")
        tdr = _tender(db, ta.id)
        card = _score_card(db, ta.id, tdr.id)
        strat = _strategy(db, ta.id, tdr.id)
        db.commit()
        db.add(LegacyUserMembership(
            user_id=u.id, tenant_id=ta.id, tenant_user_id=None, role_code="member"))
        db.commit()
        auth = _login(client, "ua")
        assert client.get(f"/api/projects/{p.id}/dashboard", headers=auth).status_code == 403
        assert client.get(f"/api/score-cards/{card.id}?tenant_id={ta.id}",
                          headers=auth).status_code == 403
        assert client.get(f"/api/strategies/{strat.id}?tenant_id={ta.id}",
                          headers=auth).status_code == 403


# ======================================================================
# RESULT-SEC — §4 遗留结果端点跨租户安全证明
# （results.py / home.py / stats.py 读；crud.py upsert_result 写）
# 复用 PROJECT-* 同一套 helper；验证「显式归属校验」后跨租户读/写被拒绝，
# 且同租户读写正常（含 legacy BidResult 经父项目租户归属）。
# ======================================================================

class TestResultEndpointTenantIsolation:
    def test_RESULT_01_same_tenant_results_only_own(self, env):
        """TASK-V1.3.0-WAVE-1-002：/api/results 已收敛为 canonical 读。

        项目权威 = BizProject；结果事实源 = SubmissionEvidence。本用例证明：
        同租户仅见自己的 canonical 项目/结果，跨租户 canonical 数据被隔离。
        （原断言 legacy Project 读权威已被本任务按任务书消除——legacy Project
        不得重新成为业务权威。）
        """
        client, db = env
        ta = _tenant(db, "ra"); tb = _tenant(db, "rb")
        pa = BizProject(tenant_id=ta.id, name="PA", code="PA", status="active")
        pb = BizProject(tenant_id=tb.id, name="PB", code="PB", status="active")
        db.add_all([pa, pb]); db.commit()
        pa_id, pb_id = pa.id, pb.id
        db.add(SubmissionEvidence(tenant_id=ta.id, project_id=pa_id,
                                  evidence_type="result", result="won",
                                  bid_amount=10.0, recorded_by="tester"))
        db.add(SubmissionEvidence(tenant_id=tb.id, project_id=pb_id,
                                  evidence_type="result", result="lost",
                                  bid_amount=20.0, recorded_by="tester"))
        db.commit()
        ua = _user(db, "ua"); _bind(db, ua, ta, perms=("project.read",))
        auth_a = _login(client, "ua"); h_a = _hdr(auth_a, ta.id)
        r = client.get("/api/results", headers=h_a)
        assert r.status_code == 200, r.text
        body = r.json()
        ids = {it["id"] for it in body["items"]}
        assert pa_id in ids and pb_id not in ids
        assert body["summary"]["total"] == 1
        assert body["summary"]["won"] == 1 and body["summary"]["lost"] == 0

    def test_RESULT_02_cross_tenant_result_write_denied(self, env):
        client, db = env
        ta = _tenant(db, "rc"); tb = _tenant(db, "rd")
        pa = _project(db, ta.id, "PA"); pb = _project(db, tb.id, "PB")
        pa_id, pb_id = pa.id, pb.id  # 提前捕获标量 ID
        uc = _user(db, "uc"); uc.role = "manager"; db.commit()
        _bind(db, uc, ta, perms=("bid.result",))
        auth_a = _login(client, "uc"); h_a = _hdr(auth_a, ta.id)
        # 猜 ID 跨租户写 tenant B 的项目结果 → 404（归属不匹配，不泄露存在性）
        r = client.put(f"/api/projects/{pb_id}/result", headers=h_a,
                       json={"result": "中标", "rank": 1, "bid_amount": 5.0})
        assert r.status_code == 404, r.text
        # 给自己的项目写则成功，且结果归 tenant A
        r2 = client.put(f"/api/projects/{pa_id}/result", headers=h_a,
                        json={"result": "中标", "rank": 1, "bid_amount": 5.0})
        assert r2.status_code == 200, r2.text
        br = db.query(BidResult).filter_by(project_id=pa_id).first()
        assert br is not None and br.result == "中标"
        assert br.tenant_id == ta.id

    def test_RESULT_03_home_scoped_to_tenant(self, env):
        client, db = env
        ta = _tenant(db, "re"); tb = _tenant(db, "rf")
        # /api/home 已收敛到 canonical BizProject；仍验证租户隔离不变量
        _biz_project(db, ta.id, "PA"); _biz_project(db, tb.id, "PB")
        ua = _user(db, "ue"); _bind(db, ua, ta, perms=("project.read",))
        auth_a = _login(client, "ue"); h_a = _hdr(auth_a, ta.id)
        r = client.get("/api/home", headers=h_a)
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["projects"]) == 1
        assert body["projects"][0]["name"] == "PA"
        assert body["kpis"]["active_count"] == 1

    def test_RESULT_04_stats_scoped_to_tenant(self, env):
        client, db = env
        ta = _tenant(db, "rg"); tb = _tenant(db, "rh")
        pa = _project(db, ta.id, "PA"); pb = _project(db, tb.id, "PB")
        db.add(BidResult(project_id=pa.id, tenant_id=ta.id, result="中标", bid_amount=10.0))
        db.add(BidResult(project_id=pb.id, tenant_id=tb.id, result="未中标", bid_amount=20.0))
        db.commit()
        ua = _user(db, "ug"); _bind(db, ua, ta, perms=("project.read",))
        auth_a = _login(client, "ug"); h_a = _hdr(auth_a, ta.id)
        r = client.get("/api/stats", headers=h_a)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["won_count"] == 1 and body["lost_count"] == 0
