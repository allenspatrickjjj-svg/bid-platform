"""TASK-024 — External Result Pipeline 服务层（ResultReview + 人工确认）。

链路（docs/task-roadmap.md）：
    WorkBuddy → submit_result → AI Job → Result → AI Review
    → Score Simulation → Human Review → Accept / Reject / Revise

核心语义：
- 【AI Recommendation ≠ Final Version】AI 结果是 Recommendation；
  只有人工 accept 后才生成 Final Version（经 TASK-017 write_content 的
  final 人工确认机制）。
- ResultReview 记录人工确认决策（accept / reject / revise）。
- accept → 写 Solution final 内容（source=human，TASK-017 强制 human 才可 final）
- reject → 记录拒绝，AIJob 标记失败/丢弃
- revise → 记录修订，AIJob 回到可修订状态

安全：
- 全部按 tenant_id 隔离，跨租户默认拒绝。
- 只有人工（reviewed_by 提供）可触发 accept 生成 final；AI 无此路径。

边界：
- 本 TASK 不实现 TASK-025 Tender Operations Flywheel。
"""
from __future__ import annotations

from typing import Optional
import hashlib
import json

from sqlalchemy.orm import Session

from database import serialize
from models import ResultReview
from job import get_job, transition_job, get_job_result
from job import AWAITING_REVIEW, COMPLETED, FAILED
from solution import get_solution
from enterprise import CrossTenantError


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class ResultPipelineError(Exception):
    """结果管线基础错误。"""


class ResultNotReadyError(ResultPipelineError):
    """Job 结果未就绪（非 awaiting_review/completed）。"""


class DecisionError(ResultPipelineError):
    """非法决策。"""


class HumanPrincipalRequiredError(ResultPipelineError):
    """Human Accept 必须由【已认证用户】发起（服务端 principal 缺失或非法）。

    安全语义：``reviewed_by`` 只是展示用的历史字段，**不得**作为身份来源。
    缺少服务端 authenticated principal 一律拒绝（fail closed）。
    """


DECISIONS = ("accept", "reject", "revise")

# Human Accept 权限点（见 rbac.SYSTEM_PERMISSIONS）
HUMAN_ACCEPT_PERMISSION = "review.accept"


def _positive_int(value):
    """严格正整数校验（拒绝 bool / 字符串数字 / None / 0 / 负数）。

    【为什么不做 int() 强转】principal 必须来自服务端会话的 ``User.id``（真 int）。
    若接受 ``"1"`` 这类字符串数字，客户端就能用请求体伪造身份。
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _resolve_human_principal(db: Session, tenant_id, principal_user_id):
    """【Human Gate】Authenticated User.id → Identity Bridge → TenantUser → RBAC。

    服务端唯一可信链路（复用现有 identity_bridge / rbac，不新建身份体系）：
    - ``principal_user_id`` 只来自服务端会话（已认证 ``User.id``），
      **绝不**取自请求体；
    - Identity Bridge 未绑定 / 跨租户 / 停用 → ``IdentityNotBoundError``（fail closed）；
    - 缺少 ``review.accept`` 权限 → ``PermissionDeniedError``（解析 ≠ 授权）。

    【冻结原则】User.id != TenantUser.id：禁止按数字相等、用户名、email 或
    名称猜测身份桥；一切以 ``LegacyUserMembership.tenant_user_id`` 显式绑定为准。
    """
    from identity_bridge import require_principal
    from rbac import assert_permission

    uid = _positive_int(principal_user_id)
    if uid is None:
        raise HumanPrincipalRequiredError(
            "Human Accept 必须由已认证用户发起：缺少服务端 principal")
    principal = require_principal(db, uid, tenant_id)
    assert_permission(db, tenant_id, principal.id, HUMAN_ACCEPT_PERMISSION)
    return principal


def _reviewer_identity(principal) -> str:
    """从已认证 TenantUser 推导 reviewer 身份；客户端任何输入都不能覆盖。"""
    label = (getattr(principal, "username", None) or "").strip()
    return label or f"tenant_user#{principal.id}"


# ----------------------------------------------------------------------
# 结果处理
# ----------------------------------------------------------------------

def _assert_job_tenant(db, tenant_id: int, job_id: int):
    job = get_job(db, job_id)
    if job.tenant_id != tenant_id:
        raise CrossTenantError("Job 不属于该租户")
    return job


def _job_solution_id(db: Session, job) -> Optional[int]:
    """从 job input/result 解析关联 solution_id。

    REPAIR-47A-09：业务 AI 作业（``business_ai_launcher``）把 refs 整体放在
    ``input_json.business_refs`` 里，顶层没有 ``solution_id``。此前只读顶层，
    导致这类作业确收时 ``sol_id`` 恒为 None：Human Accept 成功但**从不写 Final**，
    评审记录里 ``solution_id`` / ``final_version`` 也都是 null。
    这里补一层只读回落（不改变写入形态、不影响幂等自然键）。
    """
    import json
    for blob in (job.input_json, job.result_json):
        if blob:
            try:
                data = json.loads(blob)
                if isinstance(data, dict):
                    if data.get("solution_id"):
                        return int(data["solution_id"])
                    refs = data.get("business_refs")
                    if isinstance(refs, dict) and refs.get("solution_id"):
                        return int(refs["solution_id"])
            except Exception:
                pass
    return None


def _submitted_external_attempt(db: Session, tenant_id: int, job_id: int):
    """Locate an authoritative submitted attempt by its task package, not result claims."""
    from models import AITaskPackage, ExternalDispatch, ExternalExecutionAttempt
    rows = (db.query(ExternalExecutionAttempt, AITaskPackage)
            .join(ExternalDispatch, ExternalDispatch.id == ExternalExecutionAttempt.dispatch_id)
            .join(AITaskPackage, AITaskPackage.task_id == ExternalDispatch.task_id)
            .filter(ExternalExecutionAttempt.tenant_id == tenant_id,
                    ExternalDispatch.tenant_id == tenant_id,
                    AITaskPackage.tenant_id == tenant_id,
                    ExternalExecutionAttempt.status == "SUBMITTED").all())
    matches = []
    for attempt, package in rows:
        try:
            task_input = json.loads(package.input_json or "{}")
            if isinstance(task_input, dict) and int(task_input.get("job_id", 0)) == job_id:
                matches.append(attempt)
        except (TypeError, ValueError):
            continue
    if len(matches) > 1:
        raise ResultNotReadyError("同一 Job 存在多个已提交外部 attempt，来源不明确")
    return matches[0] if matches else None


def process_result(db: Session, tenant_id: int, job_id: int,
                   *, commit: bool = True) -> dict:
    """处理 AI 外部执行结果（WorkBuddy submit 后）：
    AI Job → Result → AI Review → Score Simulation 的编排入口。

    返回 {job_id, result, review_id, simulation_id}。
    """
    job = _assert_job_tenant(db, tenant_id, job_id)
    result = get_job_result(db, job_id)
    if result is None:
        raise ResultNotReadyError("Job 结果未就绪")
    if not isinstance(result, dict):
        raise ResultNotReadyError("Job 结果不是可评审对象")

    content = result.get("content") or result.get("final")
    if not isinstance(content, str) or not content.strip():
        raise ResultNotReadyError("外部结果缺少可评审正文")
    digest = hashlib.sha256(json.dumps(
        result, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()
    attempt = _submitted_external_attempt(db, tenant_id, job_id)
    if attempt is not None and attempt.submission_digest != digest:
        raise ResultNotReadyError("外部结果与已提交 attempt digest 不一致")

    out: dict = {"job_id": job_id, "result": result,
                 "review_id": None, "simulation_id": None}

    sol_id = _job_solution_id(db, job)
    if sol_id is not None:
        # AI Review（TASK-019）
        import review as review_service
        from models import ReviewResult, ScoreSimulation
        rv = db.query(ReviewResult).filter_by(
            tenant_id=tenant_id, source_job_id=job_id).order_by(
            ReviewResult.id.desc()).first()
        if rv is not None and rv.source_result_digest != digest:
            raise ResultNotReadyError("外部结果与既有评审来源不一致")
        if rv is None:
            rv = review_service.analyze_solution(
                db, tenant_id, sol_id, content_override=content,
                source_job_id=job_id, source_result_digest=digest,
                execution_mode="simulated",
                summary="外部提交结果规则评审（非 AI 模型评审）",
                commit=commit)
        out["review_id"] = rv.id
        # Score Simulation（TASK-020）
        import simulation as sim_service
        sim = db.query(ScoreSimulation).filter_by(
            tenant_id=tenant_id, review_id=rv.id).order_by(
            ScoreSimulation.id.desc()).first()
        if sim is None:
            sim = sim_service.simulate_scores(
                db, tenant_id, sol_id, review_id=rv.id, commit=commit)
        out["simulation_id"] = sim.id
        out["source_result_digest"] = digest
    if commit:
        db.commit()
    return out


# ----------------------------------------------------------------------
# 人工确认（Accept / Reject / Revise）
# ----------------------------------------------------------------------

def human_review(db: Session, tenant_id: int, job_id: int, decision: str,
                 note: str = "", reviewed_by: str = "",
                 principal_user_id=None) -> ResultReview:
    """人工确认 AI 结果（幂等防护）。

    - accept：生成 Final Version（写 Solution final，source=human），Job → completed
    - reject：记录拒绝，Job → failed（结果丢弃）
    - revise：记录修订，保持 awaiting_review（不生成 Final）

    【幂等红线】人工确认只允许在 awaiting_review 状态执行：
    - accept → completed（终态）：再次 accept/reject/revise 一律拒绝，
      不再生成 Final / ResultReview / 任何确认副作用。
    - reject → failed（终态）：再次确认一律拒绝。
    - revise 保持 awaiting_review（可多次修订标记，但从不生成 Final）。
    依赖 TASK-012 状态机终态（COMPLETED/FAILED 无出边），不修改状态机。

    【Human Gate】``principal_user_id`` 必须是服务端已认证 ``User.id``；
    ``reviewed_by`` 仅作兼容入参保留，**一律被服务端推导身份覆盖**——
    客户端提交 "admin"、他人 ID 或姓名都无法冒充评审人。
    """
    if decision not in DECISIONS:
        raise DecisionError(f"非法决策: {decision}（必须是 accept/reject/revise）")
    # ① 已认证 principal → Identity Bridge → RBAC（fail closed，先于任何副作用）
    principal = _resolve_human_principal(db, tenant_id, principal_user_id)
    # ② 租户隔离：Job 必须属于该租户
    job = _assert_job_tenant(db, tenant_id, job_id)
    # 幂等防护：只允许 awaiting_review 进行人工确认
    if job.status != AWAITING_REVIEW:
        raise ResultNotReadyError(
            f"Job 状态 {job.status} 不能进行人工确认（必须为 awaiting_review；"
            "已 accept/reject 的终态不可重复确认）")

    # For a real submitted external attempt, Final cannot be produced from an
    # unassessed or subsequently changed result. Existing non-external review
    # workflows retain their independent contract.
    if decision == "accept":
        attempt = _submitted_external_attempt(db, tenant_id, job_id)
        if attempt is not None:
            from models import ReviewResult, ScoreSimulation
            result = get_job_result(db, job_id)
            if not isinstance(result, dict):
                raise ResultNotReadyError("外部结果不存在")
            digest = hashlib.sha256(json.dumps(
                result, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")).hexdigest()
            review = db.query(ReviewResult).filter_by(
                tenant_id=tenant_id, source_job_id=job_id,
                source_result_digest=digest).first()
            simulation = (db.query(ScoreSimulation).filter_by(
                tenant_id=tenant_id, review_id=review.id).first()
                if review is not None else None)
            if (attempt.submission_digest != digest or review is None
                    or simulation is None):
                raise ResultNotReadyError("外部结果缺少对应评审与评分模拟，禁止 Human Accept")

    sol_id = _job_solution_id(db, job)
    final_version = None

    def apply_human_decision():
        nonlocal final_version
        if decision == "accept":
            # 只有人工 accept 才生成 Final（TASK-017 write_content final 强制 human）
            if sol_id is not None:
                result = get_job_result(db, job_id) or {}
                text = result.get("content") or result.get("final") or ""
                if text:
                    import solution as sol_service
                    # 找到方案第一个小节写入 final
                    sol = get_solution(db, sol_id)
                    chapter = sol.chapters[0] if sol.chapters else None
                    if chapter and chapter.sections:
                        sec = chapter.sections[0]
                        wr = sol_service.write_content(
                            db, tenant_id, sol_id, sec.id, text,
                            "final", source="human", commit=False,
                            note=f"人工确认 final from job {job_id}")
                        final_version = wr["version_no"]
            transition_job(db, job_id, COMPLETED, commit=False)

        elif decision == "reject":
            transition_job(db, job_id, FAILED, error_message="人工拒绝 AI 结果", commit=False)

        elif decision == "revise":
            # 标记需修订：仅记录 ResultReview，不改 Job 状态（保持 awaiting_review，
            # 不生成 Final；由后续重新提交结果处理）。
            pass

        rr = ResultReview(tenant_id=tenant_id, job_id=job_id, solution_id=sol_id,
                          decision=decision, note=note, final_version=final_version,
                          reviewed_by=_reviewer_identity(principal))
        db.add(rr)
        return rr

    try:
        rr = apply_human_decision()
        db.commit()
    except Exception:
        # 包括下游显式 flush 与最外层 commit 自动 flush 失败：由服务自身恢复。
        db.rollback()
        raise
    db.refresh(rr)
    return rr


def list_result_reviews(db: Session, tenant_id: int, job_id: int) -> list[ResultReview]:
    _assert_job_tenant(db, tenant_id, job_id)
    return (db.query(ResultReview)
            .filter(ResultReview.tenant_id == tenant_id,
                    ResultReview.job_id == job_id)
            .order_by(ResultReview.id).all())


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _review_dict(r: ResultReview) -> dict:
    return serialize(r)
