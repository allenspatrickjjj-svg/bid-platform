"""Wave2 C-5.4 — Tenant Token Budget 契约测试（D-12 ⑦）。

锁定 D-12 裁决「三分强制语义」的全链路契约（缺陷原在面 + 向后兼容面）：

1. **服务层**（TestBudgetService）：日历月窗口（11/12 月跨年、date 入参、
   注入 now）/ upsert 输入校验与幂等 / 三分强制语义（未配置行 /
   ``enabled=False`` / ``limit=None`` → 不强制；``enabled=True`` 且
   limit 非空 → ``used + estimate >= limit`` 阻断）/ 全状态用量聚合与
   跨月隔离 / ``check`` fail closed（非超限异常一律包装
   ``BudgetCheckError``；输入违例直抛 ``BudgetInputError`` 不包装）；
2. **Gateway 预算闸**（TestBudgetGatewayGate）：db-only 强制（db=None
   跳过而非伪造）/ 阻断经 ``fail_execution`` 落库
   ``error_code=BudgetExceededError``（provider 未调用、记账不变）/
   estimate 边界（``request.max_tokens``）/ 幂等重放不受预算状态变化
   影响 / error 行同 ``request_id`` 同行重试（UNIQUE 不冲突）/
   pending 重放保护 / fail-closed 落库 ``BudgetCheckError``；
3. **HTTP 治理面**（TestBudgetHTTPContract）：canonical 租户契约（多成员
   无头 403 / 非成员 404 / 未绑定主体 403 fail closed）/
   ``ai.budget.manage`` 门禁（GET/PUT 同权）/ PUT→GET roundtrip /
   非法限额 400（``budget_invalid_input``）/ 缺键与非 bool enabled 422 /
   审计留痕（entity_type/action/principal 坐标）/ 跨租户隔离 /
   当月用量聚合（种子按 ``datetime.now()`` 派生，防真实日期漂移）。

夹具范式镜像 tests/test_mcp_http_contract.py：内存 SQLite + StaticPool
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
from ai_infra import (
    AIExecutionContext,
    AIInfraRequest,
    BudgetCheckError,
    BudgetExceededError,
    BudgetInputError,
    GatewayError,
    TenantBudgetService,
    build_default_gateway,
    month_window,
)
from auth import hash_password
from database import Base, get_db
from governance_helpers import auth, bootstrap_platform_admin, create_tenant, login
from models import (
    AIExecution,
    AITenantBudget,
    AuditLog,
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
    Tenant,
    TenantUser,
    User,
)

# 服务层注入的确定性窗口（防真实日期漂移）：2026-11 中旬
_FIXED_NOW = datetime.datetime(2026, 11, 15, 10, 30, 0)
_FIXED_PREV_MONTH = "2026-10-31T23:59:59"  # 上一窗口最后时刻（隔离用）


def _memory_db():
    """隔离内存 SQLite（StaticPool 单连接；绝不触碰真实库）。"""
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    return tmp_engine, sessionmaker(bind=tmp_engine)


def _seed_tenants(db, *tenant_ids: int) -> None:
    for tid in tenant_ids:
        db.add(Tenant(id=tid, code=f"bud-{tid}", name=f"预算租户{tid}"))
    db.commit()


def _seed_execution(db, tenant_id: int, request_id: str, *,
                    status: str = "success", total_tokens: int = 100,
                    created_at: str | None = None) -> AIExecution:
    """直埋一条执行记录（用量聚合的测试装置；created_at 缺省 = 当前真实月）。"""
    stamp = created_at or datetime.datetime.now().isoformat()
    row = AIExecution(
        tenant_id=tenant_id,
        request_id=request_id,
        trace_id=request_id,
        model_id="mock-analysis",
        provider_id="mock",
        task_type="bid_analysis",
        status=status,
        started_at=stamp,
        created_at=stamp,
        total_tokens=total_tokens,
    )
    db.add(row)
    db.commit()
    return row


# --------------------------------------------------------------------------- #
# 1. 服务层契约（三分强制语义 / 窗口聚合 / 输入校验 / fail closed）
# --------------------------------------------------------------------------- #

@pytest.fixture()
def svc_db():
    tmp_engine, S = _memory_db()
    db = S()
    _seed_tenants(db, 3, 4)
    yield db
    db.close()
    tmp_engine.dispose()


class TestBudgetService:

    # ---- 日历月窗口 ----

    def test_month_window_november_and_december_year_boundary(self, svc_db):
        label, start, nxt = month_window(datetime.datetime(2026, 11, 15, 10, 30))
        assert (label, start, nxt) == (
            "2026-11", "2026-11-01T00:00:00", "2026-12-01T00:00:00")
        label, start, nxt = month_window(datetime.datetime(2026, 12, 31, 23, 59))
        assert (label, start, nxt) == (
            "2026-12", "2026-12-01T00:00:00", "2027-01-01T00:00:00")

    def test_month_window_date_input_and_default_now(self, svc_db):
        label, start, nxt = month_window(datetime.date(2026, 11, 3))
        assert (label, start, nxt) == (
            "2026-11", "2026-11-01T00:00:00", "2026-12-01T00:00:00")
        label, _, _ = month_window()  # None → datetime.now()
        assert label == datetime.datetime.now().strftime("%Y-%m")

    def test_month_window_rejects_invalid_type(self, svc_db):
        with pytest.raises(BudgetInputError):
            month_window("2026-11")  # type: ignore[arg-type]

    # ---- upsert 校验与幂等 ----

    def test_upsert_rejects_invalid_limit(self, svc_db):
        svc = TenantBudgetService(svc_db)
        for bad in (0, -1, "100", 1.5, True):
            with pytest.raises(BudgetInputError):
                svc.upsert_budget(3, bad, True)  # type: ignore[arg-type]
        assert svc_db.query(AITenantBudget).count() == 0  # 不落半条状态

    def test_upsert_rejects_non_bool_enabled(self, svc_db):
        svc = TenantBudgetService(svc_db)
        with pytest.raises(BudgetInputError):
            svc.upsert_budget(3, 1000, "yes")  # type: ignore[arg-type]
        assert svc_db.query(AITenantBudget).count() == 0

    def test_upsert_is_idempotent_single_row_and_normalizes_digit_tenant(self, svc_db):
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget("3", 500, True)   # digit 字符串（Gateway 形态）
        svc.upsert_budget(3, 600, False)    # 同租户再写 → 同行更新
        rows = svc_db.query(AITenantBudget).all()
        assert len(rows) == 1  # 一租户一行
        assert rows[0].tenant_id == 3
        assert rows[0].monthly_token_limit == 600
        assert rows[0].enabled is False
        assert svc.get_budget("3").id == rows[0].id

    # ---- 三分强制语义 ----

    def test_unconfigured_tenant_is_not_enforced(self, svc_db):
        svc = TenantBudgetService(svc_db)
        st = svc.status(3, now=_FIXED_NOW)
        assert st["configured"] is False
        assert st["enabled"] is False
        assert st["monthly_token_limit"] is None
        assert st["enforced"] is False
        assert st["remaining_tokens"] is None
        assert svc.check(3, now=_FIXED_NOW)["enforced"] is False  # 不阻断

    def test_disabled_budget_is_not_enforced(self, svc_db):
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget(3, 1000, enabled=False)
        _seed_execution(svc_db, 3, "req-d1", total_tokens=5000,
                        created_at=_FIXED_NOW.isoformat())
        st = svc.check(3, now=_FIXED_NOW, estimate_tokens=9999)
        assert st["enabled"] is False
        assert st["enforced"] is False
        assert st["used_tokens"] == 5000  # 停用不丢用量可见性

    def test_enabled_with_null_limit_is_not_enforced(self, svc_db):
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget(3, None, enabled=True)  # 显式不限流
        st = svc.check(3, now=_FIXED_NOW, estimate_tokens=10 ** 9)
        assert st["enabled"] is True
        assert st["monthly_token_limit"] is None
        assert st["enforced"] is False
        assert st["remaining_tokens"] is None

    def test_non_digit_tenant_id_matches_no_budget_row(self, svc_db):
        """非数字标识（Gateway 之外的调用形态）不匹配任何预算行 → 不强制。"""
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget(3, 100, True)
        st = svc.check("t-001", now=_FIXED_NOW)
        assert st["configured"] is False
        assert st["enforced"] is False

    # ---- 用量聚合 ----

    def test_window_usage_sums_all_statuses_and_isolates_months(self, svc_db):
        svc = TenantBudgetService(svc_db)
        _seed_execution(svc_db, 3, "req-s1", status="success", total_tokens=100,
                        created_at=_FIXED_NOW.isoformat())
        _seed_execution(svc_db, 3, "req-e1", status="error", total_tokens=40,
                        created_at=_FIXED_NOW.isoformat())
        _seed_execution(svc_db, 3, "req-p1", status="pending", total_tokens=10,
                        created_at=_FIXED_NOW.isoformat())
        _seed_execution(svc_db, 4, "req-other", status="success", total_tokens=999,
                        created_at=_FIXED_NOW.isoformat())  # 跨租户不计
        _seed_execution(svc_db, 3, "req-prev", status="success", total_tokens=777,
                        created_at=_FIXED_PREV_MONTH)  # 跨月不计
        usage = svc.window_usage(3, now=_FIXED_NOW)
        assert usage["window"] == "2026-11"
        assert usage["used_tokens"] == 150  # 全状态 sum（保守口径）
        assert usage["executions"] == 3

    # ---- check 阻断与边界 ----

    def test_check_blocks_when_used_plus_estimate_reaches_limit(self, svc_db):
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget(3, 1000, True)
        _seed_execution(svc_db, 3, "req-b1", total_tokens=900,
                        created_at=_FIXED_NOW.isoformat())
        with pytest.raises(BudgetExceededError) as ei:
            svc.check(3, now=_FIXED_NOW, estimate_tokens=100)  # 900+100 >= 1000
        assert ei.value.error_code == "budget_exceeded"
        st = svc.check(3, now=_FIXED_NOW, estimate_tokens=99)  # 999 < 1000
        assert st["enforced"] is True
        # remaining = limit - used（不含本次 estimate——estimate 是调用前
        # 估计而非已发生用量；已发生用量只来自窗口聚合）
        assert st["remaining_tokens"] == 100

    def test_check_estimate_zero_degrades_to_used_ge_limit(self, svc_db):
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget(3, 500, True)
        _seed_execution(svc_db, 3, "req-b2", total_tokens=500,
                        created_at=_FIXED_NOW.isoformat())
        with pytest.raises(BudgetExceededError):
            svc.check(3, now=_FIXED_NOW)  # estimate 缺省 0 → used >= limit

    def test_status_remaining_clamped_at_zero(self, svc_db):
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget(3, 100, True)
        _seed_execution(svc_db, 3, "req-over", total_tokens=250,
                        created_at=_FIXED_NOW.isoformat())
        st = svc.status(3, now=_FIXED_NOW)
        assert st["used_tokens"] == 250
        assert st["remaining_tokens"] == 0  # 不出现负额度

    # ---- fail closed / 输入违例 ----

    def test_check_fail_closed_wraps_infrastructure_errors(self, svc_db, monkeypatch):
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget(3, 1000, True)

        def _boom(self, *args, **kwargs):
            raise RuntimeError("db down")

        monkeypatch.setattr(TenantBudgetService, "window_usage", _boom)
        with pytest.raises(BudgetCheckError) as ei:
            svc.check(3, now=_FIXED_NOW)
        assert ei.value.error_code == "budget_check_failed"
        assert isinstance(ei.value.__cause__, RuntimeError)  # 原异常不吞

    def test_check_input_violations_are_not_wrapped(self, svc_db):
        svc = TenantBudgetService(svc_db)
        svc.upsert_budget(3, 1000, True)
        with pytest.raises(BudgetInputError) as ei:
            svc.check(3, estimate_tokens=-1)
        assert not isinstance(ei.value, BudgetCheckError)  # 直抛不包装
        with pytest.raises(BudgetInputError):
            svc.check(True)  # bool tenant_id
        with pytest.raises(BudgetInputError):
            svc.check("")    # 空租户标识


# --------------------------------------------------------------------------- #
# 2. Gateway 预算闸契约（D-12 ④：provider 调用前 / db-only / fail closed）
# --------------------------------------------------------------------------- #

@pytest.fixture()
def gw_db():
    tmp_engine, S = _memory_db()
    db = S()
    _seed_tenants(db, 3, 4)
    yield db
    db.close()
    tmp_engine.dispose()


def _execute(gw, db, tenant: str, request_id: str, *, max_tokens: int | None = None):
    req = AIInfraRequest(task_type="bid_analysis", input_text="预算闸契约测试输入",
                         max_tokens=max_tokens)
    ctx = AIExecutionContext(tenant_id=tenant, task_type="bid_analysis",
                              request_id=request_id, user_id="u-budget")
    return gw.execute(req, ctx, db)


class TestBudgetGatewayGate:

    def test_no_budget_row_allows_and_records_tokens(self, gw_db):
        gw = build_default_gateway()
        resp = _execute(gw, gw_db, "3", "req-gw-1")
        assert resp.provider_id == "mock"
        assert resp.model_id == "mock-analysis"
        row = gw_db.query(AIExecution).filter_by(request_id="req-gw-1").one()
        assert row.status == "success"
        assert row.total_tokens > 0
        assert row.model_id == "mock-analysis"   # 坐标自路由决策携带
        assert row.provider_id == "mock"

    def test_db_none_skips_enforcement_without_forging_storage(self, gw_db):
        gw = build_default_gateway()
        TenantBudgetService(gw_db).upsert_budget(3, 1, True)  # 极限低限额
        # db=None：无持久化、无预算存储 → 跳过强制而非伪造
        resp = _execute(gw, None, "3", "req-gw-2")
        assert resp.request_id == "req-gw-2"
        assert gw_db.query(AIExecution).count() == 0  # 无库不落行

    def test_exceeded_budget_blocks_before_provider_and_marks_error(self, gw_db):
        gw = build_default_gateway()
        before = gw.accounting.count()
        TenantBudgetService(gw_db).upsert_budget(3, 100, True)
        _seed_execution(gw_db, 3, "req-seed-1", total_tokens=100)  # used=100
        with pytest.raises(BudgetExceededError):
            _execute(gw, gw_db, "3", "req-gw-3")
        row = gw_db.query(AIExecution).filter_by(request_id="req-gw-3").one()
        assert row.status == "error"
        assert row.error_code == "BudgetExceededError"  # 镜像 D-10/D-11 落库范式
        assert row.total_tokens == 0   # provider 未调用
        assert gw.accounting.count() == before  # 不落账

    def test_estimate_boundary_blocks_and_allows(self, gw_db):
        gw = build_default_gateway()
        TenantBudgetService(gw_db).upsert_budget(3, 1000, True)
        # used=0 + estimate=1000 >= 1000 → 阻断（estimate 即 request.max_tokens）
        with pytest.raises(BudgetExceededError):
            _execute(gw, gw_db, "3", "req-gw-4", max_tokens=1000)
        # used=0 + estimate=999 < 1000 → 放行
        resp = _execute(gw, gw_db, "3", "req-gw-5", max_tokens=999)
        assert resp.request_id == "req-gw-5"
        assert gw_db.query(AIExecution).filter_by(
            request_id="req-gw-5").one().status == "success"

    def test_idempotent_replay_unaffected_by_budget_state(self, gw_db):
        gw = build_default_gateway()
        resp = _execute(gw, gw_db, "3", "req-gw-6")
        assert resp.request_id == "req-gw-6"
        # 执行后把预算压到已超限：success 重放不受预算状态变化影响
        TenantBudgetService(gw_db).upsert_budget(3, 1, True)
        replay = _execute(gw, gw_db, "3", "req-gw-6")
        assert replay.content.startswith("[cached]")
        assert replay.model_id == "mock-analysis"  # 缓存分支读 existing.model_id
        assert gw_db.query(AIExecution).filter_by(
            request_id="req-gw-6").count() == 1  # 不重复执行

    def test_error_row_retries_inplace_after_budget_relief(self, gw_db):
        gw = build_default_gateway()
        TenantBudgetService(gw_db).upsert_budget(3, 100, True)
        _seed_execution(gw_db, 3, "req-seed-2", total_tokens=100)
        with pytest.raises(BudgetExceededError):
            _execute(gw, gw_db, "3", "req-gw-7")
        row = gw_db.query(AIExecution).filter_by(request_id="req-gw-7").one()
        assert row.status == "error"
        # 限额放宽后同 request_id 重试：同行复位（request_id UNIQUE 不冲突）
        TenantBudgetService(gw_db).upsert_budget(3, 10 ** 9, True)
        resp = _execute(gw, gw_db, "3", "req-gw-7")
        assert resp.request_id == "req-gw-7"
        rows = gw_db.query(AIExecution).filter_by(request_id="req-gw-7").all()
        assert len(rows) == 1  # latest-attempt-wins，审计行不复制
        assert rows[0].id == row.id
        assert rows[0].status == "success"

    def test_pending_row_replay_is_rejected(self, gw_db):
        gw = build_default_gateway()
        _seed_execution(gw_db, 3, "req-gw-8", status="pending", total_tokens=0)
        with pytest.raises(GatewayError) as ei:
            _execute(gw, gw_db, "3", "req-gw-8")
        assert "already in progress" in str(ei.value)
        assert gw_db.query(AIExecution).filter_by(
            request_id="req-gw-8").one().status == "pending"  # 行不被改写

    def test_fail_closed_budget_check_error_lands_in_execution_row(self, gw_db, monkeypatch):
        gw = build_default_gateway()
        TenantBudgetService(gw_db).upsert_budget(3, 1000, True)

        def _boom(self, *args, **kwargs):
            raise RuntimeError("db down")

        monkeypatch.setattr(TenantBudgetService, "window_usage", _boom)
        with pytest.raises(BudgetCheckError):
            _execute(gw, gw_db, "3", "req-gw-9")
        row = gw_db.query(AIExecution).filter_by(request_id="req-gw-9").one()
        assert row.status == "error"
        assert row.error_code == "BudgetCheckError"  # fail closed 不静默放行


# --------------------------------------------------------------------------- #
# 3. HTTP 治理面契约（D-12 ⑤⑥：canonical 租户契约 + RBAC + 审计 + 隔离）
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


# ---- 测试装置（与 tests/test_mcp_http_contract.py 同范式：显式绑定 + 授权） ----

def _make_user(db, username: str, tenant_ids: list[int]) -> User:
    """建用户并同批落 membership（避开 before_flush 守卫抢 id）。"""
    user = User(username=username, name=username, role="member",
                title="契约测试", password_hash=hash_password("123456"))
    db.add(user)
    for tid in tenant_ids:
        db.add(LegacyUserMembership(user=user, tenant_id=tid, role_code="member"))
    db.commit()
    return user


def _get_or_create_org(db, tenant_id: int) -> Organization:
    org = (db.query(Organization)
           .filter(Organization.tenant_id == tenant_id)
           .first())
    if org is None:
        org = Organization(tenant_id=tenant_id, code=f"org-{tenant_id}",
                           name=f"组织{tenant_id}")
        db.add(org)
        db.flush()
    return org


def _bind_principal(db, user: User, tenant_id: int, *,
                    permissions: list[str]) -> TenantUser:
    """显式绑定身份桥 + 经租户自定义角色授予权限（测试装置，禁按名/数字猜）。"""
    rbac_service.ensure_system_rbac(db)
    org = _get_or_create_org(db, tenant_id)
    role_code = f"bud-{user.username}"

    tu = (db.query(TenantUser)
          .filter(TenantUser.tenant_id == tenant_id,
                  TenantUser.username == f"{user.username}#t{tenant_id}")
          .first())
    if tu is None:
        tu = TenantUser(tenant_id=tenant_id,
                        username=f"{user.username}#t{tenant_id}",
                        name=user.username, password_hash=hash_password("123456"),
                        status="active", title="预算契约测试")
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
        role = rbac_service.create_role(db, tenant_id, role_code, "预算契约角色")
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


class TestBudgetTenantContract:
    """canonical 租户推导契约（require_legacy_tenant + 身份桥 fail closed）。"""

    def test_multi_member_without_header_fails_closed_403(self, client, monkeypatch):
        """多成员用户未指定租户 → 403：歧义不猜（CTL-2 同款语义）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "budcta", "预算租户A")
        tid2 = create_tenant(c, tok, "budctb", "预算租户B")
        _make_user(db, "bud_multi", [tid1, tid2])

        r = c.get("/api/ai/budget", headers=auth(login(c, "bud_multi")))
        assert r.status_code == 403, r.text
        assert "租户" in r.json()["detail"]

    def test_non_member_tenant_header_denied_404(self, client, monkeypatch):
        """指定非成员租户 → 404：不泄露租户存在性。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "budctc", "预算租户C")
        tid2 = create_tenant(c, tok, "budctd", "预算租户D")
        _make_user(db, "bud_member1", [tid1])

        r = c.get("/api/ai/budget",
                  headers={**auth(login(c, "bud_member1")), "X-Tenant-ID": str(tid2)})
        assert r.status_code == 404, r.text
        assert r.json()["detail"] == "租户或资源不存在"

    def test_unbound_principal_fails_closed_403(self, client, monkeypatch):
        """成员关系未绑定身份桥 → 403（fail closed，绝不数字碰撞越权）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = create_tenant(c, tok, "budcte", "预算租户E")
        _make_user(db, "bud_unbound", [tid1])  # 建成员关系但不绑定 TenantUser

        r = c.get("/api/ai/budget",
                  headers={**auth(login(c, "bud_unbound")), "X-Tenant-ID": str(tid1)})
        assert r.status_code == 403, r.text
        assert "未绑定身份主体" in r.json()["detail"]

    def test_single_member_without_header_resolves_200(self, client, monkeypatch):
        """单一成员用户未指定 → 200：无歧义时保持可用。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _setup_member(c, db, tok, "bud_single", "budctf", "预算租户F",
                      permissions=["ai.budget.manage"])

        r = c.get("/api/ai/budget", headers=auth(login(c, "bud_single")))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["configured"] is False  # 未配置 → 三分语义之不强制
        assert body["enforced"] is False
        assert body["monthly_token_limit"] is None


class TestBudgetRbacContract:
    """ai.budget.manage 门禁（治理面最小暴露，GET/PUT 同权）。"""

    def test_get_and_put_require_budget_manage(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "budrb1", "预算RB1")
        user = _make_user(db, "bud_noperm", [tid])
        _bind_principal(db, user, tid, permissions=[])  # 绑定但零权限
        h = _headers(c, "bud_noperm", tid)

        r = c.get("/api/ai/budget", headers=h)
        assert r.status_code == 403, r.text
        assert "ai.budget.manage" in r.json()["detail"]

        r = c.put("/api/ai/budget", headers=h,
                  json={"monthly_token_limit": 1000, "enabled": True})
        assert r.status_code == 403, r.text
        assert "ai.budget.manage" in r.json()["detail"]
        assert db.query(AITenantBudget).count() == 0  # 无写入发生


class TestBudgetHttpContract:
    """PUT→GET roundtrip / 输入校验 / 审计留痕 / 隔离 / 用量聚合。"""

    def test_put_then_get_roundtrip_is_idempotent(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "bud_rw", "budrw1", "预算RW1",
                               permissions=["ai.budget.manage"])

        r = c.put("/api/ai/budget", headers=h,
                  json={"monthly_token_limit": 1_000_000, "enabled": True})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["configured"] is True
        assert body["enabled"] is True
        assert body["monthly_token_limit"] == 1_000_000
        assert body["enforced"] is True

        r = c.get("/api/ai/budget", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["monthly_token_limit"] == 1_000_000

        # 二次 PUT 同行更新（一租户一行），并可显式停用而不丢配置
        r = c.put("/api/ai/budget", headers=h,
                  json={"monthly_token_limit": 2_000_000, "enabled": False})
        assert r.status_code == 200, r.text
        assert r.json()["enabled"] is False
        assert r.json()["enforced"] is False
        rows = db.query(AITenantBudget).filter_by(tenant_id=tid).all()
        assert len(rows) == 1
        assert rows[0].monthly_token_limit == 2_000_000

    def test_put_invalid_limit_400_budget_invalid_input(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _setup_member(c, db, tok, "bud_bad", "budbad1", "预算BAD1",
                                permissions=["ai.budget.manage"])

        for bad in (0, -5):
            r = c.put("/api/ai/budget", headers=h,
                      json={"monthly_token_limit": bad, "enabled": True})
            assert r.status_code == 400, r.text
            assert r.json()["detail"]["error_code"] == "budget_invalid_input"
        assert db.query(AITenantBudget).count() == 0  # 不落半条状态

    def test_put_missing_keys_and_invalid_types_422(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _setup_member(c, db, tok, "bud_422", "bud4221", "预算422",
                                permissions=["ai.budget.manage"])

        r = c.put("/api/ai/budget", headers=h,
                  json={"monthly_token_limit": 1000})  # 缺 enabled
        assert r.status_code == 422, r.text
        r = c.put("/api/ai/budget", headers=h,
                  json={"enabled": True})  # 缺 monthly_token_limit
        assert r.status_code == 422, r.text
        r = c.put("/api/ai/budget", headers=h,
                  json={"monthly_token_limit": 1000, "enabled": "maybe"})
        assert r.status_code == 422, r.text
        r = c.put("/api/ai/budget", headers=h,
                  json={"monthly_token_limit": "abc", "enabled": True})
        assert r.status_code == 422, r.text
        assert db.query(AITenantBudget).count() == 0

    def test_put_pydantic_lax_coercion_is_documented(self, client, monkeypatch):
        """pydantic v2 lax 模式：``"1000"``→1000、``"yes"``→True（FastAPI
        标准行为，非缺陷）；服务层 upsert_budget 仍以 isinstance 严格校验，
        防非 HTTP 调用方传入非 bool/非 int（defense in depth）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "bud_lax", "budlax1", "预算LAX",
                               permissions=["ai.budget.manage"])

        r = c.put("/api/ai/budget", headers=h,
                  json={"monthly_token_limit": "1000", "enabled": "yes"})
        assert r.status_code == 200, r.text
        assert r.json()["monthly_token_limit"] == 1000
        assert r.json()["enabled"] is True
        row = db.query(AITenantBudget).filter_by(tenant_id=tid).one()
        assert isinstance(row.monthly_token_limit, int)
        assert isinstance(row.enabled, bool)  # 落库前已完成类型归一

    def test_put_writes_audit_trail_with_principal_coordinates(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "bud_audit", "budaud1", "预算AUDIT",
                               permissions=["ai.budget.manage"])
        tu = (db.query(TenantUser)
              .filter(TenantUser.tenant_id == tid,
                      TenantUser.username == "bud_audit#t%d" % tid)
              .one())

        r = c.put("/api/ai/budget", headers=h,
                  json={"monthly_token_limit": 500000, "enabled": True})
        assert r.status_code == 200, r.text

        logs = (db.query(AuditLog)
                .filter(AuditLog.tenant_id == tid,
                        AuditLog.entity_type == "ai_tenant_budget")
                .all())
        assert len(logs) == 1
        log = logs[0]
        assert log.action == "upsert"
        assert log.user_id == tu.id  # TenantUser principal（非 legacy User.id）
        assert log.entity_id == db.query(AITenantBudget).filter_by(
            tenant_id=tid).one().id
        assert "limit=500000" in log.detail and "enabled=True" in log.detail

    def test_cross_tenant_isolation(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a, h_a = _setup_member(c, db, tok, "bud_iso_a", "budisoa", "预算ISO-A",
                                   permissions=["ai.budget.manage"])
        tid_b, h_b = _setup_member(c, db, tok, "bud_iso_b", "budisob", "预算ISO-B",
                                   permissions=["ai.budget.manage"])
        # 租户 B 配置预算 + 用量
        assert c.put("/api/ai/budget", headers=h_b,
                     json={"monthly_token_limit": 100, "enabled": True}).status_code == 200
        _seed_execution(db, tid_b, "req-iso-b", total_tokens=90)

        # A 看不到 B 的配置与用量（各自视图独立）
        body_a = c.get("/api/ai/budget", headers=h_a).json()
        assert body_a["configured"] is False
        assert body_a["used_tokens"] == 0

        # A 冒用 B 的租户头 → 404（非成员，不泄露存在性）
        r = c.get("/api/ai/budget",
                  headers={**auth(login(c, "bud_iso_a")), "X-Tenant-ID": str(tid_b)})
        assert r.status_code == 404, r.text

    def test_usage_aggregates_current_month_all_statuses(self, client, monkeypatch):
        """当月用量按 datetime.now() 派生种子：全状态 sum + 跨月/跨租户隔离。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup_member(c, db, tok, "bud_usage", "budusage1", "预算USAGE",
                               permissions=["ai.budget.manage"])

        now = datetime.datetime.now()
        this_month = now.isoformat()
        first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        prev_month_last = (first - datetime.timedelta(days=1)).isoformat()

        _seed_execution(db, tid, "req-u-s", status="success", total_tokens=120,
                        created_at=this_month)
        _seed_execution(db, tid, "req-u-e", status="error", total_tokens=30,
                        created_at=this_month)
        _seed_execution(db, tid, "req-u-p", status="pending", total_tokens=50,
                        created_at=this_month)
        _seed_execution(db, tid, "req-u-old", status="success", total_tokens=999,
                        created_at=prev_month_last)  # 上一窗口 → 不计

        r = c.get("/api/ai/budget", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["window"] == now.strftime("%Y-%m")
        assert body["used_tokens"] == 200  # 全状态 sum（保守口径）
        assert body["executions"] == 3
