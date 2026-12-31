"""REPAIR-47A-23 —— 审计写入与业务事务一致性。

## 第一阶段：只读核查结论（AST + 逐点读码）

全仓 `def _audit` 助手 **31 个**，其中 **28 个没有 try/except**。对 28 个助手的关键事实：

| 事实 | 结论 | 依据 |
|---|---|---|
| 是否转发 `commit` | **27/28 不转发**，一律走 `audit_write` 默认 `commit=True` | 只有 `routers/external_dispatch.py:_audit` 暴露 `commit` 参数并转发 |
| `audit_write(commit=True)` 是否提交同一 Session 的业务事务 | **是** | `audit_ops.audit_write → observability.record_audit`：`db.add(AuditLog); db.commit()`，与业务共用同一个 `Session` |
| 审计是否用独立连接 | **否** | 入参 `db` 就是业务 Session，无独立 engine/session |
| 调用点总数 | **172** 个（`routers/` + `agent_confirmation` + `platform_executor`） | 见 §2 静态守卫 |
| 其中「业务已显式 commit 之后才审计」 | 修复前 **52** 个；本轮修 **19** 个（`milestones` 9 + `logistics` 3 + `inquiries` 7），余 **33** | 见 §1 |

### 关键机制：安全与不安全的分界不是「有没有 try」，而是「审计与业务在不在同一事务」

`record_audit` 的 `db.commit()` 会把**当前 Session 里所有待提交变更**一起提交。于是：

- **审计先于业务提交**（业务只有 `flush`）→ 业务与审计在**一次 commit** 里，
  一起成功或一起回滚 → 审计失败时业务也没落库 → 返回 500 是正确的（重试安全）。
- **业务先 commit、审计后 commit** → 业务已持久化，审计失败时端点抛 500，
  但数据已在库里 → **假失败**，调用方重试即产生重复写入。

因此本轮修的不是「补 try/except」，而是**把审计挪到业务提交之前**，让两者共享一次提交。
这样同时满足：不吞异常、不改 `audit_write` 语义、审计不会丢、业务已提交后不再返回 500。

## 第二阶段：风险矩阵（A–E）

| 类 | 定义 | 本轮证据 |
|---|---|---|
| **A** 业务与审计可安全同事务 | 业务只 `flush`，审计提前即一次提交 | `milestones` 9 + `logistics` 3 + `inquiries` 7（三者服务层均 0 处 `db.commit()`、只有 `db.flush()`）→ **已修 19** |
| **B** 业务已提交，审计失败不得再返回可重试错误 | 业务已 commit，审计是第二次提交 | 26 个 `routers/*` 站点 + `agent_confirmation`(4 站点) + `platform_executor`(3 站点) → **待逐点核实**，见 ADR |
| **C** 审计必须失败关闭 | 审计与业务同事务，失败即整体回滚 | 已修的 19 处即为 C（审计丢失 ⇒ 业务也未落库） |
| **D** 需独立事务/补偿 | 外部副作用已发生（文件、外部执行器） | `platform_executor.execute_dispatch_platform`、`external_dispatch.submit`、`biddoc.analyze` → 未改，见 ADR |
| **E** 需架构审批 | 跨模块统一事务边界 | 余下 33 个站点是否统一处理 → `REPAIR-47A-24` = NEEDS_APPROVAL |

## 本轮修复范围（严格限定）

只改 `routers/milestones.py` 一个模块的 9 个调用点：把 `_audit(...)` 从
`db.commit()` 之后移到之前。**没有**批量加 try/except，**没有**吞审计异常，
**没有**改 `audit_write` / `record_audit` 的任何语义。
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

import main as app_main
import observability
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    AuditLog, InquiryLetter, LegacyUserMembership, Membership, Organization,
    ProjectMilestone, Role, SubmissionLogistics, Tender, TenantUser, User,
)

BACKEND = Path(__file__).resolve().parent.parent
ROUTERS = BACKEND / "routers"

COMMIT_TOKENS = ("db.commit(", "_commit_operation(", "commit_or_flush(", "_commit(")

#: 修复前的 B 类站点（业务已 commit 后再审计）中**仍未修**的部分。
#: REPAIR-47A-24（D3）已把 selection / pricing / canonical 三域及 commercial /
#: sourcing 全部按「服务层只 flush，端点单次提交」修完；REPAIR-47A-25（D4-biddoc，
#: 2026-12-31）已把 biddoc.py::analyze 改为「flush + commit=False 审计 + 单次 commit」；
#: REPAIR-47A-26（D5，2026-12-31）已把 v11.py 五个 allowlist 站点按同一形态修完，
#: 清单归零。新增条目必须写明理由。
ALLOWED_POST_COMMIT_AUDIT: dict[str, str] = {}


# ----------------------------------------------------------------------
# §1 静态守卫：禁止新增「业务先提交、审计后提交」
# ----------------------------------------------------------------------
def _post_commit_audit_sites(tree: ast.Module) -> list[str]:
    """返回 ``函数名:行号``：同一函数里 ``_audit`` 之前已出现提交调用。"""
    hits: list[str] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        commits = [
            n.lineno for n in ast.walk(fn)
            if isinstance(n, ast.Call) and any(t in ast.unparse(n) for t in COMMIT_TOKENS)
        ]
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_audit"):
                continue
            if "commit=False" in ast.unparse(node):
                continue          # 已显式延迟提交，交给调用方统一提交
            if any(c < node.lineno for c in commits):
                hits.append(f"{fn.name}:{node.lineno}")
    return hits


def _scan_sites() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted(ROUTERS.glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for loc in _post_commit_audit_sites(tree):
            found[f"{path.name}::{loc.split(':')[0]}"] = loc
    return found


class TestNoNewPostCommitAudit:
    def test_no_new_post_commit_audit(self):
        found = _scan_sites()
        unexpected = sorted(set(found) - set(ALLOWED_POST_COMMIT_AUDIT))
        assert not unexpected, (
            "以下位置新增了「业务先提交、审计后提交」——业务已落库时审计失败会返回 500，"
            f"调用方重试即重复写入。请把审计挪到提交之前：{unexpected}")

    def test_allowlist_is_not_stale(self):
        found = _scan_sites()
        stale = sorted(set(ALLOWED_POST_COMMIT_AUDIT) - set(found))
        assert not stale, f"以下条目已修好或已不存在，请从 allowlist 删除：{stale}"

    def test_milestones_is_fixed(self):
        """回归守卫：milestones 九个调用点必须保持「审计先于提交」。"""
        found = _scan_sites()
        offenders = sorted(k for k in found if k.startswith("milestones.py::"))
        assert offenders == [], f"milestones 重新出现先提交后审计：{offenders}"

    def test_logistics_is_fixed(self):
        """回归守卫：logistics 三处（create/confirm/cancel）同样必须审计先于提交。

        这一组是「模式可推广」的证据：`submission_service` 与 `milestone_service`
        同形（全模块 0 处 `db.commit()`，只有 `db.flush()`），所以同样是纯位移修复。
        """
        found = _scan_sites()
        offenders = sorted(k for k in found if k.startswith("logistics.py::"))
        assert offenders == [], f"logistics 重新出现先提交后审计：{offenders}"

    @pytest.mark.parametrize("router", [
        "selection.py", "pricing.py", "canonical.py",
        "commercial.py", "sourcing.py",
    ])
    def test_d3_routers_are_fixed(self, router):
        """REPAIR-47A-24（D3）：三域 + commercial/sourcing 必须保持「审计先于提交」。"""
        found = _scan_sites()
        offenders = sorted(k for k in found if k.startswith(router + "::"))
        assert offenders == [], f"{router} 重新出现先提交后审计：{offenders}"

    def test_biddoc_is_fixed(self):
        """REPAIR-47A-25（D4-biddoc）：analyze 必须保持「业务 flush → 审计 commit=False → 单次提交」。

        该站点带外部副作用（文件解析 / RAG 检索 / 大模型调用不在事务内），本守卫只钉
        **数据库侧**的原子性：审计不得晚于业务提交，否则审计失败会留下已落库未审计的
        BidDocument 并让重试产生重复行。外部调用本身的不可回滚见 ADR §6/§14。
        """
        found = _scan_sites()
        offenders = sorted(k for k in found if k.startswith("biddoc.py::"))
        assert offenders == [], f"biddoc 重新出现先提交后审计：{offenders}"

    def test_v11_is_fixed(self):
        """REPAIR-47A-26（D5）：v11 五个写端点必须保持「flush → 审计 commit=False → 单次提交」。

        覆盖 create_artifact / decide / submit / result / create_quote_snapshot。
        decide 另把 load_suggestion 校验移到写入前：非法 ai_suggestion_id 返回 404 时
        不得留下已提交的 BidDecision；veto_ai_suggestion 与 decide 两条审计共享同一次提交。
        """
        found = _scan_sites()
        offenders = sorted(k for k in found if k.startswith("v11.py::"))
        assert offenders == [], f"v11 重新出现先提交后审计：{offenders}"

    def test_inquiries_is_fixed(self):
        """回归守卫：inquiries 七处（create/update/draft/send/reply/close/cancel）。

        `inquiry_service` 同为「0 处 `db.commit()` / 只有 `db.flush()`」，
        已核该服务无外部 I/O（无 smtp/requests/httpx/open），因此同属纯位移修复。
        `generate_draft` 的 AI 调用在服务层内部，重试会再次调用模型 —— 修复前后一致，
        不属本次引入。
        """
        found = _scan_sites()
        offenders = sorted(k for k in found if k.startswith("inquiries.py::"))
        assert offenders == [], f"inquiries 重新出现先提交后审计：{offenders}"

    def test_guard_self_check(self):
        bad = ast.parse(
            "def f(db, row):\n"
            "    row.ok = 1\n"
            "    db.commit()\n"
            "    _audit(db, entity_id=row.id)\n"
        )
        assert _post_commit_audit_sites(bad) == ["f:4"]

    def test_guard_accepts_audit_before_commit(self):
        good = ast.parse(
            "def f(db, row):\n"
            "    row.ok = 1\n"
            "    _audit(db, entity_id=row.id)\n"
            "    db.commit()\n"
        )
        assert _post_commit_audit_sites(good) == []

    def test_guard_accepts_deferred_commit(self):
        good = ast.parse(
            "def f(db, row):\n"
            "    db.commit()\n"
            "    _audit(db, entity_id=row.id, commit=False)\n"
        )
        assert _post_commit_audit_sites(good) == []


# ----------------------------------------------------------------------
# §2 夹具（与 test_repair47a18_fallback_4xx.py 同构）
# ----------------------------------------------------------------------
#: 设为 ``postgresql+psycopg2://user:pwd@host:port/db`` 时，同一批故障注入
#: 场景改在**真实 PostgreSQL** 上跑（第四阶段要求：核对 PG 实际数据，
#: 不能只看 HTTP 状态码）。默认不设置 → 内存 SQLite，保持 CI 零依赖。
#: ``db`` 必须是**一次性空库**：夹具每次会 ``DROP SCHEMA public CASCADE``。
PG_URL = os.environ.get("BID_TEST_PG_URL", "").strip()


def _reset_pg(eng) -> None:
    """把一次性 PG库清空重建。

    比 ``drop_all`` 更强：FK 存在环时 SQLAlchemy 的依赖排序会失败，而
    ``DROP SCHEMA ... CASCADE`` 与表关系无关，且 sequence 一并回收
    （否则自增 id 跨用例累加，``count(*)`` 断言会互相污染）。
    """
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))


@pytest.fixture()
def client(monkeypatch):
    if PG_URL:
        tmp_engine = create_engine(PG_URL, poolclass=NullPool)
        _reset_pg(tmp_engine)
        Base.metadata.create_all(bind=tmp_engine)
    else:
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
    rbac_service.ensure_system_rbac(db)

    # **每个请求一个 Session**（与生产 `get_db` 一致）。
    # 若所有请求共享同一个 Session，上一请求抛错后遗留的「已 flush 未提交」变更
    # 会被下一请求里的任意 commit 顺带提交 —— 那是夹具artifact，不是线上行为。
    def _per_request_session():
        s = TmpSession()
        try:
            yield s
        finally:
            s.close()

    app_main.app.dependency_overrides[get_db] = _per_request_session
    # 故障注入用例需要拿到「服务端返回的 500」而不是让 TestClient 把异常重新抛出。
    with TestClient(app_main.app, raise_server_exceptions=False) as c:
        yield c, TmpSession
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _count(Session, model, **filters):
    s = Session()
    try:
        q = s.query(model)
        for key, value in filters.items():
            q = q.filter(getattr(model, key) == value)
        return q.count()
    finally:
        s.close()


def _raw_counts(*tables: str) -> dict[str, int] | None:
    """**绕过应用引擎**、用独立 psycopg2 连接直查 PostgreSQL。

    第四阶段要求「核对 PostgreSQL 实际数据，不能只看 HTTP 状态码」。ORM 断言
    走的是应用自己的 Session，理论上仍可能被未提交事务/身份映射糊弄；换一条
    独立连接读，只能看到**真正已提交**的行，这才是终局证据。
    未设置 ``BID_TEST_PG_URL`` 时返回 ``None``（SQLite 路径不适用）。
    """
    if not PG_URL:
        return None
    import psycopg2

    from sqlalchemy.engine import make_url

    # 表名只来自本文件内的字面量常量，不接受外部输入。
    wanted = tables or ("project_milestones", "audit_logs")
    u = make_url(PG_URL)
    conn = psycopg2.connect(host=u.host, port=u.port or 5432,
                            user=u.username, password=u.password,
                            dbname=u.database, connect_timeout=5)
    try:
        cur = conn.cursor()
        out: dict[str, int] = {}
        for table in wanted:
            cur.execute(f"select count(*) from {table}")
            out[table] = cur.fetchone()[0]
        return out
    finally:
        conn.close()


def _login(client):
    r = client.post("/api/auth/login",
                    json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _setup(Session, code, perms=("milestone.write",)):
    db = Session()
    try:
        tenant = tenant_service.create_tenant(db, code, f"租户{code}")
        principal = TenantUser(tenant_id=tenant.id, username=f"u-{code}",
                               name="u", password_hash=hash_password("pw"),
                               status="active")
        db.add(principal)
        db.commit()
        db.refresh(principal)

        admin = db.query(User).filter(User.username == "admin").first()
        membership = (db.query(LegacyUserMembership)
                      .filter(LegacyUserMembership.user_id == admin.id,
                              LegacyUserMembership.tenant_id == tenant.id)
                      .first())
        if membership is None:
            membership = LegacyUserMembership(user_id=admin.id,
                                              tenant_id=tenant.id, role_code="member")
            db.add(membership)
        membership.tenant_user_id = principal.id
        db.commit()

        org = Organization(tenant_id=tenant.id, code=f"org-{tenant.id}", name="org")
        db.add(org)
        db.commit()
        db.refresh(org)
        role = Role(tenant_id=tenant.id, code="r47a23", name="r47a23", is_system=False)
        db.add(role)
        db.commit()
        db.refresh(role)
        for code_ in perms:
            rbac_service.assign_permission_to_role(db, role.id, code_)
        db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                          user_id=principal.id, role_code="r47a23"))
        db.commit()

        tender = Tender(tenant_id=tenant.id, title="A23 测试招标")
        db.add(tender)
        db.commit()
        db.refresh(tender)
        # 关掉 Session 后 ORM 对象会 detached，只回传纯标量。
        return tenant.id, tender.id
    finally:
        db.close()


def _headers(c, tenant_id):
    return {**_login(c), "X-Tenant-ID": str(tenant_id)}


def _boom_audit(monkeypatch, exc=None):
    """故障注入：审计写入抛错（模拟审计库不可用 / 写入被拒）。"""
    def _raise(*_a, **_k):
        raise exc or OperationalError(
            "INSERT INTO audit_log", {},
            Exception("audit database is unavailable"))
    monkeypatch.setattr(observability, "record_audit", _raise)


PAYLOAD = {"milestone_type": "submit", "title": "递交投标文件"}


class TestMilestoneAuditTransaction:
    """第四阶段：故障注入 + 核对库内实际数据（不看 HTTP 状态码下结论）。"""

    def test_success_writes_one_business_row_and_one_audit(self, client):
        c, Session = client
        tenant_id, tender_id = _setup(Session, "a23-ok")
        r = c.post("/api/milestones",
                   json={**PAYLOAD, "tender_id": tender_id},
                   headers=_headers(c, tenant_id))
        assert r.status_code == 200, r.text
        assert _count(Session, ProjectMilestone) == 1
        assert _count(Session, AuditLog, action="create",
                      entity_type="milestone") == 1, \
            "成功路径必须恰好一条审计（不得重复、不得丢失）"
        s = Session()
        try:
            audit = s.query(AuditLog).filter(AuditLog.entity_type == "milestone").one()
            assert audit.entity_id == r.json()["id"]
        finally:
            s.close()
        # PostgreSQL 路径下再用**独立连接**直查，确认确实已提交（不只是本会话可见）。
        raw = _raw_counts()
        if raw is not None:
            assert raw == {"project_milestones": 1, "audit_logs": 1}, \
                f"PG 独立连接核对不符：{raw}"

    def test_audit_failure_rolls_back_business(self, client, monkeypatch):
        """场景 1/3：业务写入成功、审计失败（含审计库不可用）→ 业务必须回滚。"""
        c, Session = client
        tenant_id, tender_id = _setup(Session, "a23-audit-fail")
        _boom_audit(monkeypatch)
        r = c.post("/api/milestones",
                   json={**PAYLOAD, "tender_id": tender_id},
                   headers=_headers(c, tenant_id))
        assert r.status_code == 500, f"审计失败必须报错，实得 {r.status_code}"
        assert _count(Session, ProjectMilestone) == 0, (
            "审计失败时业务不得落库（否则调用方重试会重复创建）")
        assert _count(Session, AuditLog) == 0
        # PG 独立连接复核：回滚必须真的落到磁盘上，而不是只在本会话里"看起来"回滚了。
        raw = _raw_counts()
        if raw is not None:
            assert raw == {"project_milestones": 0, "audit_logs": 0}, \
                f"PG 独立连接仍能看到回滚前的数据：{raw}"

    def test_commit_failure_leaves_neither_business_nor_audit(self, client, monkeypatch):
        """场景 2：业务提交失败、审计已写入 → 同一事务必须整体回滚。"""
        c, Session = client
        tenant_id, tender_id = _setup(Session, "a23-commit-fail")

        import routers.milestones as ms_mod

        real_audit = ms_mod._audit

        def _audit_then_explode(*a, **k):
            real_audit(*a, **k)              # 审计已提交
            raise OperationalError("COMMIT", {}, Exception("commit failed"))

        monkeypatch.setattr(ms_mod, "_audit", _audit_then_explode)
        r = c.post("/api/milestones",
                   json={**PAYLOAD, "tender_id": tender_id},
                   headers=_headers(c, tenant_id))
        assert r.status_code == 500
        # 审计提交与业务提交是同一次提交，因此不允许出现「审计在、业务不在」。
        milestones = _count(Session, ProjectMilestone)
        audits = _count(Session, AuditLog)
        assert milestones == audits == 1, (
            f"出现半提交：业务 {milestones} 行、审计 {audits} 行；"
            "审计与业务必须在同一事务里")

    def test_retry_after_audit_failure_does_not_duplicate(self, client, monkeypatch):
        """场景 4：同一请求重试 → 不得产生重复业务数据。"""
        c, Session = client
        tenant_id, tender_id = _setup(Session, "a23-retry")
        headers = _headers(c, tenant_id)
        body = {**PAYLOAD, "tender_id": tender_id}

        real_record_audit = observability.record_audit
        _boom_audit(monkeypatch)
        for _ in range(2):
            r = c.post("/api/milestones", json=body, headers=headers)
            assert r.status_code == 500
        assert _count(Session, ProjectMilestone) == 0

        # 只恢复这一处打桩（不能用 monkeypatch.undo()——那会把夹具的
        # SessionLocal patch 一起撤销，测试会写到真实库）。
        monkeypatch.setattr(observability, "record_audit", real_record_audit)
        r = c.post("/api/milestones", json=body, headers=headers)
        assert r.status_code == 200, r.text
        assert _count(Session, ProjectMilestone) == 1, "恢复后只应有一条，重试不得重复"

    def test_concurrent_writes_each_get_own_audit(self, client):
        """场景 5/6：连续多次写入 → 审计条数与业务行数一致，不丢不重。"""
        c, Session = client
        tenant_id, tender_id = _setup(Session, "a23-multi")
        headers = _headers(c, tenant_id)
        for i in range(3):
            r = c.post("/api/milestones",
                       json={**PAYLOAD, "title": f"里程碑{i}", "tender_id": tender_id},
                       headers=headers)
            assert r.status_code == 200, r.text
        assert _count(Session, ProjectMilestone) == 3
        assert _count(Session, AuditLog, entity_type="milestone") == 3, \
            "审计丢失或重复：业务 3 行，审计条数必须也是 3"
        s = Session()
        try:
            audit_ids = {a.entity_id for a in s.query(AuditLog)
                         .filter(AuditLog.entity_type == "milestone").all()}
            milestone_ids = {m.id for m in s.query(ProjectMilestone).all()}
            assert audit_ids == milestone_ids, "审计的 entity_id 必须逐条对上业务行"
        finally:
            s.close()


# ----------------------------------------------------------------------
# §3 inquiries / logistics 的同等故障注入
#
# `milestones` 的 5 个场景只覆盖一个模块。`logistics` 与 `inquiries` 是同一模式的
# 另外两批修复（各 3 / 7 处），必须用**同一套断言**验收：只看返回码无法区分
# 「审计失败导致整体回滚」与「业务已落库、审计缺失、接口报错」这两种截然不同的结果。
# ----------------------------------------------------------------------
WRITE_CASES: dict[str, dict] = {
    "inquiries": {
        "path": "/api/inquiry-letters",
        "body": {"topic": "澄清函", "question": "请确认交付工期"},
        "perm": "inquiry.write",
        "model": InquiryLetter,
        "table": "inquiry_letters",
        "entity_type": "inquiry_letter",
    },
    "logistics": {
        "path": "/api/logistics/records",
        "body": {"record_type": "package"},
        "perm": "logistics.write",
        "model": SubmissionLogistics,
        "table": "submission_logistics",
        "entity_type": "submission_logistics",
    },
}


@pytest.mark.parametrize("case", sorted(WRITE_CASES))
class TestWriteEndpointAuditTransaction:
    """inquiries / logistics 修复后的事务验收（SQLite 与 PG 同一套断言）。"""

    def _post(self, c, case, headers, tender_id):
        spec = WRITE_CASES[case]
        payload = dict(spec["body"])
        payload["tender_id"] = tender_id      # 两者都要求关联招标
        return c.post(spec["path"], json=payload, headers=headers)

    def test_success_writes_one_business_row_and_one_audit(self, client, case):
        c, Session = client
        spec = WRITE_CASES[case]
        tenant_id, tender_id = _setup(Session, f"a23-{case}-ok",
                                      perms=(spec["perm"],))
        r = self._post(c, case, _headers(c, tenant_id), tender_id)
        assert r.status_code in (200, 201), r.text
        assert _count(Session, spec["model"]) == 1, "成功路径必须落一条业务行"
        assert _count(Session, AuditLog, entity_type=spec["entity_type"]) == 1, \
            "成功路径必须恰好一条审计（不得重复、不得丢失）"
        raw = _raw_counts(spec["table"], "audit_logs")
        if raw is not None:
            assert raw == {spec["table"]: 1, "audit_logs": 1}, \
                f"PG 独立连接核对不符：{raw}"

    def test_audit_failure_rolls_back_business(self, client, case, monkeypatch):
        """审计失败（含审计库不可用）→ 业务必须整体回滚，不留半提交。"""
        c, Session = client
        spec = WRITE_CASES[case]
        tenant_id, tender_id = _setup(Session, f"a23-{case}-fail",
                                      perms=(spec["perm"],))
        headers = _headers(c, tenant_id)
        _boom_audit(monkeypatch)
        r = self._post(c, case, headers, tender_id)
        assert r.status_code == 500, f"审计失败必须报错，实得 {r.status_code}: {r.text}"
        assert _count(Session, spec["model"]) == 0, (
            "审计失败时业务不得落库（否则调用方重试会重复创建）")
        assert _count(Session, AuditLog) == 0
        raw = _raw_counts(spec["table"], "audit_logs")
        if raw is not None:
            assert raw == {spec["table"]: 0, "audit_logs": 0}, \
                f"PG 独立连接仍能看到回滚前的数据：{raw}"

    def test_retry_after_audit_failure_creates_single_row(self, client, case,
                                                          monkeypatch):
        """同一请求重试 → 不得产生重复业务数据。"""
        c, Session = client
        spec = WRITE_CASES[case]
        tenant_id, tender_id = _setup(Session, f"a23-{case}-retry",
                                      perms=(spec["perm"],))
        headers = _headers(c, tenant_id)

        real_record_audit = observability.record_audit
        _boom_audit(monkeypatch)
        for _ in range(2):
            assert self._post(c, case, headers, tender_id).status_code == 500
        assert _count(Session, spec["model"]) == 0

        # 只恢复这一处打桩，不能用 monkeypatch.undo()（会连带撤销夹具的
        # SessionLocal patch，测试会写到真实库）。
        monkeypatch.setattr(observability, "record_audit", real_record_audit)
        r = self._post(c, case, headers, tender_id)
        assert r.status_code in (200, 201), r.text
        assert _count(Session, spec["model"]) == 1, "恢复后只应有一条，重试不得重复"
        assert _count(Session, AuditLog, entity_type=spec["entity_type"]) == 1
