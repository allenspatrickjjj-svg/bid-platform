"""TASK-V1.4.0-WAVE2-IMPLEMENT-W2-A06 — 外部执行器异常路径验收矩阵。

覆盖五类异常路径（每条含：输入条件 / 执行路径 / 状态变化 / 安全结论 / 测试证据）：
  S1 Lease Expiration Handling
  S2 Duplicate Submit Idempotency
  S3 Human Reject Safety
  S4 Deposit Without Accept Blocking
  S5 Retry Exhaustion Handling

横切验证维度：
  Tenant Isolation / Human Gate / Audit Integrity / Retry Policy / Execution State Machine

【范围纪律】
- 本文件为**新增测试**，不修改任何 WAVE1 封版生产码
  （backend/routers/external_dispatch.py 存在于 WAVE1 baseline cf7f49f）。
- 发现的封版缺陷以 ``KNOWN_DEFECT`` 命名 + docstring 记录**真实当前行为**作为证据，
  不用 skip / xfail 掩盖；缺陷结论与处置见
  TASK-V1.4.0-WAVE2-VERIFY-W2-A06-REPORT.md。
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


def _make_chain(db, code="a06", with_job=True):
    """构造 租户/招标/方案/job/任务包 + dispatch（attempt 初始 DISPATCHED）。"""
    ten = tenant_svc.create_tenant(db, code, f"Tenant {code}")
    bid = tender_svc.create_tender(db, ten.id, f"Tender {code}")
    sol = solution_svc.create_solution(db, ten.id, bid.id, f"Solution {code}")
    chapter = solution_svc.add_chapter(db, ten.id, sol.id, "Chapter")
    solution_svc.add_section(db, ten.id, chapter.id, "Section")
    work = job_svc.create_job(db, ten.id, "external_task",
                              input_data={"solution_id": sol.id})
    pkg = tp_svc.create_task_package(
        db, ten.id, task_id=f"task_{code}", project_id=None,
        objective="分析招标并生成方案建议",
        input_data={"job_id": work.id, "solution_id": sol.id, "tender_id": bid.id})
    created = api.create_dispatch(
        {"tenant_id": ten.id, "task_id": pkg.task_id, "requested_by": "human"}, db)
    _executor_identity(db, ten, f"task_{code}")
    return ten, bid, sol, work, pkg, created


def _executor_identity(db, ten, task_id):
    tenant = db.query(Tenant).filter_by(id=ten.id).one()
    username = f"executor-{tenant.code}#t{tenant.id}"
    principal = db.query(TenantUser).filter_by(
        tenant_id=tenant.id, username=username).first()
    if principal is None:
        _, principal = make_human_principal(
            db, tenant, f"executor-{tenant.code}", grant=False)
    for permission in ("tender.read", "tender.write", "project.read"):
        grant_review_permission(db, tenant.id, principal, permission=permission)
    db.commit()
    return principal.id, task_id


def _mcp(db, tenant_id, user_id=None, task_id=None):
    ten = db.query(Tenant).filter_by(id=tenant_id).one()
    if task_id is None:
        dispatch = db.query(ExternalDispatch).filter_by(
            tenant_id=tenant_id).order_by(ExternalDispatch.id).first()
        if dispatch is not None:
            task_id = dispatch.task_id
        else:
            task_id = f"task_{ten.code}"
            if not db.query(AITaskPackage).filter_by(
                    task_id=task_id, tenant_id=tenant_id).first():
                tp_svc.create_task_package(
                    db, tenant_id, task_id=task_id, project_id=None)
                db.commit()
    if task_id is not None:
        scoped_identity = _executor_identity(db, ten, task_id)
        if user_id is None:
            user_id = scoped_identity[0]
    if user_id is None or task_id is None:
        raise ValueError("测试必须显式提供可信 principal 和服务端 Task Scope")
    return MCPTools(db, MCPAuthContext(
        tenant_id=tenant_id, user_id=user_id, task_id=task_id))


def _att(db, aid):
    return db.query(ExternalExecutionAttempt).filter_by(id=aid).first()


def _expire_lease(db, aid, stamp="2000-01-01T00:00:00"):
    a = _att(db, aid)
    a.lease_expires_at = stamp
    db.commit()
    return a


def _backdate(db, aid, seconds=120):
    """回拨 updated_at 使 backoff 条件满足（避免测试依赖 sleep）。"""
    a = _att(db, aid)
    a.updated_at = (datetime.now() - timedelta(seconds=seconds)).isoformat()
    db.commit()
    return a


def _human(db, ten, username="a06user"):
    uid, _ = make_human_principal(db, ten, username)
    return uid


def _claim_and_run(db, tools, dispatch_id, result=None):
    """DISPATCHED → CLAIMED → RUNNING → SUBMITTED。"""
    claimed = tools.claim_dispatch(dispatch_id)
    tools.heartbeat(claimed["id"])
    return tools.submit_dispatch_result(claimed["id"], result or {"content": "a06"})


# =====================================================================
# S1 — Lease Expiration Handling
# =====================================================================

class TestS1LeaseExpiration:
    """输入条件：attempt 处 RUNNING 且 lease_expires_at 已过期。"""

    def test_contract_declares_lease_ttl(self, db):
        """契约面：lease TTL 与心跳周期对外声明（执行器据此续约）。"""
        ten, *_ , created = _make_chain(db, "s1c")
        c = _mcp(db, ten.id).get_executor_contract()
        assert c["lease_ttl_minutes"] == 10
        assert c["heartbeat_interval_seconds"] == 60
        assert c["executor"] == WORKBUDDY_EXECUTOR

    def test_heartbeat_after_expiry_rejected_409(self, db):
        """执行路径：heartbeat → 沉降 lease 过期 → 校验拦截。
        状态变化：CLAIMED/RUNNING → **EXPIRED**（F-3：真实落库，此前为死状态）。
        安全结论：过期执行器无法通过心跳续约或恢复执行权 → fail closed。"""
        ten, *_ , created = _make_chain(db, "s1a")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(claimed["id"])
        assert _att(db, claimed["id"]).status == "RUNNING"
        _expire_lease(db, claimed["id"])
        with pytest.raises(HTTPException) as ei:
            tools.heartbeat(claimed["id"])
        assert ei.value.status_code == 409
        assert "lease 已过期" in ei.value.detail
        # F-3：过期被真实沉降为 EXPIRED（而非停留在 RUNNING）
        assert _att(db, claimed["id"]).status == "EXPIRED"

    def test_status_view_reports_lease_expired(self, db):
        """执行路径：get_dispatch_status 计算 lease_expired 标志。
        安全结论：过期可被观测（执行器据此走 recovery 重新 claim）。"""
        ten, *_ , created = _make_chain(db, "s1b")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        assert tools.get_dispatch_status(claimed["id"])["lease_expired"] is False
        _expire_lease(db, claimed["id"])
        st = tools.get_dispatch_status(claimed["id"])
        assert st["lease_expired"] is True
        assert st["status"] == "CLAIMED"

    def test_expired_lease_can_be_reclaimed_for_recovery(self, db):
        """执行路径：lease 过期的 CLAIMED/RUNNING → 允许重新 claim（recovery）。
        状态变化：executor 重置为 WorkBuddy、lease 续期、heartbeat_at 清空。
        安全结论：过期租约可被回收，避免 attempt 永久悬挂。"""
        ten, *_ , created = _make_chain(db, "s1d")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        _expire_lease(db, claimed["id"])
        reclaimed = tools.claim_dispatch(created["dispatch"]["id"])
        assert reclaimed["id"] == claimed["id"]
        assert reclaimed["status"] == "CLAIMED"
        assert reclaimed["executor"] == WORKBUDDY_EXECUTOR
        assert reclaimed["lease_expires_at"] > "2000-01-01T00:00:00"

    def test_submit_after_lease_expiry_is_blocked_F1_FIXED(self, db):
        """【 F-1 已修复 】

        输入条件：attempt 处 RUNNING、lease_expires_at 已过期。
        执行路径：submit 在幂等分支之后校验 lease（已 SUBMITTED 的幂等重投递不受影响）。
        状态变化：attempt 沉降为 EXPIRED；结果未落库（仍非 SUBMITTED）。
        安全结论：✅ 租约失效的执行器不得提交结果，与 heartbeat 过期拒绝语义一致。"""
        ten, *_ , created = _make_chain(db, "s1e")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(claimed["id"])
        _expire_lease(db, claimed["id"])
        with pytest.raises(HTTPException) as ei:
            tools.submit_dispatch_result(claimed["id"], {"content": "stale"})
        assert ei.value.status_code == 409
        assert "lease 已过期" in ei.value.detail
        # 结果未被写入，状态沉降为 EXPIRED
        a = _att(db, claimed["id"])
        assert a.status == "EXPIRED"
        assert a.submission_digest is None

    def test_idempotent_redelivery_survives_lease_expiry(self, db):
        """F-1 边界：已成功提交过的 attempt，其幂等重投递不因 lease 过期而被拒。
        安全结论：幂等性优先于租约校验（不丢失已确认结果）。"""
        ten, *_ , created = _make_chain(db, "s1f")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(claimed["id"])
        first = tools.submit_dispatch_result(claimed["id"], {"content": "v1"})
        _expire_lease(db, claimed["id"])
        again = tools.submit_dispatch_result(claimed["id"], {"content": "v1"})
        assert again["submission_digest"] == first["submission_digest"]


# =====================================================================
# S2 — Duplicate Submit Idempotency
# =====================================================================

class TestS2DuplicateSubmitIdempotency:
    """输入条件：同一 attempt 以相同 / 冲突内容重复 submit。"""

    def test_identical_resubmit_is_idempotent(self, db):
        """执行路径：第二次 submit → digest 相同 → 直接返回既有 attempt。
        状态变化：status/digest 不变；不产生第二条 attempt、不重复推进 job。
        安全结论：幂等，重复投递不产生重复副作用。"""
        ten, *_ , created = _make_chain(db, "s2a")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(claimed["id"])
        first = tools.submit_dispatch_result(claimed["id"], {"content": "same"})
        second = tools.submit_dispatch_result(claimed["id"], {"content": "same"})
        assert first["id"] == second["id"]
        assert first["submission_digest"] == second["submission_digest"]
        assert _att(db, claimed["id"]).status == "SUBMITTED"
        # 未产生额外 attempt
        attempts = db.query(ExternalExecutionAttempt).filter_by(
            tenant_id=ten.id, dispatch_id=created["dispatch"]["id"]).count()
        assert attempts == 1

    def test_conflicting_resubmit_rejected_409(self, db):
        """执行路径：内容不同 → digest 不同 → 409。
        状态变化：不变（保持首次 SUBMITTED 与首次 digest）。
        安全结论：防结果篡改 / 覆盖（同一 attempt 不允许改口）。"""
        ten, *_ , created = _make_chain(db, "s2b")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(claimed["id"])
        first = tools.submit_dispatch_result(claimed["id"], {"content": "v1"})
        with pytest.raises(HTTPException) as ei:
            tools.submit_dispatch_result(claimed["id"], {"content": "v2"})
        assert ei.value.status_code == 409
        assert "重复提交内容冲突" in ei.value.detail
        # 首次结果未被覆盖
        assert _att(db, claimed["id"]).submission_digest == first["submission_digest"]

    def test_idempotent_resubmit_still_audited(self, db):
        """执行路径：幂等重复 submit 每次仍写一条 AuditLog(submit)。
        安全结论：审计保留“尝试次数”证据（可观测重复投递），符合可审计性。"""
        ten, *_ , created = _make_chain(db, "s2c")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(claimed["id"])
        tools.submit_dispatch_result(claimed["id"], {"content": "same"})
        tools.submit_dispatch_result(claimed["id"], {"content": "same"})
        n = db.query(AuditLog).filter_by(
            tenant_id=ten.id, entity_type="external_execution_attempt",
            entity_id=claimed["id"], action="submit").count()
        assert n == 2


# =====================================================================
# S3 — Human Reject Safety
# =====================================================================

class TestS3HumanRejectSafety:
    """输入条件：已 submit + process 后，人类做出 reject / accept 决策。"""

    def test_reject_blocks_knowledge_deposit(self, db):
        """执行路径：human_review(reject) → attempt 仍 SUBMITTED → deposit。
        状态变化：ResultReview.decision=reject、final_version=None；无 KnowledgeDocument。
        安全结论：人类拒绝后不得沉淀知识 → fail closed（Human Gate 生效）。"""
        ten, bid, sol, work, pkg, created = _make_chain(db, "s3a")
        tools = _mcp(db, ten.id)
        submitted = _claim_and_run(db, tools, created["dispatch"]["id"])
        proc = tools.process_dispatch_submission(submitted["id"])
        assert proc["human_accept_required"] is True
        uid = _human(db, ten, "s3rej")
        rv = result_pipeline.human_review(db, ten.id, work.id, "reject",
                                          note="不通过", reviewed_by="human",
                                          principal_user_id=uid)
        assert rv.decision == "reject"
        assert rv.final_version is None
        with pytest.raises(HTTPException) as ei:
            tools.deposit_dispatch_knowledge(submitted["id"])
        assert ei.value.status_code == 409
        assert "Human Accept" in ei.value.detail
        assert db.query(KnowledgeDocument).filter_by(tenant_id=ten.id).count() == 0

    def test_external_result_is_never_final(self, db):
        """执行路径：submit 返回值带 external_result_is_final 标志。
        安全结论：外部执行结果恒为 Recommendation，绝不冒充 Final（红线）。"""
        ten, *_ , created = _make_chain(db, "s3b")
        tools = _mcp(db, ten.id)
        submitted = _claim_and_run(db, tools, created["dispatch"]["id"])
        assert submitted["external_result_is_final"] is False
        proc = tools.process_dispatch_submission(submitted["id"])
        assert proc["final_created"] is False

    def test_accept_then_deposit_succeeds_positive_control(self, db):
        """阳性对照：accept 后 deposit 成功 —— 证明 S3/S4 的 409 是真实门禁，
        而非 deposit 通道整体不可用（排除假阳性）。"""
        ten, bid, sol, work, pkg, created = _make_chain(db, "s3c")
        tools = _mcp(db, ten.id)
        submitted = _claim_and_run(db, tools, created["dispatch"]["id"])
        proc = tools.process_dispatch_submission(submitted["id"])
        uid = _human(db, ten, "s3acc")
        rv = result_pipeline.human_review(db, ten.id, work.id, "accept",
                                          reviewed_by="human",
                                          principal_user_id=uid)
        assert rv.final_version
        dep = tools.deposit_dispatch_knowledge(
            submitted["id"], review_id=proc["review_id"],
            simulation_id=proc["simulation_id"])
        assert dep["deposited"] is True
        assert db.query(KnowledgeDocument).filter_by(tenant_id=ten.id).count() >= 1


# =====================================================================
# S4 — Deposit Without Accept Blocking
# =====================================================================

class TestS4DepositWithoutAcceptBlocking:
    """输入条件：attempt 已 SUBMITTED，但从未发生任何 Human Accept。"""

    def test_deposit_without_any_review_blocked_409(self, db):
        """执行路径：deposit → 查 ResultReview(decision=accept) 为空 → 409。
        状态变化：attempt 保持 SUBMITTED；无 KnowledgeDocument。
        安全结论：未经人工确认的外部结果不得进入知识库 → fail closed。"""
        ten, *_ , created = _make_chain(db, "s4a")
        tools = _mcp(db, ten.id)
        submitted = _claim_and_run(db, tools, created["dispatch"]["id"])
        assert db.query(ResultReview).filter_by(tenant_id=ten.id).count() == 0
        with pytest.raises(HTTPException) as ei:
            tools.deposit_dispatch_knowledge(submitted["id"])
        assert ei.value.status_code == 409
        assert "Knowledge Gate" in ei.value.detail
        assert _att(db, submitted["id"]).status == "SUBMITTED"
        assert db.query(KnowledgeDocument).filter_by(tenant_id=ten.id).count() == 0

    def test_deposit_before_submit_blocked_409(self, db):
        """输入条件：attempt 仅 RUNNING（未提交）。
        安全结论：未提交的 attempt 无结果可沉淀 → 409。"""
        ten, *_ , created = _make_chain(db, "s4b")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(claimed["id"])
        with pytest.raises(HTTPException) as ei:
            tools.deposit_dispatch_knowledge(claimed["id"])
        assert ei.value.status_code == 409


# =====================================================================
# S5 — Retry Exhaustion Handling
# =====================================================================

class TestS5RetryExhaustion:
    """输入条件：attempt 处于终态失败/过期后重试。"""

    def test_retry_rejected_for_non_terminal_attempt(self, db):
        """执行路径：retry 对 DISPATCHED / CLAIMED / SUBMITTED → 409。
        安全结论：守卫正确，禁止对进行中 attempt 开新尝试（防并发双跑）。"""
        ten, *_ , created = _make_chain(db, "s5a")
        tools = _mcp(db, ten.id)
        initial = created["attempt"]["id"]
        with pytest.raises(HTTPException) as ei:
            tools.retry_dispatch(initial)
        assert ei.value.status_code == 409
        assert "仅失败或过期" in ei.value.detail
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        with pytest.raises(HTTPException):
            tools.retry_dispatch(claimed["id"])

    def test_retry_creates_next_attempt_when_failed(self, db):
        """执行路径：attempt.status=FAILED → retry 新建 attempt_no+1（READY）。
        状态变化：新 attempt 独立 id、executor=None、lease 未设置。
        安全结论：重试不复用旧租约/旧执行器。"""
        ten, *_ , created = _make_chain(db, "s5b")
        tools = _mcp(db, ten.id)
        a = _att(db, created["attempt"]["id"])
        a.status = "FAILED"
        db.commit()
        _backdate(db, a.id)  # 满足 backoff（避免依赖真实等待）
        new = tools.retry_dispatch(a.id)
        assert new["id"] != a.id
        assert new["attempt_no"] == a.attempt_no + 1
        assert new["status"] == "READY"
        assert new["executor"] is None
        # F-2：退避与剩余次数随重试响应返回
        assert new["retry_after_seconds"] > 0
        assert new["max_retry"] == 3

    def test_retry_exhaustion_capped_at_max_retry_F2_FIXED(self, db):
        """【 F-2 已修复 】
        输入条件：连续置 FAILED 并 retry（每次满足 backoff）。
        执行路径：RetryPolicy(max_retry=3).can_retry(retries_done)；耗尽后置 FAILED 终态。
        状态变化：attempt_no 1→2→3→4；第 4 次重试被拒且旧 attempt 落 FAILED。
        安全结论：✅ 重试有上限，耗尽进入 terminal failure state。"""
        ten, *_ , created = _make_chain(db, "s5c")
        tools = _mcp(db, ten.id)
        cur = _att(db, created["attempt"]["id"])
        seen = [cur.attempt_no]
        for _ in range(3):
            cur.status = "FAILED"
            db.commit()
            _backdate(db, cur.id)
            nxt = tools.retry_dispatch(cur.id)
            cur = _att(db, nxt["id"])
            seen.append(cur.attempt_no)
        assert seen == [1, 2, 3, 4]  # 1 次初始 + 最多 3 次重试
        # 第 4 次重试（retries_done=3）被耗尽拦截
        cur.status = "FAILED"
        db.commit()
        _backdate(db, cur.id)
        with pytest.raises(HTTPException) as ei:
            tools.retry_dispatch(cur.id)
        assert ei.value.status_code == 409
        assert "retry 已耗尽" in ei.value.detail
        # 耗尽 → terminal failure state 真实落库
        assert _att(db, cur.id).status == "FAILED"
        assert "retry_exhausted" in (_att(db, cur.id).failure or "")

    def test_backoff_enforced_between_retries_F2(self, db):
        """F-2 backoff：距上次 attempt 更新不足退避时长 → 拒绝并给出 retry_after。"""
        ten, *_ , created = _make_chain(db, "s5e")
        tools = _mcp(db, ten.id)
        a = _att(db, created["attempt"]["id"])
        a.status = "FAILED"
        a.updated_at = datetime.now().isoformat()  # 刚更新 → backoff 未满足
        db.commit()
        with pytest.raises(HTTPException) as ei:
            tools.retry_dispatch(a.id)
        assert ei.value.status_code == 409
        assert "backoff" in ei.value.detail
        _backdate(db, a.id, seconds=120)
        assert tools.retry_dispatch(a.id)["retry_after_seconds"] > 0

    def test_failed_and_expired_states_reachable_F3_FIXED(self, db):
        """【 F-3 已修复 】
        FAILED：经 report_dispatch_failure（执行器上报）与 retry 耗尽两条通道真实落库。
        EXPIRED：lease 过期经 heartbeat/submit/claim 沉降真实落库。
        安全结论：✅ FAILED/EXPIRED 不再是死状态定义，retry 通道可达。"""
        ten, *_ , created = _make_chain(db, "s5d")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        # FAILED 通道 1：执行器上报失败
        failed = tools.report_dispatch_failure(claimed["id"], reason="boom")
        assert failed["status"] == "FAILED"
        assert _att(db, claimed["id"]).status == "FAILED"
        # FAILED 的 attempt 可 retry（此前通道不可达）
        _backdate(db, claimed["id"])
        assert tools.retry_dispatch(claimed["id"])["attempt_no"] == 2
        # EXPIRED 通道：lease 过期沉降
        c2 = tools.claim_dispatch(created["dispatch"]["id"])
        tools.heartbeat(c2["id"])
        _expire_lease(db, c2["id"])
        with pytest.raises(HTTPException):
            tools.heartbeat(c2["id"])
        assert _att(db, c2["id"]).status == "EXPIRED"
        # EXPIRED 亦可重试
        _backdate(db, c2["id"])
        assert tools.retry_dispatch(c2["id"])["attempt_no"] == 3


# =====================================================================
# 横切维度 — Tenant Isolation
# =====================================================================

class TestTenantIsolation:
    """跨租户 fail-closed：数据面操作一律按 auth.tenant_id 过滤。"""

    def test_cross_tenant_submit_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "tia")
        tb = tenant_svc.create_tenant(db, "tib", "Other")
        a_claimed = _mcp(db, ta.id).claim_dispatch(created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).submit_dispatch_result(a_claimed["id"], {"x": 1})

    def test_cross_tenant_deposit_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "tic")
        tb = tenant_svc.create_tenant(db, "tid", "Other")
        submitted = _claim_and_run(db, _mcp(db, ta.id), created_a["dispatch"]["id"])
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).deposit_dispatch_knowledge(submitted["id"])

    def test_cross_tenant_retry_denied(self, db):
        ta, *_ , created_a = _make_chain(db, "tie")
        tb = tenant_svc.create_tenant(db, "tif", "Other")
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).retry_dispatch(created_a["attempt"]["id"])

    def test_cross_tenant_claim_does_not_mutate_owner_attempt(self, db):
        ta, *_ , created_a = _make_chain(db, "tig")
        tb = tenant_svc.create_tenant(db, "tih", "Other")
        before = _att(db, created_a["attempt"]["id"]).status
        with pytest.raises(MCPScopeError):
            _mcp(db, tb.id).claim_dispatch(created_a["dispatch"]["id"])
        assert _att(db, created_a["attempt"]["id"]).status == before


# =====================================================================
# 横切维度 — Audit Integrity
# =====================================================================

class TestAuditIntegrity:
    """审计：生命周期写操作留痕、executor 真实、租户隔离。"""

    def test_lifecycle_ops_are_audited_with_real_executor(self, db):
        ten, *_ , created = _make_chain(db, "aua")
        tools = _mcp(db, ten.id)
        submitted = _claim_and_run(db, tools, created["dispatch"]["id"])
        rows = db.query(AuditLog).filter_by(
            tenant_id=ten.id, entity_type="external_execution_attempt",
            entity_id=submitted["id"]).all()
        acts = {r.action for r in rows}
        assert {"claim", "heartbeat", "submit"} <= acts
        for r in rows:
            d = json.loads(r.detail)
            assert d.get("executor") == WORKBUDDY_EXECUTOR
            assert d.get("simulated") is False

    def test_audit_rows_are_tenant_scoped(self, db):
        ta, *_ , created_a = _make_chain(db, "aub")
        tb = tenant_svc.create_tenant(db, "auc", "Other")
        _claim_and_run(db, _mcp(db, ta.id), created_a["dispatch"]["id"])
        rows = db.query(AuditLog).filter_by(
            entity_type="external_execution_attempt").all()
        assert rows and all(r.tenant_id == ta.id for r in rows)

    def test_denied_deposit_is_audited_F4_FIXED(self, db):
        """【 F-4 已修复 】
        输入条件：一次被 Human Gate 拒绝的 deposit（从未人工确认）。
        执行路径：MCP 层捕获异常 → _audit_denied → 写 AuditLog(action="deposit.denied")。
        安全结论：✅ 被拒绝的尝试有取证轨迹，reason_code=no_human_accept。"""
        ten, *_ , created = _make_chain(db, "aud")
        tools = _mcp(db, ten.id)
        submitted = _claim_and_run(db, tools, created["dispatch"]["id"])
        with pytest.raises(HTTPException):
            tools.deposit_dispatch_knowledge(submitted["id"])
        rows = db.query(AuditLog).filter_by(
            tenant_id=ten.id, entity_type="external_execution_attempt",
            entity_id=submitted["id"], action="deposit.denied").all()
        assert len(rows) == 1
        d = json.loads(rows[0].detail)
        assert d.get("denied") is True
        assert d.get("reason_code") == "no_human_accept"
        assert d.get("executor") == WORKBUDDY_EXECUTOR


# =====================================================================
# 横切维度 — Execution State Machine
# =====================================================================

class TestExecutionStateMachine:
    """状态机：合法迁移可达、非法迁移被拒。"""

    def test_submit_before_claim_rejected(self, db):
        """输入条件：attempt 仍 DISPATCHED（未被 claim，executor=None）。
        执行路径：submit 先校验 lease holder（payload.executor != a.executor）
                 → 403，该校验早于状态校验。
        状态变化：不变（仍 DISPATCHED）。
        安全结论：未持有租约者一律拒绝（403），先身份后状态，fail closed 顺序正确。"""
        ten, *_ , created = _make_chain(db, "sma")
        with pytest.raises(HTTPException) as ei:
            _mcp(db, ten.id).submit_dispatch_result(
                created["attempt"]["id"], {"x": 1})
        assert ei.value.status_code == 403
        assert "executor 与 lease 不匹配" in ei.value.detail
        assert _att(db, created["attempt"]["id"]).status == "DISPATCHED"

    def test_process_before_submit_rejected_409(self, db):
        ten, *_ , created = _make_chain(db, "smb")
        tools = _mcp(db, ten.id)
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        with pytest.raises(HTTPException) as ei:
            tools.process_dispatch_submission(claimed["id"])
        assert ei.value.status_code == 409
        assert "仅 SUBMITTED" in ei.value.detail

    def test_claim_after_submit_rejected_409(self, db):
        ten, *_ , created = _make_chain(db, "smc")
        tools = _mcp(db, ten.id)
        submitted = _claim_and_run(db, tools, created["dispatch"]["id"])
        with pytest.raises(HTTPException) as ei:
            tools.claim_dispatch(created["dispatch"]["id"])
        assert ei.value.status_code == 409
        assert "已提交" in ei.value.detail

    def test_double_claim_while_lease_active_rejected_409(self, db):
        ten, *_ , created = _make_chain(db, "smd")
        tools = _mcp(db, ten.id)
        tools.claim_dispatch(created["dispatch"]["id"])
        with pytest.raises(HTTPException) as ei:
            tools.claim_dispatch(created["dispatch"]["id"])
        assert ei.value.status_code == 409
        assert "lease 未过期" in ei.value.detail

    def test_happy_path_transition_sequence(self, db):
        """合法迁移序列：DISPATCHED → CLAIMED → RUNNING → SUBMITTED。"""
        ten, *_ , created = _make_chain(db, "sme")
        tools = _mcp(db, ten.id)
        assert _att(db, created["attempt"]["id"]).status == "DISPATCHED"
        claimed = tools.claim_dispatch(created["dispatch"]["id"])
        assert _att(db, claimed["id"]).status == "CLAIMED"
        hb = tools.heartbeat(claimed["id"])
        assert hb["status"] == "RUNNING"
        submitted = tools.submit_dispatch_result(claimed["id"], {"content": "ok"})
        assert submitted["status"] == "SUBMITTED"
