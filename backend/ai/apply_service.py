"""APPLY-01B — AI Review Apply 框架。

职责边界：
* 身份/租户/权限一律经 ``require_review_context`` 从认证上下文派生；
* 状态机只允许 APPROVED → APPLIED；
* 业务写入由按 ``output_type`` 注册的 Handler 完成（本轮不注册任何生产 Handler）；
* 状态迁移、Event、Audit 必须在同一事务内 commit。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from models import AIExecutionReviewRecord
from ai.execution_persistence import ExecutionStatus

# output_type -> handler(db, review, payload, context) -> dict
APPLY_HANDLERS: Dict[str, Callable[..., dict]] = {}


class ApplyError(Exception):
    """Apply 领域错误（带 HTTP 语义的错误码）。"""

    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def register_handler(output_type: str):
    """注册业务 Handler 的装饰器。"""

    def _wrap(fn: Callable[..., dict]):
        APPLY_HANDLERS[output_type] = fn
        return fn

    return _wrap


def _ensure_builtin_handlers() -> None:
    """注册内置 Handler（懒加载，避免与 handlers 模块的循环导入）。"""
    if "strategy_suggest" in APPLY_HANDLERS:
        return
    try:
        from ai.handlers import strategy_handler  # noqa: F401
    except Exception:  # 注册失败不应让 apply 崩溃成 500，交由 NOT_SUPPORTED 处理
        pass


def registered_types() -> list[str]:
    return sorted(APPLY_HANDLERS)


def apply_review(
    persistence,
    tenant_id: int,
    user: Any,
    execution_id: str,
    expected_version: Optional[int] = None,
) -> dict:
    """把一次已审批的 AI 产出应用到业务对象。

    Raises:
        ApplyError: 未授权 / 状态非法 / 版本冲突 / 无 Handler / Handler 失败
    """
    from rbac import require_review_context

    db = persistence._session
    try:
        context = require_review_context(db, tenant_id, user)

        review = (
            db.query(AIExecutionReviewRecord)
            .filter(AIExecutionReviewRecord.request_id == execution_id)
            .with_for_update()
            .first()
        )
        if review is None:
            raise ApplyError("REVIEW_NOT_FOUND", f"No review for execution: {execution_id}", 404)
        if review.tenant_id != context.tenant_id:
            raise ApplyError("TENANT_MISMATCH", "Access denied - tenant mismatch", 403)

        state = str(review.state)
        if state == "APPLIED":
            raise ApplyError("ALREADY_APPLIED", "Review already applied", 409)
        if state != "APPROVED":
            raise ApplyError(
                "INVALID_STATE", f"Cannot apply: review not approved (state: {state})", 409
            )

        if expected_version is not None and int(expected_version) != int(review.version):
            raise ApplyError(
                "VERSION_CONFLICT",
                f"Expected version {expected_version}, current {review.version}",
                409,
            )

        _ensure_builtin_handlers()
        handler = APPLY_HANDLERS.get(str(review.output_type))
        if handler is None:
            # 明确拒绝：不能因为没有业务实现就报告成功
            raise ApplyError(
                "APPLY_NOT_SUPPORTED",
                f"No apply handler registered for output_type={review.output_type!r}",
                409,
            )

        import json

        payload = json.loads(review.content_json or "{}")
        result = handler(db, review, payload, context)

        now = datetime.now(timezone.utc).isoformat()
        review.state = "APPLIED"
        review.version = int(review.version) + 1
        review.applied_at = now
        review.updated_at = now
        db.flush()

        persistence.update_execution_status(execution_id, ExecutionStatus.COMPLETED)
        from ai.execution_persistence import ExecutionAuditEvent

        persistence._log_audit_event(
            execution_id, ExecutionAuditEvent.HUMAN_APPLIED,
            context.tenant_id,
            {"actor": context.actor, "output_type": str(review.output_type),
             "handler_result": result if isinstance(result, dict) else {}},
        )
        _write_apply_audit(db, execution_id, context)
        db.commit()
        return {
            "execution_id": execution_id,
            "review_state": review.state,
            "review_version": review.version,
            "applied_at": review.applied_at,
            "target": result if isinstance(result, dict) else {},
        }
    except ApplyError:
        db.rollback()
        raise
    except Exception as exc:  # Handler 失败 → 整体回滚
        db.rollback()
        raise ApplyError("APPLY_FAILED", str(exc)[:300], 409) from exc


def _write_apply_audit(db, execution_id: str, context: Any) -> None:
    from audit_ops import audit_write

    detail = f"execution={execution_id} actor={context.actor} action=apply"
    audit_write(
        db, context.tenant_id, entity_type="ai_review", action="apply",
        principal=context.principal, detail=detail, commit=False,
    )
