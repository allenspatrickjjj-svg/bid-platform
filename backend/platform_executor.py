"""D-01（Phase 49）— 平台内置执行器：平台可直接执行已派发的任务包。

授权依据：`docs/authorization-decisions-v1.2.md` D-01（用户裁决「引入真实内置 executor」）。

四条实施约束（务必遵守）：
1. **不得绕过 Human Gate**：产物只进 `AWAITING_REVIEW`（AIJob 状态），
   Final 仍须 Human Accept；本模块不调用 result_pipeline、不创建 Final。
2. **必须区分执行者**：attempt.executor_kind 写 `platform`（外部回传为 `external`），
   `executor` 字段写 `platform`，禁止伪装成外部执行器。
3. **审计 action 区分**：平台执行记 `execute_internal`（成功）/`execute_internal_failed`，
   **不**复用外部回传的 `submit`。
4. **沿用既有 lease / retry 语义**：与 external_dispatch 同一 LEASE_TTL（10 分钟），
   失败落 `FAILED` 后交给既有 `/attempts/{id}/retry`（RetryPolicy 已有上限与退避），
   不引入第二套重试机制。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from execution_runtime.retry import RetryPolicy
from models import AITaskPackage, ExternalDispatch, ExternalExecutionAttempt

#: 与 external_dispatch 保持一致（同一租约语义，避免两套超时）。
LEASE_TTL_MINUTES = 10
PLATFORM_EXECUTOR_NAME = "platform"

#: 平台执行失败后由既有 retry 通道接手（此处仅声明语义，不重复实现退避）。
PLATFORM_EXECUTOR_RETRY_POLICY = RetryPolicy(
    max_retry=3, base_delay_seconds=1.0, max_delay_seconds=60.0)


class PlatformExecutionError(Exception):
    """平台执行失败（status_code 用于映射 HTTP）。"""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _audit(db: Session, tenant_id: int, user, *, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type="external_attempt", action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


def _digest(payload) -> str:
    raw = json.dumps(payload or {}, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def execute_dispatch_platform(db: Session, tenant_id: int, dispatch_id: int,
                              user, ai_service=None) -> dict:
    """用平台内置执行器执行一次派发。

    返回 `{"attempt": ..., "job_id": ..., "external_result_is_final": False}`。
    任何「能力不可用 / 执行异常」都**诚实失败**（不伪造成功结果）。
    """
    dispatch = (db.query(ExternalDispatch)
                .filter_by(id=dispatch_id, tenant_id=tenant_id).first())
    if not dispatch:
        raise PlatformExecutionError("dispatch 不存在或无权访问", 404)

    attempt = (db.query(ExternalExecutionAttempt)
               .filter_by(dispatch_id=dispatch.id, tenant_id=tenant_id)
               .order_by(ExternalExecutionAttempt.attempt_no.desc()).first())
    if not attempt:
        raise PlatformExecutionError("dispatch 尚无 attempt", 404)

    if attempt.executor_kind == "platform" and attempt.status == "SUBMITTED":
        raise PlatformExecutionError("该 attempt 已由平台执行完成", 409)
    if attempt.status in ("SUBMITTED",):
        raise PlatformExecutionError("attempt 已提交，不可重复执行", 409)
    # 规则 3（用户裁定）：外部 lease **未过期** 一律不可接手；过期才允许兜底接管。
    takeover = False
    if attempt.executor_kind == "external" and attempt.status in ("CLAIMED", "RUNNING"):
        from platform_fallback import lease_active
        if lease_active(attempt):
            raise PlatformExecutionError(
                "外部执行器仍持有有效 lease（未过期），平台不得接手", 409)
        takeover = True
    if attempt.status == "FAILED":
        raise PlatformExecutionError("attempt 已失败，请使用 retry 创建新 attempt", 409)

    package = (db.query(AITaskPackage)
               .filter_by(task_id=dispatch.task_id, tenant_id=tenant_id).first())
    if not package:
        raise PlatformExecutionError("Task Scope 不存在或未授权", 404)

    try:
        task_input = json.loads(package.input_json or "{}")
    except Exception:
        task_input = {}
    if not isinstance(task_input, dict):
        task_input = {}

    capability = (task_input.get("capability")
                  or _capability_for(task_input.get("task_type")))
    if not capability:
        raise PlatformExecutionError(
            "任务包未声明可执行的 capability（平台不猜测任务类型）")

    svc = ai_service
    if svc is None:
        from ai.service import get_service
        svc = get_service()
    if not svc.is_available(capability):
        raise PlatformExecutionError(
            f"capability {capability!r} 当前不可用（未配置 / 无路由 / 无密钥）")

    # 抢占：与外部执行器同一套状态机（CLAIMED→RUNNING→SUBMITTED），但 executor_kind=platform
    now = datetime.now()
    started = attempt.status in ("READY", "DISPATCHED")
    attempt.executor = PLATFORM_EXECUTOR_NAME
    attempt.executor_kind = "platform"
    attempt.status = "RUNNING"
    attempt.lease_expires_at = (now + timedelta(minutes=LEASE_TTL_MINUTES)).isoformat()
    attempt.heartbeat_at = now.isoformat()
    attempt.updated_at = now.isoformat()
    db.commit()

    job_id = task_input.get("job_id")
    idem = attempt.idempotency_key or f"platform-{attempt.id}"
    system_prompt = (
        "你是投标平台的**内置执行器**。严格按任务包给定范围作答，"
        "不得虚构招标事实、评分条款或客户信息；输出为建议稿，需人工复核。")
    user_prompt = _compose_prompt(package, task_input)

    try:
        result = svc.generate(capability, system_prompt=system_prompt,
                              user_prompt=user_prompt, request_id=idem,
                              metadata={"task_type": task_input.get("task_type"),
                                        "tenant_id": tenant_id,
                                        "executor_kind": "platform"})
    except Exception as exc:  # 诚实失败：不伪造成功
        attempt.status = "FAILED"
        attempt.failure = f"platform_executor: {str(exc)[:180]}"
        attempt.updated_at = datetime.now().isoformat()
        db.commit()
        _audit(db, tenant_id, user, action="execute_internal_failed",
               entity_id=attempt.id,
               detail=f"dispatch={dispatch.id} capability={capability} "
                      f"reason={type(exc).__name__}")
        raise PlatformExecutionError(f"平台执行失败：{exc}", 502) from exc

    # 约束 1：产物只进 AWAITING_REVIEW（Human Gate 不变），绝不写 Final
    if job_id is not None:
        from job import AWAITING_REVIEW, PENDING, RUNNING, get_job, set_job_result, transition_job
        job = get_job(db, int(job_id))
        if job.tenant_id != tenant_id:
            raise PlatformExecutionError("Job 不存在或无权访问", 404)
        if job.status == PENDING:
            transition_job(db, job.id, RUNNING)
        if get_job(db, job.id).status == RUNNING:
            transition_job(db, job.id, AWAITING_REVIEW)
        if get_job(db, job.id).status != AWAITING_REVIEW:
            raise PlatformExecutionError("Job 状态不可接收平台执行结果", 409)
        set_job_result(db, job.id, result)

    digest = _digest(result)
    attempt.status = "SUBMITTED"
    attempt.submission_digest = digest
    attempt.updated_at = datetime.now().isoformat()
    db.commit()

    # 约束 3：平台执行用 execute_internal，绝不复用外部回传的 submit
    _audit(db, tenant_id, user, action="execute_internal", entity_id=attempt.id,
           detail=f"dispatch={dispatch.id} job={job_id} capability={capability} "
                  f"digest={digest[:12]} started={started} takeover={takeover}")
    if takeover:
        # 兜底接管单独留痕：与「首次平台执行」区分，便于追溯外部失联事件
        _audit(db, tenant_id, user, action="fallback_takeover",
               entity_id=attempt.id,
               detail=f"dispatch={dispatch.id} prev_executor={attempt.executor or '-'} "
                      f"lease_expires_at={attempt.lease_expires_at}")

    return {"attempt_id": attempt.id, "dispatch_id": dispatch.id,
            "job_id": job_id, "executor_kind": "platform",
            "external_result_is_final": False,
            "requires_human_review": True}


def _capability_for(task_type):
    """任务类型 → capability 映射（复用 launcher 的既有映射，不新建第二份）。"""
    if not task_type:
        return None
    try:
        from business_ai_launcher import TASK_CAPABILITY
        return TASK_CAPABILITY.get(task_type)
    except Exception:
        return None


def _compose_prompt(package, task_input: dict) -> str:
    """把任务包组织成执行提示；不臆造评分点，只搬运已授权内容。"""
    parts = []
    if package.objective:
        parts.append(f"# 任务目标\n{package.objective}")
    if package.constraints:
        parts.append(f"# 约束\n{package.constraints}")
    if package.output_schema:
        parts.append(f"# 输出结构\n{package.output_schema}")
    instruction = task_input.get("instruction") or task_input.get("task_instruction")
    if instruction:
        parts.append(f"# 指令\n{instruction}")
    refs = task_input.get("business_refs") or {}
    if refs:
        parts.append("# 业务坐标（不含正文）\n" + json.dumps(
            refs, ensure_ascii=False, sort_keys=True)[:2000])
    return "\n\n".join(parts) or "（任务包未提供更多上下文，请基于约束如实说明信息不足）"
