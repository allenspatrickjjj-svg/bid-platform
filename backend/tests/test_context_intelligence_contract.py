"""Wave2 C-5.6 — Context Intelligence 契约测试（D-14 ⑦）。

锁定 D-14 裁决六项 scope 的全链路契约（缺陷原在面 + 向后兼容面）：

1. **服务层**（TestCacheService）：tenant 构造注入强制 / ``get``+``get_latest``
   诚实空态（无缓存 → None）/ ``put`` upsert 同键刷新（禁重复行）/
   默认 TTL 3600s / **过期 = 读时过滤不 purge**（到期即不存在、行仍在库）/
   跨租户隔离（读与失效双向）/ ``invalidate_project`` 计数语义 /
   **租户绑定会话下禁 bulk delete**（canonical require_legacy_tenant →
   bind_tenant 后 ``query.delete()`` 触发 legacy_tenant_access 的
   do_orm_execute 守卫 → LegacyTenantDenied；ORM 对象级删除回归锁）；
2. **Snapshot Versioning**（TestSnapshotVersioning）：additive 语义——
   存量 ``create_snapshot`` 同 execution 幂等拒绝**保持**（ValueError）/
   版本化入口允许多版本且 snapshot_id 不碰撞（``sha1(tenant:exec:vN)``）/
   ``previous_hash`` 与父版本 ``context_hash`` **完整量纲对齐**（链上可追）/
   存量行后续版本 previous_hash 取其完整 context_hash / 空链 [] /
   链投影字段完整性；
3. **HTTP 治理面**（TestContextHTTPContract）：七端点挂载（D-14 ① repair-and-mount
   静态锁）/ canonical 租户契约（多成员无头 403 / 非成员 404）/
   cache 读诚实空态（miss → hit=false 200；过期经 HTTP 仍 miss）/
   服务层直埋后 hit=true / ``context.cache.manage`` 门禁（未授权 403 且
   零删除 / 未绑定主体 403 fail closed / 授权后 200 + 计数 + 行真删）/
   跨租户 cache 隔离 / history 空链 count=0 + 版本链 previous_hash 对齐 /
   Phase C-3 断裂修复回归锁（snapshot 不存在 404 / execution 空 200——
   原 ``_get_model`` 绝对导入 ImportError 使端点恒 500）。

夹具范式镜像 tests/test_ai_budget_contract.py：内存 SQLite + StaticPool
+ monkeypatch seed.SessionLocal + dependency_overrides，绝不触碰真实库。
"""
from __future__ import annotations

import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from context_intelligence.cache import DEFAULT_TTL_SECONDS, ContextCacheService
from context_intelligence.models import AgentContextSnapshot, ContextCache
from context_intelligence.snapshot import ContextSnapshotManager
from database import Base, get_db
from governance_helpers import auth, bootstrap_platform_admin, create_tenant, login
from legacy_tenant_access import bind_tenant
from models import (
    BizProject,
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
    Tenant,
    TenantUser,
    User,
)

# 服务层注入的确定性时间戳（防真实时钟漂移）
# BP-SEC-POLICY-14：改为动态 UTC 基准（原硬编码 2026-11-15 10:30 + TTL 3600
# 会在当天 11:30 UTC 之后永久过期，属测试时间炸弹）。TTL 语义与断言保持不变。
_T0 = datetime.datetime.now(datetime.UTC).replace(tzinfo=None, microsecond=0) - datetime.timedelta(minutes=1)
_T1 = _T0 + datetime.timedelta(minutes=5)


def _memory_db():
    """隔离内存 SQLite（StaticPool 单连接；绝不触碰真实库）。"""
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    # context_intelligence.models 在模块顶部已导入 → 两张表（agent_context_snapshots
    # / context_cache）注册在同一 Base.metadata 上，create_all 全覆盖。
    Base.metadata.create_all(bind=tmp_engine)
    return tmp_engine, sessionmaker(bind=tmp_engine)


def _seed_tenants(db, *tenant_ids: int) -> None:
    for tid in tenant_ids:
        db.add(Tenant(id=tid, code=f"ctx-{tid}", name=f"上下文租户{tid}"))
    db.commit()


# --------------------------------------------------------------------------- #
# 1. 服务层契约（cache 五语义 + versioning 链 + 租户绑定会话写纪律）
# --------------------------------------------------------------------------- #

@pytest.fixture()
def svc_db():
    tmp_engine, S = _memory_db()
    db = S()
    _seed_tenants(db, 3, 4)
    yield db
    db.close()
    tmp_engine.dispose()


class TestCacheService:

    # ---- 诚实空态 ----

    def test_miss_returns_none_for_get_and_latest(self, svc_db):
        svc = ContextCacheService(svc_db, 3)
        assert svc.get(906, "nope-hash") is None
        assert svc.get_latest(906) is None

    def test_put_then_get_hit_returns_projection(self, svc_db):
        svc = ContextCacheService(svc_db, 3)
        put = svc.put(906, "hash-hit", {"summary": "ok"}, now=_T0)
        assert put["project_id"] == 906
        assert put["context_hash"] == "hash-hit"
        assert put["cached_data"] == {"summary": "ok"}
        assert put["created_at"] == _T0.isoformat()

        got = svc.get(906, "hash-hit", now=_T1)
        assert got is not None
        assert got["cached_data"] == {"summary": "ok"}

    def test_default_ttl_is_3600_seconds(self, svc_db):
        svc = ContextCacheService(svc_db, 3)  # 缺省 ttl
        put = svc.put(906, "hash-ttl", {"v": 1}, now=_T0)
        assert put["expires_at"] == (_T0 + datetime.timedelta(
            seconds=DEFAULT_TTL_SECONDS)).isoformat()
        assert DEFAULT_TTL_SECONDS == 3600

    # ---- 过期 = 读时过滤，不 purge ----

    def test_expired_entry_is_filtered_on_read_but_not_purged(self, svc_db):
        svc = ContextCacheService(svc_db, 3)
        svc.put(906, "hash-exp", {"v": 1}, now=_T0)
        # 边界：now == expires_at 即过期（>= 语义）
        assert svc.get(906, "hash-exp", now=_T0 + datetime.timedelta(
            seconds=DEFAULT_TTL_SECONDS)) is None
        assert svc.get_latest(906, now=_T0 + datetime.timedelta(
            seconds=DEFAULT_TTL_SECONDS + 1)) is None
        # 读时过滤 ≠ 清理：行仍在库（禁定时 purge，D-14 scope ③）
        assert svc_db.query(ContextCache).filter_by(
            context_hash="hash-exp").count() == 1

    def test_get_latest_skips_expired_newest_and_returns_older_alive(self, svc_db):
        """最新条目已过期 → 回退次新未过期（读时过滤的链式回退语义）。"""
        long_ttl = ContextCacheService(svc_db, 3, ttl_seconds=3600)
        short_ttl = ContextCacheService(svc_db, 3, ttl_seconds=60)
        long_ttl.put(906, "hash-old-alive", {"v": "old"}, now=_T0)  # 过期于 T0+3600
        short_ttl.put(906, "hash-new-expired", {"v": "new"},
                      now=_T0 + datetime.timedelta(seconds=30))     # 过期于 T0+90
        latest = long_ttl.get_latest(906, now=_T0 + datetime.timedelta(seconds=120))
        assert latest is not None
        assert latest["context_hash"] == "hash-old-alive"  # 最新已过期 → 回退次新

    # ---- upsert 同键刷新 ----

    def test_upsert_same_key_refreshes_row_without_duplicates(self, svc_db):
        svc = ContextCacheService(svc_db, 3)
        svc.put(906, "hash-ups", {"v": 1}, now=_T0)
        again = svc.put(906, "hash-ups", {"v": 2}, now=_T1)
        rows = svc_db.query(ContextCache).filter_by(context_hash="hash-ups").all()
        assert len(rows) == 1  # UNIQUE(tenant, project, hash) → 同行更新
        assert rows[0].cached_data == {"v": 2}
        assert rows[0].created_at == _T1
        assert again["cached_data"] == {"v": 2}

    # ---- 跨租户隔离 ----

    def test_cross_tenant_isolation_on_read(self, svc_db):
        ContextCacheService(svc_db, 3).put(906, "hash-iso", {"v": 1}, now=_T0)
        other = ContextCacheService(svc_db, 4)
        assert other.get(906, "hash-iso") is None
        assert other.get_latest(906) is None

    # ---- invalidate 语义 ----

    def test_invalidate_project_counts_and_clears_only_that_project(self, svc_db):
        svc = ContextCacheService(svc_db, 3)
        svc.put(906, "hash-p1-a", {"v": 1}, now=_T0)
        svc.put(906, "hash-p1-b", {"v": 2}, now=_T1)
        svc.put(907, "hash-p2", {"v": 3}, now=_T1)
        assert svc.invalidate_project(906) == 2
        assert svc.get(906, "hash-p1-a") is None
        assert svc.get(906, "hash-p1-b") is None
        assert svc.get(907, "hash-p2") is not None  # 他项目不受影响

    def test_invalidate_is_tenant_scoped(self, svc_db):
        ContextCacheService(svc_db, 3).put(906, "hash-x", {"v": 1}, now=_T0)
        assert ContextCacheService(svc_db, 4).invalidate_project(906) == 0
        assert ContextCacheService(svc_db, 3).get(906, "hash-x") is not None

    def test_invalidate_under_tenant_bound_session_uses_orm_delete(self, svc_db):
        """回归锁（#665 实证修复）：租户绑定会话（canonical
        require_legacy_tenant → bind_tenant）下 invalidate 必须走 ORM
        对象级删除——bulk ``query.delete()`` 触发 legacy_tenant_access
        do_orm_execute 守卫（非 select → LegacyTenantDenied），曾使
        HTTP 失效端点恒 500。"""
        svc = ContextCacheService(svc_db, 3)
        svc.put(906, "hash-guard", {"v": 1}, now=_T0)
        svc.put(906, "hash-guard-2", {"v": 2}, now=_T1)
        bind_tenant(svc_db, 3)  # 模拟 HTTP 请求会话绑定
        try:
            assert svc.invalidate_project(906) == 2
        finally:
            svc_db.info.pop("legacy_tenant_id", None)
        assert svc_db.query(ContextCache).count() == 0  # 行真删


class TestSnapshotVersioning:
    """D-14 scope ④：additive 版本化（存量 create_snapshot 语义不变）。"""

    def _mgr(self, db, tenant_id: int = 3) -> ContextSnapshotManager:
        return ContextSnapshotManager(db, tenant_id)

    def test_first_version_has_null_previous_hash(self, svc_db):
        v1 = self._mgr(svc_db).create_versioned_snapshot(
            "exec-v", 906, {"ctx": "a"})
        assert v1["version"] == 1
        assert v1["previous_hash"] is None
        assert len(v1["context_hash"]) == 40  # 完整量纲（非截断）
        assert v1["context_hash_short"] == v1["context_hash"][:8]

    def test_version_chain_previous_hash_aligns_full_hash(self, svc_db):
        mgr = self._mgr(svc_db)
        v1 = mgr.create_versioned_snapshot("exec-chain", 906, {"ctx": "a"})
        v2 = mgr.create_versioned_snapshot("exec-chain", 906, {"ctx": "b"})
        v3 = mgr.create_versioned_snapshot("exec-chain", 906, {"ctx": "c"})
        assert (v1["version"], v2["version"], v3["version"]) == (1, 2, 3)
        # previous_hash 与父版本 context_hash 完整量纲对齐（链上可追）
        assert v2["previous_hash"] == v1["context_hash"]
        assert v3["previous_hash"] == v2["context_hash"]
        assert len(v2["previous_hash"]) == 40

    def test_versioned_snapshot_id_does_not_collide_with_legacy_entry(self, svc_db):
        mgr = self._mgr(svc_db)
        legacy = mgr.create_snapshot("exec-mix", 906, {"ctx": "legacy"})
        versioned = mgr.create_versioned_snapshot("exec-mix", 906, {"ctx": "v2"})
        assert versioned["snapshot_id"] != legacy["snapshot_id"]
        # 存量行视为链上第 1 版（读写口径一致）→ 首个版本化行从 2 起
        assert versioned["version"] == 2
        # 存量行 previous_hash 取其完整 context_hash（非入口返回的短哈希）
        assert versioned["previous_hash"] is not None
        assert len(versioned["previous_hash"]) == 40
        rows = svc_db.query(AgentContextSnapshot).filter_by(
            execution_id="exec-mix").all()
        assert len(rows) == 2  # 同 execution 两行（版本链）
        # 链投影：版本号单调无重复（[1, 2]），previous_hash 链对齐
        chain = mgr.get_version_chain("exec-mix")
        assert [c["version"] for c in chain] == [1, 2]
        assert chain[1]["previous_hash"] == chain[0]["context_hash"]

    def test_legacy_create_snapshot_idempotency_rejection_preserved(self, svc_db):
        """存量入口幂等拒绝语义不改（D-14 scope ④ 边界）。"""
        mgr = self._mgr(svc_db)
        mgr.create_snapshot("exec-idem", 906, {"ctx": "a"})
        with pytest.raises(ValueError):
            mgr.create_snapshot("exec-idem", 906, {"ctx": "a-again"})

    def test_version_chain_projection_is_ordered_with_full_fields(self, svc_db):
        mgr = self._mgr(svc_db)
        mgr.create_versioned_snapshot("exec-proj", 906, {"ctx": "a"})
        mgr.create_versioned_snapshot("exec-proj", 906, {"ctx": "b"})
        chain = mgr.get_version_chain("exec-proj")
        assert [c["version"] for c in chain] == [1, 2]
        for entry in chain:
            assert set(entry) == {"snapshot_id", "version", "previous_hash",
                                  "context_hash", "project_id", "is_complete",
                                  "created_at"}
        assert chain[0]["previous_hash"] is None
        assert chain[1]["previous_hash"] == chain[0]["context_hash"]

    def test_version_chain_empty_for_unknown_execution(self, svc_db):
        assert self._mgr(svc_db).get_version_chain("exec-none") == []

    def test_versioned_snapshots_are_tenant_scoped(self, svc_db):
        ContextSnapshotManager(svc_db, 3).create_versioned_snapshot(
            "exec-tenant", 906, {"ctx": "a"})
        assert ContextSnapshotManager(svc_db, 4).get_version_chain(
            "exec-tenant") == []


# --------------------------------------------------------------------------- #
# 2. HTTP 治理面契约（挂载锁 + canonical 租户契约 + 诚实空态 + RBAC + 修复回归）
# --------------------------------------------------------------------------- #

@pytest.fixture()
def client(monkeypatch):
    tmp_engine, S = _memory_db()
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


# ---- 测试装置（与 tests/test_ai_budget_contract.py 同范式：显式绑定 + 授权） ----

def _make_user(db, username: str, tenant_ids: list[int]) -> User:
    """建用户并同批落 membership（避开 before_flush 守卫抢 id）。"""
    user = User(username=username, name=username, role="member",
                title="契约测试", password_hash=hash_password("123456"))
    db.add(user)
    for tid in tenant_ids:
        db.add(LegacyUserMembership(user=user, tenant_id=tid, role_code="member"))
    db.commit()
    return user


def _bind_principal(db, user: User, tenant_id: int, *,
                    permissions: list[str]) -> TenantUser:
    """显式绑定身份桥 + 经租户自定义角色授予权限（测试装置，禁按名/数字猜）。"""
    rbac_service.ensure_system_rbac(db)
    role_code = f"ctx-{user.username}"

    tu = (db.query(TenantUser)
          .filter(TenantUser.tenant_id == tenant_id,
                  TenantUser.username == f"{user.username}#t{tenant_id}")
          .first())
    if tu is None:
        tu = TenantUser(tenant_id=tenant_id,
                        username=f"{user.username}#t{tenant_id}",
                        name=user.username, password_hash=hash_password("123456"),
                        status="active", title="上下文契约测试")
        db.add(tu)
        db.flush()

    m = (db.query(LegacyUserMembership)
         .filter(LegacyUserMembership.user_id == user.id,
                 LegacyUserMembership.tenant_id == tenant_id)
         .first())
    assert m is not None
    m.tenant_user_id = tu.id
    m.bridge_bound_at = "2026-01-01 00:00"
    m.bridge_bound_by = user.id

    role = (db.query(Role)
            .filter(Role.is_system.is_(False),
                    Role.tenant_id == tenant_id,
                    Role.code == role_code)
            .first())
    if role is None:
        role = rbac_service.create_role(db, tenant_id, role_code, "上下文契约角色")
    for code in permissions:
        try:
            rbac_service.assign_permission_to_role(db, role.id, code)
        except rbac_service.RbacError:
            pass  # 权限已存在，幂等跳过

    mem = (db.query(Membership)
           .filter(Membership.tenant_id == tenant_id,
                   Membership.user_id == tu.id)
           .first())
    if mem is None:
        org = (db.query(Organization)
               .filter(Organization.tenant_id == tenant_id)
               .first())
        if org is None:
            org = Organization(tenant_id=tenant_id, code=f"org-ctx-{tenant_id}",
                               name=f"组织{tenant_id}")
            db.add(org)
            db.flush()
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=tu.id, role_code=role_code))
    else:
        mem.role_code = role_code
    db.commit()
    return tu


def _headers(c, username: str, tenant_id: int | None = None) -> dict:
    h = auth(login(c, username))
    if tenant_id is not None:
        h["X-Tenant-ID"] = str(tenant_id)
    return h


def _setup_member(c, db, tok, username: str, code: str, name: str, *,
                  permissions: list[str]):
    """建租户 + 成员 + 绑定主体 + 授权，返回 (tenant_id, headers)。"""
    tid = create_tenant(c, tok, code, name)
    user = _make_user(db, username, [tid])
    _bind_principal(db, user, tid, permissions=permissions)
    return tid, _headers(c, username, tid)


class TestContextMountContract:
    """D-14 scope ①：repair-and-mount 静态锁（七端点全部注册）。

    验证必须走 ``app.openapi()['paths']``——FastAPI 新版 include_router 为
    惰性挂载（_IncludedRouter 包装），扫 app.routes 会假阴性。
    """

    def test_seven_context_endpoints_registered(self):
        paths = app_main.app.openapi()["paths"]
        expected = [
            "/api/context/projects/{project_id}",
            "/api/context/snapshots/{snapshot_id}",
            "/api/context/snapshots/execution/{execution_id}",
            "/api/context/explain/{execution_id}",
            "/api/context/cache/{project_id}",
            "/api/context/cache/invalidate",
            "/api/context/history/{execution_id}",
        ]
        for path in expected:
            assert path in paths, f"未挂载: {path}"


class TestContextTenantContract:
    """canonical 租户推导契约（require_legacy_tenant + 身份桥 fail closed）。"""

    def test_multi_member_without_header_fails_closed_403(self, client, monkeypatch):
        """多成员用户未指定租户 → 403：歧义不猜（D-06 同型修复锁）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "ctxcta", "上下文租户A")
        tid2 = create_tenant(c, tok, "ctxctb", "上下文租户B")
        _make_user(db, "ctx_multi", [tid1, tid2])

        r = c.get("/api/context/cache/906", headers=auth(login(c, "ctx_multi")))
        assert r.status_code == 403, r.text
        assert "租户" in r.json()["detail"]

    def test_non_member_tenant_header_denied_404(self, client, monkeypatch):
        """指定非成员租户 → 404：不泄露租户存在性。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "ctxctc", "上下文租户C")
        tid2 = create_tenant(c, tok, "ctxctd", "上下文租户D")
        _make_user(db, "ctx_member1", [tid1])

        r = c.get("/api/context/cache/906",
                  headers={**auth(login(c, "ctx_member1")), "X-Tenant-ID": str(tid2)})
        assert r.status_code == 404, r.text
        assert r.json()["detail"] == "租户或资源不存在"


class TestContextCacheHTTPContract:
    """cache 读诚实空态 + invalidate RBAC 门禁 + 跨租户隔离。"""

    def test_cache_miss_returns_honest_empty_200(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _setup_member(c, db, tok, "ctx_miss", "ctxmiss", "上下文MISS",
                                permissions=[])

        r = c.get("/api/context/cache/906", headers=h)
        assert r.status_code == 200, r.text
        assert r.json() == {"project_id": 906, "hit": False}  # 禁伪造命中

    def test_cache_hit_after_service_seed(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "ctx_hit", "ctxhit", "上下文HIT",
                               permissions=[])
        ContextCacheService(db, tid).put(906, "hash-http", {"summary": "s"})

        r = c.get("/api/context/cache/906", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["hit"] is True
        assert body["entry"]["context_hash"] == "hash-http"
        assert body["entry"]["cached_data"] == {"summary": "s"}

    def test_expired_cache_through_http_is_miss(self, client, monkeypatch):
        """过期条目经 HTTP 仍为 miss（读时过滤，禁定时 purge 的替代实证）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "ctx_exp", "ctxexp", "上下文EXP",
                               permissions=[])
        # 埋一条 2020 年写入、TTL 1h 的条目 → 真实 utcnow 下必然过期
        ContextCacheService(db, tid).put(
            906, "hash-old", {"v": 1},
            now=datetime.datetime(2020, 1, 1, 0, 0, 0))

        r = c.get("/api/context/cache/906", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["hit"] is False
        # 行仍在库（读过滤 ≠ 清理）
        assert db.query(ContextCache).filter_by(context_hash="hash-old").count() == 1

    def test_invalidate_requires_cache_manage_permission(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "ctx_noperm", "ctxnoperm", "上下文NOPERM",
                               permissions=[])  # 绑定但零权限
        ContextCacheService(db, tid).put(906, "hash-keep", {"v": 1})

        r = c.post("/api/context/cache/invalidate", headers=h,
                   json={"project_id": 906})
        assert r.status_code == 403, r.text
        assert "context.cache.manage" in r.json()["detail"]
        assert db.query(ContextCache).filter_by(context_hash="hash-keep").count() == 1

    def test_invalidate_unbound_principal_fails_closed_403(self, client, monkeypatch):
        """成员关系未绑定身份桥 → 403（fail closed，绝不数字碰撞越权）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "ctxunb", "上下文UNB")
        _make_user(db, "ctx_unbound", [tid])  # 建成员关系但不绑定 TenantUser
        h = _headers(c, "ctx_unbound", tid)

        r = c.post("/api/context/cache/invalidate", headers=h,
                   json={"project_id": 906})
        assert r.status_code == 403, r.text
        assert "未绑定身份主体" in r.json()["detail"]

    def test_invalidate_with_permission_deletes_through_bound_session(self, client,
                                                                     monkeypatch):
        """授权后 200 + 计数 + 行真删。

        回归锁（#665 实证修复）：经真实 HTTP 流（require_legacy_tenant →
        bind_tenant 绑定会话）执行 invalidate——bulk delete 曾触发
        legacy_tenant_access 守卫使本端点恒 500；ORM 对象级删除后全链贯通。
        """
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "ctx_inv", "ctxinv", "上下文INV",
                               permissions=["context.cache.manage"])
        ContextCacheService(db, tid).put(906, "hash-inv-a", {"v": 1})
        ContextCacheService(db, tid).put(906, "hash-inv-b", {"v": 2})
        ContextCacheService(db, tid).put(907, "hash-inv-c", {"v": 3})

        r = c.post("/api/context/cache/invalidate", headers=h,
                   json={"project_id": 906})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["project_id"] == 906
        assert body["invalidated"] == 2
        assert db.query(ContextCache).filter_by(project_id=906).count() == 0
        assert db.query(ContextCache).filter_by(project_id=907).count() == 1

        # 失效后再读 → 诚实空态
        r = c.get("/api/context/cache/906", headers=h)
        assert r.status_code == 200
        assert r.json()["hit"] is False

    def test_invalidate_non_member_tenant_header_404(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a = create_tenant(c, tok, "ctxinva", "上下文INV-A")
        tid_b = create_tenant(c, tok, "ctxinvb", "上下文INV-B")
        _setup_member(c, db, tok, "ctx_inv_a", "ctxinva1", "上下文INV-A1",
                      permissions=["context.cache.manage"])
        _setup_member(c, db, tok, "ctx_inv_b", "ctxinvb1", "上下文INV-B1",
                      permissions=["context.cache.manage"])
        ContextCacheService(db, tid_b).put(906, "hash-b-keep", {"v": 1})

        # A 冒用 B 的租户头 → 404（非成员）；B 的行不受影响
        r = c.post("/api/context/cache/invalidate",
                   headers={**auth(login(c, "ctx_inv_a")), "X-Tenant-ID": str(tid_b)},
                   json={"project_id": 906})
        assert r.status_code == 404, r.text
        assert db.query(ContextCache).filter_by(context_hash="hash-b-keep").count() == 1

    def test_cross_tenant_cache_isolation(self, client, monkeypatch):
        """A 的缓存 B 不可见（服务层 tenant 强制 + 各自视图独立）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a, h_a = _setup_member(c, db, tok, "ctx_iso_a", "ctxisoa", "上下文ISO-A",
                                   permissions=[])
        tid_b, h_b = _setup_member(c, db, tok, "ctx_iso_b", "ctxisob", "上下文ISO-B",
                                   permissions=[])
        ContextCacheService(db, tid_a).put(906, "hash-iso-a", {"v": "a"})

        assert c.get("/api/context/cache/906", headers=h_a).json()["hit"] is True
        body_b = c.get("/api/context/cache/906", headers=h_b).json()
        assert body_b["hit"] is False  # B 的视图：同一 project_id 下无命中


class TestContextHistoryHTTPContract:
    """history 版本链端点（D-14 scope ⑤）+ Phase C-3 断裂修复回归锁。"""

    def test_history_empty_chain_count_zero(self, client, monkeypatch):
        """无快照的执行仍是合法查询 → count=0（诚实空态，非 404）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _setup_member(c, db, tok, "ctx_hist0", "ctxhist0", "上下文HIST0",
                                permissions=[])

        r = c.get("/api/context/history/exec-none", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["execution_id"] == "exec-none"
        assert body["chain"] == []
        assert body["count"] == 0

    def test_history_version_chain_alignment(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "ctx_hist", "ctxhist", "上下文HIST",
                               permissions=[])
        mgr = ContextSnapshotManager(db, tid)
        v1 = mgr.create_versioned_snapshot("exec-http-chain", 906, {"ctx": "a"})
        v2 = mgr.create_versioned_snapshot("exec-http-chain", 906, {"ctx": "b"})

        r = c.get("/api/context/history/exec-http-chain", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["count"] == 2
        assert [c_["version"] for c_ in body["chain"]] == [1, 2]
        assert body["chain"][1]["previous_hash"] == body["chain"][0]["context_hash"]
        assert body["chain"][1]["previous_hash"] == v1["context_hash"]
        assert body["chain"][0]["snapshot_id"] == v1["snapshot_id"]
        assert body["chain"][1]["snapshot_id"] == v2["snapshot_id"]

    def test_snapshot_not_found_returns_404(self, client, monkeypatch):
        """Phase C-3 断裂修复回归锁：_get_model 绝对导入 ImportError 曾使
        GET /api/context/snapshots/{id} 恒 500（D-14 ① repair）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _setup_member(c, db, tok, "ctx_snap404", "ctxsnap404",
                                "上下文SNAP404", permissions=[])

        r = c.get("/api/context/snapshots/nope", headers=h)
        assert r.status_code == 404, r.text
        assert r.json()["detail"] == "Snapshot not found"

    def test_snapshots_by_execution_empty_200(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _setup_member(c, db, tok, "ctx_snapexec", "ctxsnapexec",
                                "上下文SNAPEXEC", permissions=[])

        r = c.get("/api/context/snapshots/execution/exec-empty", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["execution_id"] == "exec-empty"
        assert body["snapshots"] == []
        assert body["count"] == 0


# --------------------------------------------------------------------------- #
# 3. D-15 — FK 靶可达性（PRAGMA foreign_keys=ON 模拟 PG 强制）+ resolver→cache 写穿
# --------------------------------------------------------------------------- #

def _fk_engine():
    """隔离内存 SQLite + 强制外键（模拟 PG 的 FK 强制语义，关闭 SQLite 盲区）。"""
    from sqlalchemy import event
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    event.listen(tmp_engine, "connect",
                lambda conn, _rec: conn.execute("PRAGMA foreign_keys=ON"))
    # 全部模型注册到同一 Base.metadata（create_all 全覆盖，含 biz_projects）
    import models  # noqa: F401
    Base.metadata.create_all(bind=tmp_engine)
    return tmp_engine, sessionmaker(bind=tmp_engine)


def _seed_canonical(db, *tenant_ids: int) -> None:
    for tid in tenant_ids:
        db.add(Tenant(id=tid, code=f"fk-{tid}", name=f"FK租户{tid}"))
    db.commit()  # 先落租户（FK 父行），再插 canonical 项目——避免 PRAGMA 即时校验乱序
    db.add(BizProject(id=901, tenant_id=3, name="CP1", code="cp1",
                      status="active", created_at="2026-01-01 00:00"))
    db.add(BizProject(id=902, tenant_id=3, name="CP2", code="cp2",
                      status="active", created_at="2026-01-01 00:00"))
    db.commit()


class TestContextCanonicalFKReachability:
    """D-15 裁决实证：project_id FK 靶 = canonical biz_projects.id。

    SQLite 默认不强制 FK（盲区），此处显式 PRAGMA foreign_keys=ON，使以下
    测试在内存库上复现 PG 的 FK 强制语义——证明生产写路径可达 / 不可达边界。
    """

    def test_cache_put_with_valid_canonical_project_succeeds(self):
        tmp_engine, S = _fk_engine()
        db = S()
        _seed_canonical(db, 3, 4)
        ContextCacheService(db, 3).put(901, "hash-ok", {"summary": "ok"})
        assert db.query(ContextCache).filter_by(project_id=901).first() is not None

    def test_cache_put_with_invalid_project_raises_integrity_error(self):
        """无对应 canonical 父行 → FK 违反（PG 等价强制）。证明写路径在生产
        只对合法 canonical 项目可达，杜绝孤儿/伪造 id。"""
        tmp_engine, S = _fk_engine()
        db = S()
        _seed_canonical(db, 3, 4)
        from sqlalchemy import exc as sa_exc
        with pytest.raises(sa_exc.IntegrityError):
            ContextCacheService(db, 3).put(99999, "hash-bad", {"v": 1})

    def test_snapshot_with_valid_canonical_project_succeeds(self):
        tmp_engine, S = _fk_engine()
        db = S()
        _seed_canonical(db, 3, 4)
        mgr = ContextSnapshotManager(db, 3)
        snap = mgr.create_versioned_snapshot("exec-d15", 901, {"ctx": "x"})
        assert snap["project_id"] == 901
        assert db.query(AgentContextSnapshot).filter_by(
            project_id=901).first() is not None


class TestResolverCacheWiring:
    """D-15：resolver→cache 写穿（write-through）端到端实证。

    GET /api/context/projects/{canonical_id} 解析后写入 cache；随后
    GET /api/context/cache/{canonical_id} 命中同一解析上下文。
    """

    def test_resolve_then_cache_hit(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "ctx_wire", "ctxwire",
                               "上下文WIRE", permissions=[])
        bp = BizProject(tenant_id=tid, name="Wire Proj", code="wire-1",
                        status="active", created_at="2026-01-01 00:00")
        db.add(bp)
        db.commit()
        db.refresh(bp)

        # 解析（写穿到 cache）
        r1 = c.get(f"/api/context/projects/{bp.id}", headers=h)
        assert r1.status_code == 200, r1.text
        body = r1.json()
        assert body["project_id"] == bp.id
        assert body["context"]["project"]["id"] == bp.id
        resolved_context = body["context"]

        # 缓存命中：同一解析上下文
        r2 = c.get(f"/api/context/cache/{bp.id}", headers=h)
        assert r2.status_code == 200, r2.text
        cbody = r2.json()
        assert cbody["hit"] is True
        assert cbody["entry"]["project_id"] == bp.id
        assert cbody["entry"]["cached_data"] == resolved_context

    def test_resolve_is_canonical_project_authority(self, client, monkeypatch):
        """解析端以 canonical BizProject 为权威：传入的 project_id 视为
        biz_projects.id；不存在的 canonical 项目 → 404（fail closed，不泄露）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "ctx_auth", "ctxauth",
                               "上下文AUTH", permissions=[])
        r = c.get("/api/context/projects/99999", headers=h)
        assert r.status_code == 403, r.text  # validate_project_access → PermissionError
        assert "not found or access denied" in r.json()["detail"]

