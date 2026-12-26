import hashlib, json
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session
from execution_runtime.transaction import commit_or_flush, operation_commit
from rbac import has_permission
from database import get_db, serialize
from models import (
    AITaskPackage, ExternalDispatch, ExternalExecutionAttempt,
    LegacyUserMembership, TenantUser, User,
)
from auth import get_optional_current_user
from legacy_tenant_http import resolve_tenant_for_user
from safe_errors import internal_error

router = APIRouter(prefix="/api/external-dispatch", tags=["external-dispatch"])
STATUSES = {"READY", "DISPATCHED", "CLAIMED", "RUNNING", "SUBMITTED", "FAILED", "EXPIRED", "CANCELLED"}

# =====================================================================
# TASK-V1.4.0-WAVE1-UNSEAL-EXTERNAL-DISPATCH-FIX-001（受控解封修复）
# 授权范围：仅「external dispatch lifecycle」（本文件）+「MCP dispatch execution path」。
# 约束：不新增第二执行权威；不绕过 Gateway/MCP 边界；不修改其他 WAVE1 模块。
# 修复：F-1 submit 校验 lease / F-2 RetryPolicy 接入 / F-3 FAILED·EXPIRED 可达 /
#      F-4 拒绝路径审计（审计写点在 mcp_tools）。
# =====================================================================
from execution_runtime.retry import RetryPolicy

# 派发重试策略：max_retry=3（1 次初始 + 最多 3 次重试），指数退避 1s→2s→4s（上限 60s）
DISPATCH_RETRY_POLICY = RetryPolicy(max_retry=3, base_delay_seconds=1.0, max_delay_seconds=60.0)


def _lease_active(a, now=None) -> bool:
    """lease 是否有效（未设置或已过期均视为无效）。"""
    now = now or datetime.now()
    return bool(a.lease_expires_at) and a.lease_expires_at > now.isoformat()


def _settle_expired_lease(db, a, *, commit: bool = True) -> bool:
    """F-3：lease 过期的 CLAIMED/RUNNING 惰性沉降为 EXPIRED 并真实落库。

    修复前 EXPIRED 仅为 STATUSES 中的字面量，全仓无任何代码写入 → 死状态定义。
    返回 True 表示本次发生了 CLAIMED/RUNNING → EXPIRED 迁移。
    """
    if a.status in ("CLAIMED", "RUNNING") and not _lease_active(a):
        a.status = "EXPIRED"
        a.updated_at = datetime.now().isoformat()
        commit_or_flush(db, commit=commit)
        return True
    return False


def _parse_ts(value):
    """解析 attempt 时间戳（兼容 isoformat 与 '%Y-%m-%d %H:%M'）。"""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        pass
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M")
    except Exception:
        return None

# Phase 29 RC — External Dispatch 身份边界（控制面 / 执行器数据面分离）：
# - 执行器数据面（claim/heartbeat/submit/process/deposit/retry）只允许经 MCP
#   authenticated executor 以「Python 函数内部复用」方式调用（user=None）。
# - 这些操作若经 HTTP 到达（PROTECTED 已强制 require_password_current → user 非 None），
#   一律拒绝：人类会话不得直接驱动执行器生命周期（防 bypass / forged executor）。
# - 执行器身份由 mcp_tools 固定为 WORKBUDDY_EXECUTOR + MCPAuthContext.tenant_id，
#   绝不来自请求字段 / 用户自报姓名 / 任意 HTTP session / 客户端 tenant_id。
def _is_http_human(user) -> bool:
    """区分「人类 HTTP 调用」与「MCP 内部函数复用」。

    HTTP 请求经 FastAPI 依赖注入得到真实 ``User`` 实例；MCP 以纯函数调用并省略
    该参数时，参数拿到的是 FastAPI 的 ``Depends`` 标记对象（或 None）——两者都不是
    ``User`` 实例，据此判定为非人类（执行器数据面放行）。
    """
    return isinstance(user, User)


def _deny_human_executor(user: Optional[User], op: str) -> None:
    """执行器数据面守卫：人类 HTTP 会话调用执行器操作 → 403。"""
    if _is_http_human(user):
        raise HTTPException(
            status_code=403,
            detail=f"{op} 属 External Executor 数据面，仅经 MCP authenticated executor 调用，人类会话禁止使用")

# Phase 28 — lease TTL（claim/heartbeat 续约窗口）。WorkBuddy 经 MCP 接入时
# 必须周期性 heartbeat 续约，否则 lease 过期触发 recovery（重新 claim）。
LEASE_TTL_MINUTES = 10

def _audit(db, tenant_id: int, *, user, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "",
           principal=None, commit: bool = True) -> None:
    """Phase 43：派发/尝试状态流转审计。

    执行端（data plane）调用时 ``user`` 为 None → user_id 记 None（真实情况：
    机器执行器），但 tenant/attempt/executor 坐标仍然留痕，可追溯。
    """
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal if principal is not None else principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail, commit=commit)


def _callback_principal(db: Session, tenant_id: int, supplied) -> TenantUser:
    """Resolve a server-held principal again from persisted identity and RBAC.

    An object supplied by an internal caller is only a lookup hint, never proof
    of identity. HTTP clients cannot supply this trusted server-side reference.
    """
    if not isinstance(supplied, TenantUser):
        raise HTTPException(403, "CALLBACK_IDENTITY_REQUIRED")
    principal_id = supplied.id
    if isinstance(principal_id, bool) or not isinstance(principal_id, int):
        raise HTTPException(403, "CALLBACK_IDENTITY_REQUIRED")
    principal = db.query(TenantUser).filter_by(
        id=principal_id, tenant_id=tenant_id, status="active").first()
    if principal is None:
        raise HTTPException(403, "CALLBACK_IDENTITY_REQUIRED")
    binding = db.query(LegacyUserMembership).filter_by(
        tenant_id=tenant_id, tenant_user_id=principal.id).first()
    legacy_user = None if binding is None else db.query(User).filter_by(
        id=binding.user_id).first()
    if not binding or not binding.bridge_bound_at or legacy_user is None:
        raise HTTPException(403, "CALLBACK_IDENTITY_REQUIRED")
    if not has_permission(db, tenant_id, principal.id, "tender.write"):
        raise HTTPException(403, "CALLBACK_IDENTITY_REQUIRED")
    return principal


def _commit_operation(db: Session, *, deferred: bool) -> None:
    commit_or_flush(db, commit=operation_commit(deferred))


def _executor_tenant(authenticated_principal, requested) -> int:
    """BP-SEC-POLICY-14（R-13-01）：执行器数据面的租户必须来自认证主体。

    - 认证主体存在：以其 tenant_id 为准；客户端值仅作一致性校验（不符 → 404，不泄露存在性）。
    - 无认证主体：拒绝默认租户，客户端必须显式给出 tenant_id（缺失 → 403 fail-closed）。
    """
    if isinstance(authenticated_principal, TenantUser):
        tid = authenticated_principal.tenant_id
        if requested is not None:
            try:
                if int(requested) != tid:
                    raise HTTPException(404, "attempt 不存在或无权访问")
            except (TypeError, ValueError):
                raise HTTPException(404, "attempt 不存在或无权访问")
        return tid
    if requested is None:
        raise HTTPException(403, "缺少租户上下文，执行器必须声明 tenant_id")
    try:
        tid = int(requested)
    except (TypeError, ValueError):
        raise HTTPException(403, "缺少租户上下文，执行器必须声明 tenant_id")
    if tid <= 0:
        raise HTTPException(403, "缺少租户上下文，执行器必须声明 tenant_id")
    return tid


def _attempt(db, tenant_id, attempt_id):
    x = db.query(ExternalExecutionAttempt).filter_by(id=attempt_id, tenant_id=tenant_id).first()
    if not x: raise HTTPException(404, "attempt 不存在或无权访问")
    return x

def _attempt_context(db, attempt):
    dispatch = db.query(ExternalDispatch).filter_by(id=attempt.dispatch_id, tenant_id=attempt.tenant_id).first()
    if not dispatch: raise HTTPException(404, "dispatch 不存在或无权访问")
    package = db.query(AITaskPackage).filter_by(task_id=dispatch.task_id, tenant_id=attempt.tenant_id).first()
    if not package: raise HTTPException(404, "Task Scope 不存在或未授权")
    try: task_input = json.loads(package.input_json or "{}")
    except Exception: task_input = {}
    return dispatch, package, task_input

@router.post("")
def create_dispatch(payload: dict = Body(...), db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user), *, defer_commit: bool = False):
    # CONTROL PLANE：人类发起派发。tenant 由会话+成员关系推导（客户端 tenant_id 仅为选择项）。
    tenant_id = resolve_tenant_for_user(db, user.id, payload.get("tenant_id")) if _is_http_human(user) else _executor_tenant(None, payload.get("tenant_id"))
    # BP-SEC-POLICY-02（C2）：派发属竞标代理域写操作，沿用 gateway 既有权约
    # ``bid.agent.dispatch``（external_agent_gateway.py:78）。仅对 HTTP 人类路径生效，
    # 内部/执行器调用（defer_commit 等）保持原有语义不变。
    if _is_http_human(user):
        from routers.bidops import _require_project_permission
        _require_project_permission(db, user, tenant_id, "bid.agent.dispatch")
    task_id = payload.get("task_id"); requested_by = payload.get("requested_by")
    pkg = db.query(AITaskPackage).filter_by(task_id=task_id, tenant_id=tenant_id).first()
    if not pkg or not requested_by: raise HTTPException(400, "有效 task_id 和 requested_by 必填")
    try:
        task_input = json.loads(pkg.input_json or "{}")
    except json.JSONDecodeError:
        task_input = {}
    if task_input.get("external_agent_task_id") is not None:
        raise HTTPException(409, "TASK-005 执行只能经 Gateway dispatch_task 创建")
    d = ExternalDispatch(tenant_id=tenant_id, task_id=task_id, requested_by=requested_by, status="READY"); db.add(d); db.flush()
    # attempt 初始状态 DISPATCHED：表示已发布到外部执行器可领取队列
    # （生命周期：DISPATCHED → CLAIMED → RUNNING → SUBMITTED）。
    a = ExternalExecutionAttempt(tenant_id=tenant_id, dispatch_id=d.id, attempt_no=1, idempotency_key=payload.get("idempotency_key") or f"dispatch-{d.id}-1", status="DISPATCHED"); db.add(a); db.flush()
    _audit(db, tenant_id, user=user, entity_type="external_dispatch",
           action="dispatch", entity_id=d.id,
           detail=f"task={task_id} requested_by={requested_by} attempt={a.id}",
           commit=False)
    _commit_operation(db, deferred=defer_commit)
    db.refresh(a)
    return {"dispatch": serialize(d), "attempt": serialize(a)}

@router.get("")
def list_dispatches(tenant_id: int = None, db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user)):
    # CONTROL PLANE（读）：人类查看 + MCP 内部复用；tenant 由会话推导（HTTP）或内部上下文（MCP）。
    tid = resolve_tenant_for_user(db, user.id, tenant_id) if _is_http_human(user) else (tenant_id or 1)
    rows = db.query(ExternalDispatch).filter_by(tenant_id=tid).order_by(ExternalDispatch.id.desc()).all()
    out = []
    for dispatch in rows:
        attempts = db.query(ExternalExecutionAttempt).filter_by(tenant_id=tid, dispatch_id=dispatch.id).order_by(ExternalExecutionAttempt.attempt_no).all()
        item = serialize(dispatch); item["attempts"] = [serialize(x) for x in attempts]; out.append(item)
    return out

@router.post("/{dispatch_id}/claim")
def claim(dispatch_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user), authenticated_principal=None, *, defer_commit: bool = False):
    _deny_human_executor(user, "claim")  # EXECUTOR DATA PLANE
    tenant_id = _executor_tenant(authenticated_principal, payload.get("tenant_id")); executor = payload.get("executor")
    a = db.query(ExternalExecutionAttempt).filter_by(dispatch_id=dispatch_id, tenant_id=tenant_id).order_by(ExternalExecutionAttempt.attempt_no.desc()).with_for_update().first()
    if not a or not executor: raise HTTPException(400, "可领取 attempt 或 executor 不存在")
    now = datetime.now()
    # F-3：过期租约先沉降为 EXPIRED（真实落库），再按可领取判定处理
    _settle_expired_lease(db, a, commit=False)
    lease_active = _lease_active(a, now)
    if a.status == "SUBMITTED":
        raise HTTPException(409, "attempt 已提交，不可重复领取")
    if a.status == "FAILED":
        raise HTTPException(409, "attempt 已失败，请使用 retry 创建新 attempt")
    # 已 CLAIMED/RUNNING 且 lease 未过期 → 拒绝（防止双执行）
    if a.status in ("CLAIMED", "RUNNING") and lease_active:
        raise HTTPException(409, "attempt 正在执行，lease 未过期")
    # 可领取：READY/DISPATCHED，或 EXPIRED（recovery 重新认领）
    a.status = "CLAIMED"; a.executor = executor
    a.lease_expires_at = (now + timedelta(minutes=LEASE_TTL_MINUTES)).isoformat()
    a.heartbeat_at = None
    _audit(db, tenant_id, user=user, entity_type="external_attempt",
           action="claim", entity_id=a.id,
           detail=f"executor={executor} dispatch={a.dispatch_id}", commit=False)
    _commit_operation(db, deferred=defer_commit)
    return serialize(a)

@router.post("/fallback-scan")
def fallback_scan(
    payload: dict = Body(default=None),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_current_user),
):
    """D-01 兜底**候选扫描**：标记「可接手」的派发，**不执行**。

    用户裁定：阈值 10 分钟（与 lease 一致）、仅标记 + 人工触发、lease 未过期不可接手。
    扫描本身写一条审计（`fallback_scan`），便于追溯"何时发现过外部失联"。
    """
    if not _is_http_human(user):
        raise HTTPException(403, "兜底扫描必须由人工/控制面触发")
    opts = payload if isinstance(payload, dict) else {}
    tenant_id = resolve_tenant_for_user(db, user.id, opts.get("tenant_id"))

    from platform_fallback import FALLBACK_TIMEOUT_MINUTES, evaluate_candidates
    candidates = evaluate_candidates(db, tenant_id)

    from audit_ops import audit_write, principal_of
    ids = [c["attempt_id"] for c in candidates]
    audit_write(db, tenant_id, entity_type="external_attempt", action="fallback_scan",
                principal=principal_of(db, tenant_id, user),
                detail=f"count={len(candidates)} attempts={','.join(map(str, ids))[:400]}")

    return {
        "timeout_minutes": FALLBACK_TIMEOUT_MINUTES,
        "count": len(candidates),
        "candidates": candidates,
        "requires_human_trigger": True,
        "note": "标记不等于执行：请对目标 dispatch 调用 execute-platform",
    }


@router.post("/{dispatch_id}/execute-platform")
def execute_platform(
    dispatch_id: int,
    payload: dict = Body(default=None),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_current_user),
):
    """CONTROL PLANE：由**平台内置执行器**执行本派发（D-01）。

    与外部执行器（claim/heartbeat/submit）的关系：
    - 同一 attempt 状态机（CLAIMED→RUNNING→SUBMITTED）与同一 lease 语义；
    - 但 ``executor_kind=platform``、``executor=platform``，审计记
      ``execute_internal``（**不是** submit），产物只进 AWAITING_REVIEW（Human Gate 不变）；
    - 外部执行器已领取的 attempt 一律拒绝（避免双执行）。

    必须由人工/控制面触发：MCP 内部函数复用（非 User）一律 403。
    """
    if not _is_http_human(user):
        raise HTTPException(403, "平台执行必须由人工/控制面触发")
    opts = payload if isinstance(payload, dict) else {}
    tenant_id = resolve_tenant_for_user(db, user.id, opts.get("tenant_id"))
    from platform_executor import PlatformExecutionError, execute_dispatch_platform
    try:
        out = execute_dispatch_platform(db, tenant_id, dispatch_id, user)
    except PlatformExecutionError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    attempt = db.query(ExternalExecutionAttempt).filter_by(id=out["attempt_id"]).first()
    out["attempt"] = serialize(attempt) if attempt else None
    return out


@router.post("/attempts/{attempt_id}/heartbeat")
def heartbeat(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user), authenticated_principal=None, *, defer_commit: bool = False):
    """lease 续约 + 首次心跳将 CLAIMED 推进到 RUNNING（生命周期 RUNNING 态）。"""
    _deny_human_executor(user, "heartbeat")  # EXECUTOR DATA PLANE
    tenant_id = _executor_tenant(authenticated_principal, payload.get("tenant_id")); a = _attempt(db, tenant_id, attempt_id)
    if not payload.get("executor") or payload.get("executor") != a.executor: raise HTTPException(403, "executor 与 lease 不匹配")
    # F-3：lease 过期先沉降为 EXPIRED（真实落库）
    _settle_expired_lease(db, a, commit=False)
    if a.status == "EXPIRED":
        raise HTTPException(409, "lease 已过期，请重新 claim")
    if a.status not in ("CLAIMED", "RUNNING"): raise HTTPException(409, "attempt 未被合法 claim")
    now = datetime.now()
    started = a.status == "CLAIMED"
    a.heartbeat_at = now.isoformat()
    if started: a.status = "RUNNING"
    a.lease_expires_at = (now + timedelta(minutes=LEASE_TTL_MINUTES)).isoformat()
    # 心跳属高频 liveness 信号：仅首次（CLAIMED→RUNNING）落审计，避免刷表；
    # 后续续约证据在 attempt.heartbeat_at / lease_expires_at 本身（可追溯）。
    if started:
        _audit(db, tenant_id, user=user, entity_type="external_attempt",
               action="heartbeat_start", entity_id=a.id,
               detail=f"executor={a.executor}", commit=False)
    _commit_operation(db, deferred=defer_commit)
    return serialize(a)

@router.post("/attempts/{attempt_id}/submit")
def submit(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user), authenticated_principal=None, *, defer_commit: bool = False):
    _deny_human_executor(user, "submit")  # EXECUTOR DATA PLANE
    tenant_id = _executor_tenant(authenticated_principal, payload.get("tenant_id")); a = _attempt(db, tenant_id, attempt_id)
    collaboration_result = None
    if not payload.get("executor") or payload.get("executor") != a.executor:
        raise HTTPException(403, "executor 与 lease 不匹配")
    _, callback_package, callback_input = _attempt_context(db, a)
    if callback_input.get("external_agent_task_id") is not None:
        principal = _callback_principal(db, tenant_id, authenticated_principal)
        from external_agent_execution_bridge import stage_callback_result
        collaboration_result = stage_callback_result(
            db, tenant_id, attempt_id, payload.get("result") or {},
            executor=payload["executor"], principal_id=principal.id,
            commit=False)
        _audit(db, tenant_id, user=user, entity_type="external_attempt",
               action="submit", entity_id=a.id, principal=principal,
               detail=f"collaboration_task={callback_input['external_agent_task_id']} executor={a.executor}",
               commit=False)
        _commit_operation(db, deferred=defer_commit)
        return {"status": a.status, "collaboration": collaboration_result,
                "external_result_is_final": False}
    raw = json.dumps(payload.get("result") or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":")); digest = hashlib.sha256(raw.encode()).hexdigest()
    if a.status == "SUBMITTED":
        if a.submission_digest == digest: return serialize(a)
        raise HTTPException(409, "同一 attempt 重复提交内容冲突")
    # F-1：lease 必须有效——过期执行器不得提交结果（修复前 submit 完全不校验 lease，
    # 与 heartbeat 的过期拒绝语义自相矛盾，可导致陈旧结果落库）。
    # 已 SUBMITTED 的幂等重投递已在上面返回，不受此约束影响。
    if _settle_expired_lease(db, a, commit=False) or not _lease_active(a):
        raise HTTPException(409, "lease 已过期，禁止提交结果，请重新 claim")
    if a.status not in ("CLAIMED", "RUNNING") or not a.executor: raise HTTPException(409, "attempt 未被合法 claim")
    _, _, task_input = _attempt_context(db, a)
    job_id = task_input.get("job_id")
    if job_id is not None:
        from job import get_job, transition_job, set_job_result, PENDING, RUNNING, AWAITING_REVIEW
        job = get_job(db, int(job_id))
        if job.tenant_id != tenant_id: raise HTTPException(404, "Job 不存在或无权访问")
        if job.status == PENDING: transition_job(db, job.id, RUNNING, commit=False)
        if get_job(db, job.id).status == RUNNING: transition_job(db, job.id, AWAITING_REVIEW, commit=False)
        if get_job(db, job.id).status != AWAITING_REVIEW: raise HTTPException(409, "Job 状态不可接收 external result")
        set_job_result(db, job.id, payload.get("result") or {}, commit=False)
    a.status="SUBMITTED"; a.submission_digest=digest; a.updated_at=datetime.now().isoformat()
    _audit(db, tenant_id, user=user, entity_type="external_attempt",
           action="submit", entity_id=a.id,
           detail=f"job={job_id} digest={digest[:12]} executor={a.executor}",
           commit=False)
    _commit_operation(db, deferred=defer_commit)
    out = serialize(a); out["job_id"] = job_id; out["external_result_is_final"] = False
    if collaboration_result is not None:
        out["collaboration"] = collaboration_result
    return out

@router.post("/attempts/{attempt_id}/process")
def process_submitted(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user), authenticated_principal=None, *, defer_commit: bool = False):
    _deny_human_executor(user, "process")  # EXECUTOR DATA PLANE
    tenant_id = _executor_tenant(authenticated_principal, payload.get("tenant_id")); a = _attempt(db, tenant_id, attempt_id)
    if a.status != "SUBMITTED": raise HTTPException(409, "仅 SUBMITTED attempt 可进入评审")
    _, _, task_input = _attempt_context(db, a); job_id = task_input.get("job_id")
    if not job_id: raise HTTPException(400, "Task Package 未绑定 AIJob")
    import result_pipeline
    try: result = result_pipeline.process_result(
        db, tenant_id, int(job_id), commit=False)
    except result_pipeline.ResultPipelineError as exc:
        # 结果管线已声明的业务错误（未就绪/来源不一致/缺少可评审正文）：
        # 保留 400 与原文，调用方需要这句话才能修正。REPAIR-47A-18
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        # REPAIR-47A-18：原为 `except Exception -> 400 str(exc)`，把数据库/编程
        # 缺陷一并当成客户端错误并回显原文。未知异常一律脱敏 500。
        raise internal_error(exc, event="external_dispatch.process") from exc
    _audit(db, tenant_id, user=user, entity_type="external_attempt",
           action="process", entity_id=a.id, detail=f"job={job_id}", commit=False)
    _commit_operation(db, deferred=defer_commit)
    result["human_accept_required"] = True
    result["final_created"] = False
    return result

@router.post("/attempts/{attempt_id}/deposit-knowledge")
def deposit_accepted(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user), authenticated_principal=None, *, defer_commit: bool = False):
    _deny_human_executor(user, "deposit-knowledge")  # EXECUTOR DATA PLANE
    tenant_id = _executor_tenant(authenticated_principal, payload.get("tenant_id")); a = _attempt(db, tenant_id, attempt_id)
    if a.status != "SUBMITTED": raise HTTPException(409, "仅已提交结果可沉淀")
    _, _, task_input = _attempt_context(db, a); job_id = task_input.get("job_id")
    from models import ResultReview, Solution, KnowledgeDocument
    accepted = db.query(ResultReview).filter_by(tenant_id=tenant_id, job_id=job_id, decision="accept").order_by(ResultReview.id.desc()).first()
    if not accepted or not accepted.final_version: raise HTTPException(409, "Knowledge Gate: 必须先 Human Accept 并产生 Final")
    solution = db.query(Solution).filter_by(id=accepted.solution_id, tenant_id=tenant_id).first()
    if not solution: raise HTTPException(404, "Final 方案不存在或无权访问")
    existing = db.query(KnowledgeDocument).filter_by(tenant_id=tenant_id, source_type="external_attempt", source_id=a.id).first()
    if existing: return {"deposited": True, "knowledge_document_ids": [existing.id], "idempotent": True}
    import flywheel
    ids = flywheel.build_flywheel().deposit_knowledge(db, tenant_id, solution.tender_id, project_id=task_input.get("project_id"), review_id=payload.get("review_id"), simulation_id=payload.get("simulation_id"), confirmed=True, commit=False)
    for doc in db.query(KnowledgeDocument).filter(KnowledgeDocument.id.in_(ids)).all():
        doc.source = "external-final-retrospective"; doc.source_type = "external_attempt"; doc.source_id = a.id; doc.content_hash = a.submission_digest
    _audit(db, tenant_id, user=user, entity_type="knowledge_deposit",
           action="deposit", entity_id=a.id,
           detail=f"job={job_id} docs={len(ids)} final_version={accepted.final_version}", commit=False)
    _commit_operation(db, deferred=defer_commit)
    return {"deposited": bool(ids), "knowledge_document_ids": ids, "source_attempt_id": a.id, "final_version": accepted.final_version}

@router.post("/attempts/{attempt_id}/retry")
def retry(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user), authenticated_principal=None, *, defer_commit: bool = False):
    # EXECUTOR DATA PLANE；唯一例外：**平台内置执行器**（D-01）由人工/控制面触发，
    # 其失败重试同样允许人工发起（否则平台执行一旦失败就无人可救）。
    # 外部执行器的 attempt 仍严格禁止人类会话调用 retry。
    if _is_http_human(user):
        # 先按传入 tenant 取 attempt，判断执行者类型
        _tid = resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
        _a = db.query(ExternalExecutionAttempt).filter_by(
            id=attempt_id, tenant_id=_tid).first()
        if _a is None or _a.executor_kind != "platform":
            _deny_human_executor(user, "retry")
    else:
        _deny_human_executor(user, "retry")
    tenant_id = _executor_tenant(authenticated_principal, payload.get("tenant_id")); old = _attempt(db, tenant_id, attempt_id)
    if old.status not in ("FAILED", "EXPIRED"): raise HTTPException(409, "仅失败或过期 attempt 可重试")

    # F-2：RetryPolicy 接入真实 retry lifecycle（修复前无任何上限，attempt_no 可无限增长）
    siblings = db.query(ExternalExecutionAttempt).filter_by(
        tenant_id=tenant_id, dispatch_id=old.dispatch_id).count()
    retries_done = max(siblings - 1, 0)          # 已发生的重试次数（0-based）
    policy = DISPATCH_RETRY_POLICY

    if not policy.can_retry(retries_done):
        # F-2 耗尽 → F-3 terminal failure state：FAILED 真实落库（此前无写入通道）
        old.status = "FAILED"
        old.failure = f"retry_exhausted: max_retry={policy.max_retry}"
        old.updated_at = datetime.now().isoformat()
        _commit_operation(db, deferred=defer_commit)
        raise HTTPException(409, f"retry 已耗尽（max_retry={policy.max_retry}），attempt 已进入终态 FAILED")

    # F-2 backoff：指数退避强制生效（距上一次 attempt 更新不足 backoff 则拒绝）
    backoff = policy.calculate_delay(retries_done)
    last_ts = _parse_ts(old.updated_at) or _parse_ts(old.created_at)
    if last_ts is not None:
        elapsed = (datetime.now() - last_ts).total_seconds()
        if elapsed < backoff:
            raise HTTPException(409, f"backoff 未满足，请在 {backoff:.1f}s 后重试")

    a = ExternalExecutionAttempt(tenant_id=tenant_id, dispatch_id=old.dispatch_id, attempt_no=old.attempt_no+1, idempotency_key=payload.get("idempotency_key") or f"retry-{old.dispatch_id}-{old.attempt_no+1}", status="READY"); db.add(a); db.flush()
    _audit(db, tenant_id, user=user, entity_type="external_attempt",
           action="retry", entity_id=a.id,
           detail=f"from={old.id} attempt_no={a.attempt_no} retries_done={retries_done}", commit=False)
    _commit_operation(db, deferred=defer_commit)
    db.refresh(a)
    out = serialize(a)
    out["retry_after_seconds"] = backoff
    out["max_retry"] = policy.max_retry
    out["retries_remaining"] = policy.max_retry - (retries_done + 1)
    return out


@router.post("/attempts/{attempt_id}/fail")
def fail_attempt(attempt_id: int, payload: dict = Body(...), db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_current_user), authenticated_principal=None, *, defer_commit: bool = False):
    """F-3：执行器上报失败 → FAILED 真实落库。

    修复前全仓无任何通道把 ExternalExecutionAttempt.status 写为 FAILED
    （business_ai_launcher 的 FAILED 作用于 AIJob 而非 attempt），
    导致 retry 的入口条件 FAILED 永不成立 → retry 通道不可达的死状态。
    """
    _deny_human_executor(user, "fail")  # EXECUTOR DATA PLANE
    tenant_id = _executor_tenant(authenticated_principal, payload.get("tenant_id")); a = _attempt(db, tenant_id, attempt_id)
    if not payload.get("executor") or payload.get("executor") != a.executor:
        raise HTTPException(403, "executor 与 lease 不匹配")
    if a.status == "SUBMITTED":
        raise HTTPException(409, "已提交 attempt 不可标记失败")
    if a.status == "FAILED":
        return serialize(a)  # 幂等：重复上报不产生副作用
    a.status = "FAILED"
    a.failure = payload.get("reason") or "executor_reported_failure"
    a.updated_at = datetime.now().isoformat()
    _audit(db, tenant_id, user=user, entity_type="external_attempt",
           action="fail", entity_id=a.id, detail=f"reason={a.failure[:120]}",
           commit=False)
    _commit_operation(db, deferred=defer_commit)
    return serialize(a)
