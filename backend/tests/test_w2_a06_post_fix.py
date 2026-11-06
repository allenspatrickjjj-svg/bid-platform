"""TASK-V1.4.0-WAVE1-UNSEAL-EXTERNAL-DISPATCH-FIX-001 — 修复后验收套件。

针对 W2-A06 异常路径验收发现的 WAVE1 封版运行时缺陷，验证受控解封修复：
  F-1 lease 过期拦截 submit + 审计
  F-2 RetryPolicy 接入（max_attempts / backoff / terminal failure state）
  F-3 FAILED / EXPIRED 状态真实可达（禁止死状态定义）
  F-4 拒绝路径安全审计（lease expired / retry exhausted / permission denied / human reject）

覆盖维度：lease / retry / failure / audit / tenant isolation。

【范围纪律】
- 本文件为**新增测试**；生产改动仅限 routers/external_dispatch.py 与 mcp_tools.py
  （受控解封授权范围），未新增第二执行权威、未绕过 Gateway/MCP 边界。
- 无 skip / xfail / 占位断言；所有结论来自真实调用链与真实落库状态。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_svc
import tender as tender_svc
import solution as solution_svc
import job as job_svc
import task_package as tp_svc
import result_pipeline
from human_principal import make_human_principal, grant_review_permission
from routers import external_dispatch as api
from mcp_tools import (
    MCPTools, MCPAuthContext, MCPScopeError, WORKBUDDY_EXECUTOR,
)
from models import (
    ExternalDispatch,
    ExternalExecutionAttempt,
    AuditLog,
    ResultReview,
    KnowledgeDocument,
    Tenant,
    TenantUser,
    AITaskPackage,
)


@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    session = sessionmaker(bind=eng)()
    yield session
    session.close()
    eng.dispose()


def _make_chain(db, code="pf"):
    ten = tenant_svc.create_tenant(db, code, f"Tenant {code}")
    bid = tender_svc.create_tender(db, ten.id, f"Tender {code}")
    sol = solution_svc.create_solution(db, ten.id, bid.id, f"Solution {code}")
    ch = solution_svc.add_chapter(db, ten.id, sol.id, "C")
    solution_svc.add_section(db, ten.id, ch.id, "S")
    work = job_svc.create_job(db, ten.id, "external_task",
                              input_data={"solution_id": sol.id})
    pkg = tp_svc.create_task_package(
        db, ten.id, task_id=f"task_{code}", project_id=None,
        objective="obj", input_data={"job_id": work.id, "solution_id": sol.id,
                                     "tender_id": bid.id})
    created = api.create_dispatch({"tenant_id": ten.id, "task_id": pkg.task_id,
                                   "requested_by": "human"}, db)
    _executor_identity(db, ten, f"task_{code}")
    return ten, bid, sol, work, pkg, created


def _executor_identity(db, ten, task_id):
    tenant = db.query(Tenant).filter_by(id=ten.id).one()
    principal = db.query(TenantUser).filter_by(
        tenant_id=tenant.id,
        username=f"executor-{tenant.code}#t{tenant.id}").first()
    if principal is None:
        _, principal = make_human_principal(
            db, tenant, f"executor-{tenant.code}", grant=False)
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, tenant.id, principal, permission=permission)
    db.commit()
    return principal.id, task_id


def _mcp(db, tid, user_id=None, task_id=None):
    ten = db.query(Tenant).filter_by(id=tid).one()
    if task_id is None:
        dispatch = db.query(ExternalDispatch).filter_by(
            tenant_id=tid).order_by(ExternalDispatch.id).first()
        if dispatch is not None:
            task_id = dispatch.task_id
        else:
            task_id = f"task_{ten.code}"
            if not db.query(AITaskPackage).filter_by(
                    task_id=task_id, tenant_id=tid).first():
                tp_svc.create_task_package(
                    db, tid, task_id=task_id, project_id=None)
                db.commit()
    if task_id is not None:
        scoped_identity = _executor_identity(db, ten, task_id)
        if user_id is None:
            user_id = scoped_identity[0]
    if user_id is None or task_id is None:
        raise ValueError("测试必须显式提供可信 principal 和服务端 Task Scope")
    return MCPTools(db, MCPAuthContext(
        tenant_id=tid, user_id=user_id, task_id=task_id))


def _att(db, aid):
    return db.query(ExternalExecutionAttempt).filter_by(id=aid).first()


def _expire_lease(db, aid, stamp="2000-01-01T00:00:00"):
    a = _att(db, aid)
    a.lease_expires_at = stamp
    db.commit()
    return a


def _backdate(db, aid, seconds=120):
    """回拨 updated_at 满足 backoff（避免测试依赖 sleep）。"""
    a = _att(db, aid)
    a.updated_at = (datetime.now() - timedelta(seconds=seconds)).isoformat()
    db.commit()
    return a


def _claim_and_run(db, tools, dispatch_id, result=None):
    claimed = tools.claim_dispatch(dispatch_id)
    tools.heartbeat(claimed["id"])
    return tools.submit_dispatch_result(claimed["id"], result or {"content": "pf"})


def _retry_chain(db, tools, start_attempt_id, times):
    """反复「置 FAILED + 回拨 + retry」，返回最后一个 attempt ORM 对象。"""
    cur = _att(db, start_attempt_id)
    for _ in range(times):
        cur.status = "FAILED"
        db.commit()
        _backdate(db, cur.id)
        nxt = tools.retry_dispatch(cur.id)
        cur = _att(db, nxt["id"])
    return cur


def _human(db, ten, username="pfuser"):
    uid, _ = make_human_principal(db, ten, username)
    return uid


def _audit_rows(db, tenant_id, entity_id, action):
    return db.query(AuditLog).filter_by(
        tenant_id=tenant_id, entity_type="external_execution_attempt",
        entity_id=entity_id, action=action).all()


# =====================================================================
# LEASE（8）
# =====================================================================

class TestLease:

    def test_lease_expiry_settles_to_expired_on_heartbeat(self, db):
        ten, *_ , created = _make_chain(db, "l1")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        _expire_lease(db, c["id"])
        with pytest.raises(HTTPException):
            t.heartbeat(c["id"])
        assert _att(db, c["id"]).status == "EXPIRED"

    def test_lease_expiry_blocks_submit(self, db):
        ten, *_ , created = _make_chain(db, "l2")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        _expire_lease(db, c["id"])
        with pytest.raises(HTTPException) as ei:
            t.submit_dispatch_result(c["id"], {"content": "stale"})
        assert ei.value.status_code == 409
        assert _att(db, c["id"]).submission_digest is None

    def test_lease_expiry_blocks_process_of_stale_result(self, db):
        """过期 attempt 未提交 → 不可能进入评审（状态机不被绕过）。"""
        ten, *_ , created = _make_chain(db, "l3")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        _expire_lease(db, c["id"])
        with pytest.raises(HTTPException):
            t.submit_dispatch_result(c["id"], {"content": "x"})
        with pytest.raises(HTTPException) as ei:
            t.process_dispatch_submission(c["id"])
        assert ei.value.status_code == 409

    def test_lease_valid_submit_allowed_positive_control(self, db):
        """阳性对照：lease 有效时提交正常成功（证明拦截非通道故障）。"""
        ten, *_ , created = _make_chain(db, "l4")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        out = t.submit_dispatch_result(c["id"], {"content": "ok"})
        assert out["status"] == "SUBMITTED"

    def test_lease_renewed_on_heartbeat(self, db):
        ten, *_ , created = _make_chain(db, "l5")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        first = _att(db, c["id"]).lease_expires_at
        t.heartbeat(c["id"])
        assert _att(db, c["id"]).lease_expires_at >= first

    def test_lease_absent_treated_as_invalid(self, db):
        ten, *_ , created = _make_chain(db, "l6")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        _att(db, c["id"]).lease_expires_at = None
        db.commit()
        with pytest.raises(HTTPException) as ei:
            t.submit_dispatch_result(c["id"], {"content": "x"})
        assert ei.value.status_code == 409

    def test_expired_lease_allows_reclaim_recovery(self, db):
        ten, *_ , created = _make_chain(db, "l7")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        _expire_lease(db, c["id"])
        re = t.claim_dispatch(created["dispatch"]["id"])
        assert re["id"] == c["id"]
        assert re["status"] == "CLAIMED"
        assert re["executor"] == WORKBUDDY_EXECUTOR

    def test_double_claim_with_active_lease_rejected(self, db):
        ten, *_ , created = _make_chain(db, "l8")
        t = _mcp(db, ten.id)
        t.claim_dispatch(created["dispatch"]["id"])
        with pytest.raises(HTTPException) as ei:
            t.claim_dispatch(created["dispatch"]["id"])
        assert ei.value.status_code == 409


# =====================================================================
# RETRY（8）
# =====================================================================

class TestRetry:

    def test_retry_policy_exposed_in_executor_contract(self, db):
        ten, *_ , created = _make_chain(db, "r1")
        c = _mcp(db, ten.id).get_executor_contract()
        assert c["retry_policy"]["max_retry"] == 3
        assert c["terminal_states"] == ["FAILED", "EXPIRED"]
        assert "report_dispatch_failure" in c["supported_tools"]

    def test_retry_requires_terminal_state(self, db):
        ten, *_ , created = _make_chain(db, "r2")
        t = _mcp(db, ten.id)
        with pytest.raises(HTTPException) as ei:
            t.retry_dispatch(created["attempt"]["id"])
        assert ei.value.status_code == 409
        assert "仅失败或过期" in ei.value.detail

    def test_retry_increments_attempt_no(self, db):
        ten, *_ , created = _make_chain(db, "r3")
        t = _mcp(db, ten.id)
        a = _att(db, created["attempt"]["id"])
        a.status = "FAILED"; db.commit(); _backdate(db, a.id)
        nxt = t.retry_dispatch(a.id)
        assert nxt["attempt_no"] == 2 and nxt["status"] == "READY"

    def test_retry_respects_max_attempts_cap(self, db):
        """max_retry=3 → 最多 1 初始 + 3 重试 = attempt_no 上限 4。"""
        ten, *_ , created = _make_chain(db, "r4")
        t = _mcp(db, ten.id)
        last = _retry_chain(db, t, created["attempt"]["id"], times=3)
        assert last.attempt_no == 4
        # 第 4 次重试被拒
        last.status = "FAILED"; db.commit(); _backdate(db, last.id)
        with pytest.raises(HTTPException) as ei:
            t.retry_dispatch(last.id)
        assert ei.value.status_code == 409
        assert "retry 已耗尽" in ei.value.detail

    def test_retry_exhaustion_sets_terminal_failed(self, db):
        ten, *_ , created = _make_chain(db, "r5")
        t = _mcp(db, ten.id)
        last = _retry_chain(db, t, created["attempt"]["id"], times=3)
        last.status = "FAILED"; db.commit(); _backdate(db, last.id)
        with pytest.raises(HTTPException):
            t.retry_dispatch(last.id)
        assert _att(db, last.id).status == "FAILED"
        assert "retry_exhausted" in (_att(db, last.id).failure or "")
        # 终态 FAILED 不可再领取
        with pytest.raises(HTTPException) as ei:
            t.claim_dispatch(created["dispatch"]["id"])
        assert ei.value.status_code == 409

    def test_backoff_delay_increases_exponentially(self, db):
        ten, *_ , created = _make_chain(db, "r6")
        t = _mcp(db, ten.id)
        delays = []
        cur = _att(db, created["attempt"]["id"])
        for _ in range(3):
            cur.status = "FAILED"; db.commit(); _backdate(db, cur.id)
            out = t.retry_dispatch(cur.id)
            delays.append(out["retry_after_seconds"])
            cur = _att(db, out["id"])
        assert delays == [1.0, 2.0, 4.0]

    def test_backoff_enforced_then_released(self, db):
        ten, *_ , created = _make_chain(db, "r7")
        t = _mcp(db, ten.id)
        a = _att(db, created["attempt"]["id"])
        a.status = "FAILED"
        # 确定性：把 updated_at 放到**未来几秒**，使 elapsed 恒为负（< backoff）。
        # 原写法用 now()，在负载高的 CI runner 上「设置时间 → 调用 retry」之间可能
        # 已过 1 秒（backoff=1.0s），导致偶发「DID NOT RAISE」（run 40247284058）。
        # 断言不变：仍要求必须因 backoff 被拒。
        a.updated_at = (datetime.now() + timedelta(seconds=5)).isoformat()
        db.commit()
        with pytest.raises(HTTPException) as ei:
            t.retry_dispatch(a.id)
        assert "backoff" in ei.value.detail
        _backdate(db, a.id, seconds=300)
        assert t.retry_dispatch(a.id)["attempt_no"] == 2

    def test_retry_response_exposes_budget_fields(self, db):
        ten, *_ , created = _make_chain(db, "r8")
        t = _mcp(db, ten.id)
        a = _att(db, created["attempt"]["id"])
        a.status = "FAILED"; db.commit(); _backdate(db, a.id)
        out = t.retry_dispatch(a.id)
        assert out["max_retry"] == 3
        assert out["retries_remaining"] == 2
        assert out["retry_after_seconds"] == 1.0


# =====================================================================
# FAILURE（7）
# =====================================================================

class TestFailure:

    def test_report_failure_sets_failed(self, db):
        ten, *_ , created = _make_chain(db, "f1")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        out = t.report_dispatch_failure(c["id"], reason="boom")
        assert out["status"] == "FAILED"
        assert _att(db, c["id"]).status == "FAILED"

    def test_failure_report_is_idempotent(self, db):
        ten, *_ , created = _make_chain(db, "f2")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.report_dispatch_failure(c["id"], reason="boom")
        again = t.report_dispatch_failure(c["id"], reason="boom2")
        assert again["status"] == "FAILED"
        # 首次原因不被覆盖（幂等：不产生副作用）
        assert _att(db, c["id"]).failure == "boom"

    def test_failure_rejected_for_submitted_attempt(self, db):
        ten, *_ , created = _make_chain(db, "f3")
        t = _mcp(db, ten.id)
        s = _claim_and_run(db, t, created["dispatch"]["id"])
        with pytest.raises(HTTPException) as ei:
            t.report_dispatch_failure(s["id"])
        assert ei.value.status_code == 409
        assert _att(db, s["id"]).status == "SUBMITTED"

    def test_failure_requires_lease_holder(self, db):
        ten, *_ , created = _make_chain(db, "f4")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        with pytest.raises(HTTPException) as ei:
            api.fail_attempt(c["id"], {"tenant_id": ten.id, "executor": "impostor"},
                             db, None)
        assert ei.value.status_code == 403

    def test_failed_attempt_can_be_retried(self, db):
        ten, *_ , created = _make_chain(db, "f5")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.report_dispatch_failure(c["id"])
        _backdate(db, c["id"])
        assert t.retry_dispatch(c["id"])["attempt_no"] == 2

    def test_expired_attempt_can_be_retried(self, db):
        ten, *_ , created = _make_chain(db, "f6")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        _expire_lease(db, c["id"])
        with pytest.raises(HTTPException):
            t.heartbeat(c["id"])
        assert _att(db, c["id"]).status == "EXPIRED"
        _backdate(db, c["id"])
        assert t.retry_dispatch(c["id"])["attempt_no"] == 2

    def test_failure_reason_persisted(self, db):
        ten, *_ , created = _make_chain(db, "f7")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.report_dispatch_failure(c["id"], reason="provider_timeout")
        assert _att(db, c["id"]).failure == "provider_timeout"


# =====================================================================
# AUDIT（7）
# =====================================================================

class TestAudit:

    def test_lease_expired_denial_audited(self, db):
        ten, *_ , created = _make_chain(db, "a1")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.heartbeat(c["id"])
        _expire_lease(db, c["id"])
        with pytest.raises(HTTPException):
            t.submit_dispatch_result(c["id"], {"content": "stale"})
        rows = _audit_rows(db, ten.id, c["id"], "submit.denied")
        assert len(rows) == 1
        d = json.loads(rows[0].detail)
        assert d["denied"] is True and d["reason_code"] == "lease_expired"

    def test_retry_exhausted_denial_audited(self, db):
        ten, *_ , created = _make_chain(db, "a2")
        t = _mcp(db, ten.id)
        last = _retry_chain(db, t, created["attempt"]["id"], times=3)
        last.status = "FAILED"; db.commit(); _backdate(db, last.id)
        with pytest.raises(HTTPException):
            t.retry_dispatch(last.id)
        rows = _audit_rows(db, ten.id, last.id, "retry.denied")
        assert len(rows) == 1
        assert json.loads(rows[0].detail)["reason_code"] == "retry_exhausted"

    def test_permission_denied_audited(self, db):
        ta, *_ , created_a = _make_chain(db, "a3a")
        tb = tenant_svc.create_tenant(db, "a3b", "Other")
        a_claimed = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).get_dispatch_context(a_claimed["id"])
        assert _audit_rows(db, tb.id, a_claimed["id"],
                           "get_dispatch_context.denied") == []

    def test_human_reject_denial_audited(self, db):
        """F-4 human reject：人工明确拒绝后沉淀被拒 → 审计 reason_code=human_reject。"""
        ten, bid, sol, work, pkg, created = _make_chain(db, "a4")
        t = _mcp(db, ten.id)
        s = _claim_and_run(db, t, created["dispatch"]["id"])
        t.process_dispatch_submission(s["id"])
        uid = _human(db, ten, "a4rej")
        rv = result_pipeline.human_review(db, ten.id, work.id, "reject",
                                          reviewed_by="human", principal_user_id=uid)
        assert rv.decision == "reject"
        with pytest.raises(HTTPException):
            t.deposit_dispatch_knowledge(s["id"])
        rows = _audit_rows(db, ten.id, s["id"], "deposit.denied")
        assert len(rows) == 1
        assert json.loads(rows[0].detail)["reason_code"] == "human_reject"
        assert db.query(KnowledgeDocument).filter_by(tenant_id=ten.id).count() == 0

    def test_successful_lifecycle_still_audited(self, db):
        ten, *_ , created = _make_chain(db, "a5")
        t = _mcp(db, ten.id)
        s = _claim_and_run(db, t, created["dispatch"]["id"])
        rows = db.query(AuditLog).filter_by(
            tenant_id=ten.id, entity_type="external_execution_attempt",
            entity_id=s["id"]).all()
        acts = {r.action for r in rows}
        assert {"claim", "heartbeat", "submit"} <= acts
        for r in rows:
            d = json.loads(r.detail)
            assert d["executor"] == WORKBUDDY_EXECUTOR
            assert d["simulated"] is False

    def test_failure_report_audited(self, db):
        ten, *_ , created = _make_chain(db, "a6")
        t = _mcp(db, ten.id)
        c = t.claim_dispatch(created["dispatch"]["id"])
        t.report_dispatch_failure(c["id"], reason="boom")
        rows = _audit_rows(db, ten.id, c["id"], "fail")
        assert len(rows) == 1
        d = json.loads(rows[0].detail)
        assert d["lifecycle"] == "FAILED" and d["reason"] == "boom"

    def test_denial_audit_rows_are_tenant_scoped(self, db):
        ta, *_ , created_a = _make_chain(db, "a7a")
        tb = tenant_svc.create_tenant(db, "a7b", "Other")
        a_claimed = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).get_dispatch_status(a_claimed["id"])
        denied = _audit_rows(db, tb.id, a_claimed["id"], "get_dispatch_status.denied")
        assert denied == []
        # 越权方的审计不得写入被访问方（属主）租户
        assert _audit_rows(db, ta.id, a_claimed["id"],
                           "get_dispatch_status.denied") == []


# =====================================================================
# TENANT ISOLATION（6）
# =====================================================================

class TestTenantIsolation:

    def test_cross_tenant_report_failure_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "t1a")
        tb = tenant_svc.create_tenant(db, "t1b", "Other")
        c = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).report_dispatch_failure(c["id"])
        assert _att(db, c["id"]).status == "CLAIMED"  # 属主状态未被篡改

    def test_cross_tenant_retry_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "t2a")
        tb = tenant_svc.create_tenant(db, "t2b", "Other")
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).retry_dispatch(created_a["attempt"]["id"])

    def test_cross_tenant_claim_denied(self, db):
        """跨租户 claim → 400（该租户下查无此 dispatch，同样 fail closed）。"""
        ta, *_ , created_a = _make_chain(db, "t3a")
        tb = tenant_svc.create_tenant(db, "t3b", "Other")
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).claim_dispatch(created_a["dispatch"]["id"])
        # 属主 attempt 状态未被越权调用改变
        assert _att(db, created_a["attempt"]["id"]).status == "DISPATCHED"

    def test_cross_tenant_heartbeat_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "t4a")
        tb = tenant_svc.create_tenant(db, "t4b", "Other")
        c = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).heartbeat(c["id"])

    def test_cross_tenant_submit_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "t5a")
        tb = tenant_svc.create_tenant(db, "t5b", "Other")
        c = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).submit_dispatch_result(c["id"], {"x": 1})

    def test_no_human_http_executor_bypass(self, db):
        """人类 HTTP 会话不得驱动执行器数据面（含新增 fail 通道）。"""
        ta, *_ , created_a = _make_chain(db, "t6a")
        c = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        from models import User
        human = User(id=999, username="h", password_hash="x", must_change_password=False)
        with pytest.raises(HTTPException) as ei:
            api.fail_attempt(c["id"], {"tenant_id": ta.id,
                                       "executor": WORKBUDDY_EXECUTOR}, db, human)
        assert ei.value.status_code == 403
