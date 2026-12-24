"""REPAIR-47A-30B — 开标结果审计「跨平面归属 + 事务原子性」验收。

【缺陷一：跨平面外键错配】
``audit_logs.project_id`` 的外键指向 **canonical** ``biz_projects.id``
（``models.py:1478`` + 基线迁移 + 实际 DDL 三方一致），而
``/api/projects/{project_id}`` 的路径 id 属 **legacy** ``projects.id``。
修复前路由把 legacy id 原样写进 ``project_id``：本地实测 ``biz_projects`` 的
1/2 属 tenant 1、legacy ``projects`` 的 1~6 属 tenant 3 —— 同号不是同一实体，
而是**别的租户的项目**；3~6 更是直接外键违例（SQLite 亦强制外键，
``database.py:55-61`` 明确 ``PRAGMA foreign_keys=ON``，不能拿 SQLite 当挡箭牌）。

【缺陷二：两次事务】
两个函数的业务 ``db.commit()`` 早于 ``audit_write(...)``，而后者默认
``commit=True``（``audit_ops.py:42`` → ``observability.py:196-198``），
于是「业务先提交、审计再提交」：审计失败时业务已落库，调用方却收到失败，
重试会造出重复业务数据。命中审计事务守卫 R5。

【修法（方案 A + B）】
``_audit_project_ref`` 只认 ``canonical_entity_links`` 的显式桥接（禁 ID 相等推断），
无桥接时降级为 ``project_id=None`` 并把 ``legacy_project_id`` 写进 ``detail`` 首位；
桥接歧义 / 目标缺失 / 跨租户一律**失败关闭**。事务上改为
``flush()`` → ``audit_write(..., commit=False)`` → 一次 ``db.commit()``。

【证据纪律】
- 所有断言读**数据库最终状态**，不猜返回值；
- 读取走**独立连接**（SQLite 直连文件 / PG 用 psycopg2），绕开应用 Session，
  只能看到真正已提交的行 —— 这是「回滚真的发生了」唯一可信的证据；
- 夹具复刻生产 ``get_db`` 生命周期（每请求一个 Session，``finally: close()``），
  否则未提交行会留在共享 Session 里，令回滚断言失真；
- SQLite 侧显式开启 ``foreign_keys``，与生产连接同一口径；
- 设 ``BID_TEST_PG_URL`` 时同一批用例在真实 PG 上跑（库须一次性，夹具每例 TRUNCATE）。

【诚实边界】
- 本文件证明「该路由在当前数据形态下的行为」，不证明 PG 行锁/并发语义；
- 桥表歧义分支（``len(links) > 1``）在正常数据下被
  ``uq_canonical_link_scope`` 挡住不可达，故以注入方式验证；同时单独验证
  **真实桥通道自己就会拒绝**重复与跨租户（``LinkConflictError`` / ``LinkTenancyError``）。
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

import audit_ops
import canonical_bridge as bridge
import main as app_main
import rbac as rbac_service
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    BidOpeningRecord, BizProject, CanonicalEntityLink, LegacyUserMembership,
    Membership, Project, User,
)
from routers import projects as projects_router

BACKEND = Path(__file__).resolve().parent.parent

#: 设 ``postgresql+psycopg2://user:pwd@host:port/db`` 时在真实 PG 上跑同一批断言。
PG_URL = os.environ.get("BID_TEST_PG_URL", "").strip()

PWD = "123456"
AUDIT_COLS = ("id, tenant_id, user_id, project_id, entity_type, entity_id, "
              "action, detail")


# ----------------------------------------------------------------------
# 夹具：双后端 + 生产同构的会话生命周期 + 独立连接核对
# ----------------------------------------------------------------------
def _reset_pg(tmp_engine) -> None:
    """一次性 PG 库清空重建（DROP SCHEMA 与 FK 依赖无关，且回收 sequence）。"""
    with tmp_engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))


def _enable_sqlite_fk(dbapi_connection, _record) -> None:
    """与 ``database.py:55-61`` 同一口径：SQLite 也强制外键。

    不开这个 PRAGMA，跨平面写错 canonical id 在 SQLite 上不会报错，
    测试就失去发现本缺陷的能力。
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture(scope="module")
def pg_engine():
    """PG 模式：整模块只重建一次 schema；每例隔离由函数级 TRUNCATE 保证。

    局部变量名必须是 ``tmp_engine``：``tests/test_test_isolation.py`` 用文本正则
    扫描「建表 + 变量名为 ``engine``」的写法，注释里出现同样字面量也会被判红。
    """
    tmp_engine = create_engine(PG_URL, poolclass=NullPool)
    _reset_pg(tmp_engine)
    Base.metadata.create_all(bind=tmp_engine)
    yield tmp_engine
    tmp_engine.dispose()


@pytest.fixture()
def ctx(tmp_path, request):
    """每个用例一套干净库 + 一个 TestClient + 一个独立连接读取器。"""
    if PG_URL:
        tmp_engine = request.getfixturevalue("pg_engine")
        with tmp_engine.begin() as conn:
            names = ", ".join(f'"{t}"' for t in Base.metadata.tables)
            conn.execute(text(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE"))
        db_path = None
    else:
        db_path = tmp_path / "r47a30.db"
        tmp_engine = create_engine(
            f"sqlite:///{db_path.as_posix()}",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        event.listen(tmp_engine, "connect", _enable_sqlite_fk)
        Base.metadata.create_all(bind=tmp_engine)

    SessionMaker = sessionmaker(bind=tmp_engine)

    def _override():
        """与生产 ``database.get_db`` 同构：每请求一个 Session，finally close()。

        用 ``lambda: setup_db``（既有测试的写法）会把失败请求里已 flush 未提交的行
        留在测试 Session 中，一旦后续 commit 就被意外写入 —— 回滚断言会假绿。
        """
        request_db = SessionMaker()
        try:
            yield request_db
        finally:
            request_db.close()

    app_main.app.dependency_overrides[get_db] = _override
    client = TestClient(app_main.app, raise_server_exceptions=False)

    setup_db = SessionMaker()
    ids = _seed(setup_db)

    def query(sql: str):
        """独立连接只读：只能看见已提交的行。"""
        if PG_URL:
            import psycopg2
            from sqlalchemy.engine import make_url
            u = make_url(PG_URL)
            conn = psycopg2.connect(host=u.host, port=u.port or 5432,
                                    user=u.username, password=u.password,
                                    dbname=u.database, connect_timeout=5)
            try:
                cur = conn.cursor()
                cur.execute(sql)
                cols = [d[0] for d in cur.description]
                return [dict(zip(cols, row)) for row in cur.fetchall()]
            finally:
                conn.close()
        conn = sqlite3.connect(db_path.as_posix())
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.cursor()
            cur.execute(sql)
            return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def audits():
        return query(f"select {AUDIT_COLS} from audit_logs order by id")

    def records():
        return query("select id, tenant_id, project_id, competitor_name "
                     "from bid_opening_records order by id")

    token = client.post("/api/auth/login",
                        json={"username": "probe", "password": PWD})
    assert token.status_code == 200, token.text
    headers = {"Authorization": f"Bearer {token.json()['token']}",
               "X-Tenant-ID": str(ids.tid)}

    yield SimpleNamespace(client=client, db=setup_db, ids=ids, query=query,
                          audits=audits, records=records, headers=headers,
                          SessionMaker=SessionMaker)

    app_main.app.dependency_overrides.pop(get_db, None)
    setup_db.close()
    if not PG_URL:
        tmp_engine.dispose()


def _seed(db):
    """构造两个租户 + legacy 项目 + canonical 项目 + 可写权限的用户。

    关键数据形态（**复刻本地真实库**，不是随意编号）：
    - legacy ``projects.id == 1`` 属主租户；
    - canonical ``biz_projects.id == 1`` 属**另一租户** —— 同号不同实体；
    - 主租户自己的 canonical 项目 id 必然 != 1。
    因此「审计写 project_id=legacy_id」在跨租户错挂与 FK 违例之间无处可逃。
    """
    rbac_service.ensure_system_rbac(db)

    user = User(username="probe", name="p", role="member",
                password_hash=hash_password(PWD), title="t")
    db.add(user)
    db.commit()
    db.refresh(user)

    # 主租户：带 bid.result 权限（delete 路由的前置门禁）
    main_tenant = tenant_service.create_tenant(db, "t-main", "主租户")
    org = tenant_service.create_organization(db, main_tenant.id, "o-main", "组织")
    principal = tenant_service.create_tenant_user(
        db, main_tenant.id, "u-main", "pw", name="u")
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=main_tenant.id,
                                role_code="member", tenant_user_id=principal.id))
    db.commit()

    role = rbac_service.create_role(db, main_tenant.id, "r-main", "开标权限角色")
    rbac_service.assign_permission_to_role(db, role.id, "bid.result")
    db.add(Membership(tenant_id=main_tenant.id, organization_id=org.id,
                      user_id=principal.id, role_code=role.code))
    db.commit()

    other_tenant = tenant_service.create_tenant(db, "t-other", "他租户")
    db.commit()

    legacy_project = Project(tenant_id=main_tenant.id, name="legacy-项目",
                             project_code="P-1")
    db.add(legacy_project)
    db.commit()
    db.refresh(legacy_project)

    decoy = BizProject(tenant_id=other_tenant.id, name="canonical-他租户同号")
    db.add(decoy)
    db.commit()
    db.refresh(decoy)

    mine = BizProject(tenant_id=main_tenant.id, name="canonical-本租户")
    db.add(mine)
    db.commit()
    db.refresh(mine)

    # 前提自检：没有「同号不同租户」这个形态，本文件的跨平面断言就失去意义。
    assert decoy.id == legacy_project.id, "夹具前提破坏：canonical 与 legacy 未同号"
    assert mine.id != legacy_project.id, "夹具前提破坏：本租户 canonical 与 legacy 同号"

    return SimpleNamespace(
        tid=main_tenant.id, other_tid=other_tenant.id, user_id=user.id,
        tenant_user_id=principal.id, legacy_pid=legacy_project.id,
        decoy_bpid=decoy.id, mine_bpid=mine.id,
    )


# ----------------------------------------------------------------------
# 小工具
# ----------------------------------------------------------------------
def _post_url(ids):
    return f"/api/projects/{ids.legacy_pid}/opening-records"


def _del_url(ids, record_id):
    return f"/api/projects/{ids.legacy_pid}/opening-records/{record_id}"


def _payload(name="对手A", **kw):
    body = {"competitor_name": name}
    body.update(kw)
    return body


def _link(ctx, canonical_id, tenant_id=None, legacy_id=None, **kw):
    """走**真实桥通道**建映射（create_link 内部自校验 + 自提交）。"""
    return bridge.create_link(
        ctx.db, tenant_id or ctx.ids.tid,
        legacy_type="project",
        legacy_id=legacy_id if legacy_id is not None else ctx.ids.legacy_pid,
        canonical_type="biz_project", canonical_id=canonical_id,
        link_source="manual", created_by="fixture",
        principal=SimpleNamespace(id=ctx.ids.tenant_user_id), **kw)


def _raw_link(ctx, canonical_id, tenant_id=None, legacy_id=None, canonical_type="biz_project"):
    """绕过桥服务直插桥表行 —— 只用于**模拟既有脏数据**。

    真实通道拒绝这种行（见 ``test_bridge_itself_refuses_cross_tenant_and_duplicate``），
    所以只能直插；这也是被允许的：我们要验证的是「读到脏数据时路由是否失败关闭」。
    """
    row = CanonicalEntityLink(
        tenant_id=tenant_id or ctx.ids.tid,
        legacy_type="project",
        legacy_id=legacy_id if legacy_id is not None else ctx.ids.legacy_pid,
        canonical_type=canonical_type, canonical_id=canonical_id,
        link_source="manual", created_by="fixture",
        created_at="2026-12-08 00:00",
    )
    ctx.db.add(row)
    ctx.db.commit()
    ctx.db.refresh(row)
    return row


def _make_record(ctx, tenant_id=None, project_id=None, name="既有记录"):
    row = BidOpeningRecord(
        tenant_id=tenant_id or ctx.ids.tid,
        project_id=project_id if project_id is not None else ctx.ids.legacy_pid,
        competitor_name=name, quote_amount=100.0, is_self=False,
    )
    ctx.db.add(row)
    ctx.db.commit()
    ctx.db.refresh(row)
    return row


# ======================================================================
# 1. 正常路径：无映射 → 安全降级，且业务与审计同一事务
# ======================================================================
def test_create_without_mapping_degrades_safely(ctx):
    ids = ctx.ids
    r = ctx.client.post(_post_url(ids), json=_payload(), headers=ctx.headers)

    assert r.status_code == 200, r.text
    records = ctx.records()
    audits = ctx.audits()
    assert len(records) == 1, records
    assert len(audits) == 1, audits

    a = audits[0]
    assert a["entity_type"] == "bid_opening_record"
    assert a["action"] == "create"
    assert a["entity_id"] == records[0]["id"]
    # 降级：不猜映射、不越租户、不写坏外键
    assert a["project_id"] is None, a
    # legacy 归属信息必须保留在 detail 首位（防 500 字截断丢失）
    assert a["detail"].split()[0] == f"legacy_project_id={ids.legacy_pid}", a["detail"]


def test_delete_without_mapping_degrades_safely(ctx):
    ids = ctx.ids
    rec = _make_record(ctx)

    r = ctx.client.delete(_del_url(ids, rec.id), headers=ctx.headers)

    assert r.status_code == 200, r.text
    assert ctx.records() == []
    audits = ctx.audits()
    assert len(audits) == 1, audits
    a = audits[0]
    assert a["action"] == "delete"
    assert a["entity_id"] == rec.id
    assert a["project_id"] is None
    assert a["detail"].split()[0] == f"legacy_project_id={ids.legacy_pid}"


# ======================================================================
# 2. 有合法 canonical 映射 → 写 canonical id，且绝不是「同号即同一实体」
# ======================================================================
def test_create_uses_explicit_mapping_not_id_equality(ctx):
    ids = ctx.ids
    _link(ctx, ids.mine_bpid)

    r = ctx.client.post(_post_url(ids), json=_payload(), headers=ctx.headers)

    assert r.status_code == 200, r.text
    audits = ctx.audits()
    assert len(audits) == 1, audits
    a = audits[0]
    assert a["project_id"] == ids.mine_bpid, a
    assert a["project_id"] != ids.legacy_pid, "仍在用 legacy id 填 canonical 外键"
    assert a["project_id"] != ids.decoy_bpid, "写到了他租户的同号 canonical 项目"
    assert f"legacy_project_id={ids.legacy_pid}" in a["detail"]


def test_delete_uses_explicit_mapping(ctx):
    ids = ctx.ids
    rec = _make_record(ctx)
    _link(ctx, ids.mine_bpid)

    r = ctx.client.delete(_del_url(ids, rec.id), headers=ctx.headers)

    assert r.status_code == 200, r.text
    audits = ctx.audits()
    assert len(audits) == 1, audits
    assert audits[0]["project_id"] == ids.mine_bpid
    assert audits[0]["project_id"] != ids.legacy_pid


# ======================================================================
# 3. 桥接本身拒绝跨租户 / 重复（正常数据下歧义不可达）
# ======================================================================
def test_bridge_itself_refuses_cross_tenant_and_duplicate(ctx):
    ids = ctx.ids

    # 跨租户：canonical 行属他租户 → 桥服务 fail closed
    with pytest.raises(bridge.LinkTenancyError):
        _link(ctx, ids.decoy_bpid)

    # 重复：同 legacy 已有有效同类链 → 冲突
    _link(ctx, ids.mine_bpid)
    with pytest.raises(bridge.LinkConflictError):
        _link(ctx, ids.mine_bpid)

    assert bridge.list_links(ctx.db, ids.tid, legacy_type="project",
                             legacy_id=ids.legacy_pid) != []


# ======================================================================
# 4. 脏数据：跨租户映射 / 目标缺失 / 歧义 → 一律失败关闭
# ======================================================================
def test_cross_tenant_mapping_is_rejected(ctx):
    """桥行指向他租户的 canonical 项目：宁可失败，也不把审计记到别人项目上。"""
    ids = ctx.ids
    _raw_link(ctx, ids.decoy_bpid)          # 直插脏数据，真实通道建不出来

    r = ctx.client.post(_post_url(ids), json=_payload(), headers=ctx.headers)

    assert r.status_code == 500, r.text
    assert ctx.records() == [], "失败关闭时业务行仍被写入了"
    assert ctx.audits() == []


def test_missing_canonical_target_is_rejected(ctx):
    ids = ctx.ids
    _raw_link(ctx, 99999)                   # 指向不存在的 canonical 行

    r = ctx.client.post(_post_url(ids), json=_payload(), headers=ctx.headers)

    assert r.status_code == 500, r.text
    assert ctx.records() == []
    assert ctx.audits() == []


def test_ambiguous_mapping_is_rejected(ctx, monkeypatch):
    """同一 legacy 出现多条有效 biz_project 链 → 歧义，必须拒绝。

    正常数据下被 ``uq_canonical_link_scope`` 挡住，故注入两条链以覆盖防御分支。
    """
    ids = ctx.ids
    fake = [SimpleNamespace(canonical_type="biz_project", canonical_id=ids.mine_bpid),
            SimpleNamespace(canonical_type="biz_project", canonical_id=ids.decoy_bpid)]
    monkeypatch.setattr(bridge, "list_links", lambda *a, **k: fake)

    with pytest.raises(projects_router.AuditProjectMappingError):
        projects_router._audit_project_ref(ctx.db, ids.tid, ids.legacy_pid)

    r = ctx.client.post(_post_url(ids), json=_payload(), headers=ctx.headers)
    assert r.status_code == 500, r.text
    assert ctx.records() == []
    assert ctx.audits() == []


def test_mapping_helper_returns_none_without_links(ctx):
    """直接验证助手的降级契约：无桥接 → (None, 'legacy_project_id=N')。"""
    ids = ctx.ids
    canonical_id, legacy_ref = projects_router._audit_project_ref(
        ctx.db, ids.tid, ids.legacy_pid)
    assert canonical_id is None
    assert legacy_ref == f"legacy_project_id={ids.legacy_pid}"


# ======================================================================
# 5. 原子性：任一环节失败，两侧都不落库
# ======================================================================
def test_audit_write_failure_rolls_back_business_on_create(ctx, monkeypatch):
    def boom(*_a, **_kw):
        raise RuntimeError("模拟审计写入失败")

    monkeypatch.setattr(audit_ops, "audit_write", boom)
    r = ctx.client.post(_post_url(ctx.ids), json=_payload(), headers=ctx.headers)

    assert r.status_code == 500, r.text
    assert ctx.records() == [], "审计失败但业务已提交（修复前的缺陷形态）"
    assert ctx.audits() == []


def test_audit_write_failure_keeps_record_on_delete(ctx, monkeypatch):
    rec = _make_record(ctx)

    def boom(*_a, **_kw):
        raise RuntimeError("模拟审计写入失败")

    monkeypatch.setattr(audit_ops, "audit_write", boom)
    r = ctx.client.delete(_del_url(ctx.ids, rec.id), headers=ctx.headers)

    assert r.status_code == 500, r.text
    assert [x["id"] for x in ctx.records()] == [rec.id], "审计失败但删除已提交"
    assert ctx.audits() == []


def test_failure_after_audit_is_flushed_persists_nothing(ctx, monkeypatch):
    """审计行已 flush 进事务、随后失败 → 业务与审计都不得落库。

    这是「只有一次提交」的最强证据：审计确实写进了事务（走过 helpers 的 flush），
    但因为没有提交，独立连接一条也看不到。
    """
    real = audit_ops.audit_write

    def write_then_fail(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("模拟提交前失败")

    monkeypatch.setattr(audit_ops, "audit_write", write_then_fail)
    r = ctx.client.post(_post_url(ctx.ids), json=_payload(), headers=ctx.headers)

    assert r.status_code == 500, r.text
    assert ctx.records() == []
    assert ctx.audits() == [], "审计在业务回滚后仍然留了下来（两次提交的特征）"


def test_business_insert_failure_writes_no_audit(ctx):
    """真实业务失败（外键违例，非 monkeypatch）：审计一行都不能出现。"""
    from sqlalchemy.exc import IntegrityError

    ids = ctx.ids
    r = ctx.client.post(_post_url(ids), json=_payload(tender_id=999999),
                        headers=ctx.headers)

    assert r.status_code == 500, r.text
    assert ctx.records() == []
    assert ctx.audits() == []

    # 归因自证：失败确实来自 tender_id 外键（否则本用例等于什么都没证明）
    ctx.db.add(BidOpeningRecord(tenant_id=ids.tid, project_id=ids.legacy_pid,
                                tender_id=999999, competitor_name="归因探针"))
    with pytest.raises(IntegrityError):
        ctx.db.commit()
    ctx.db.rollback()


# ======================================================================
# 7. 负向控制：换回「legacy id 原样透传」，断言必须抓到错挂
# ======================================================================
def test_legacy_passthrough_would_be_caught(ctx, monkeypatch):
    """把助手替换成修复前的行为，观察审计确实落到**他租户**的同号项目上。

    这条用例的作用是证明上面那批断言不是恒真：一旦有人把「legacy id 直接写进
    canonical 外键」的旧写法改回来，``test_create_without_mapping_degrades_safely``
    的 ``project_id is None`` 会立刻失败。
    """
    ids = ctx.ids
    monkeypatch.setattr(
        projects_router, "_audit_project_ref",
        lambda _db, _tid, pid: (pid, f"legacy_project_id={pid}"))

    r = ctx.client.post(_post_url(ids), json=_payload(), headers=ctx.headers)

    assert r.status_code == 200, r.text
    audits = ctx.audits()
    assert len(audits) == 1, audits
    # 旧行为：canonical 外键被填成 legacy id，而该号属于别的租户
    assert audits[0]["project_id"] == ids.legacy_pid
    assert audits[0]["project_id"] == ids.decoy_bpid
    # 与修复后的降级契约直接冲突 —— 断言确实在咬这个缺陷
    assert audits[0]["project_id"] is not None


# ======================================================================
# 6. 原有语义保持（输入校验 / 404 / 无幂等）
# ======================================================================
def test_blank_competitor_name_still_400(ctx):
    r = ctx.client.post(_post_url(ctx.ids), json=_payload(name="   "),
                        headers=ctx.headers)

    assert r.status_code == 400, r.text
    assert ctx.records() == []
    assert ctx.audits() == []


def test_delete_missing_record_still_404(ctx):
    r = ctx.client.delete(_del_url(ctx.ids, 999999), headers=ctx.headers)

    assert r.status_code == 404, r.text
    assert ctx.audits() == []


def test_delete_cross_tenant_record_still_404(ctx):
    ids = ctx.ids
    other = _make_record(ctx, tenant_id=ids.other_tid, project_id=ids.legacy_pid)

    r = ctx.client.delete(_del_url(ids, other.id), headers=ctx.headers)

    assert r.status_code == 404, r.text
    assert [x["id"] for x in ctx.records()] == [other.id]
    assert ctx.audits() == []


def test_repeated_create_adds_second_record_and_audit(ctx):
    """无幂等键：重复提交就是第二条记录，各记一次审计（语义未变）。"""
    url, hdrs = _post_url(ctx.ids), ctx.headers

    assert ctx.client.post(url, json=_payload(), headers=hdrs).status_code == 200
    assert ctx.client.post(url, json=_payload(), headers=hdrs).status_code == 200

    records, audits = ctx.records(), ctx.audits()
    assert len(records) == 2
    assert [a["action"] for a in audits] == ["create", "create"]
    assert sorted(a["entity_id"] for a in audits) == sorted(r["id"] for r in records)


def test_repeated_delete_second_time_404(ctx):
    ids = ctx.ids
    rec = _make_record(ctx)

    assert ctx.client.delete(_del_url(ids, rec.id),
                             headers=ctx.headers).status_code == 200
    assert ctx.client.delete(_del_url(ids, rec.id),
                             headers=ctx.headers).status_code == 404

    audits = ctx.audits()
    assert len(audits) == 1, audits
    assert audits[0]["action"] == "delete"
    assert ctx.records() == []
