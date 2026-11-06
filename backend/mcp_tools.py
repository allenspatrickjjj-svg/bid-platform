"""TASK-022 — MCP Server 工具层（Business Service Boundary）。

目标（docs/task-roadmap.md + Master Directive）：
- 建立 MCP 的 Business Service Boundary：MCP 工具只调用业务服务层，
  【禁止任意 SQL】，禁止绕过 Authentication / Authorization / Tenant Scope。
- 第一阶段工具：
    get_task_package()      获取授权任务包
    get_project_context()   获取授权项目上下文
    get_score_items()       获取授权评分项
    get_strategy()          获取授权策略
    get_products()          获取授权产品引用（Task Scope 内）
    get_indicators()        获取授权指标引用（Task Scope 内）
    get_knowledge_context() 获取授权知识上下文（最小权限）
    submit_result()         提交 AI 执行结果（Recommendation）
    update_job_status()     更新 AI Job 状态

关键安全边界：
- 【禁止任意 SQL】所有工具只调用 task_package / enterprise / scoring /
  strategy / solution / review / simulation 等服务层方法，不直接构造 SQL。
- 【Task Scope】工具只在 Task Package 的 allowed_context 授权范围内返回数据；
  未授权数据一律不返回（最小权限）。
- 【Tenant Scope】所有工具强制绑定 tenant_id，跨租户默认拒绝。
- 【Authentication / Authorization】工具入口要求调用方提供
  MCPAuthContext（tenant_id + user_id）；本层提供 authorize() 校验占位，
  供真实 MCP transport / WorkBuddy（TASK-023）接入时执行 RBAC。
- 【边界】本 TASK 不实现 TASK-023 WorkBuddy Executor / 真实 MCP transport
  网络服务（未来接入）；本层为可被 transport 调用的纯业务工具层。
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from database import serialize
from models import (
    ExternalDispatch,
    ExternalExecutionAttempt,
    AITaskPackage,
    AuditLog,
    LegacyUserMembership,
    ResultReview,
    TenantUser,
    User,
)
import task_package as tp
import enterprise as ent
import scoring as sc
import strategy as st
from rbac import has_permission


# Phase 28 — External Executor 身份常量：真实 WorkBuddy Desktop 经 MCP 接入时，
# claim/submit 等写操作必须以该 executor 身份落库（真实验收记录 executor=WorkBuddy）。
WORKBUDDY_EXECUTOR = "WorkBuddy"


# ----------------------------------------------------------------------
# MCP 认证上下文（Authentication / Authorization 载体）
# ----------------------------------------------------------------------

@dataclass
class MCPAuthContext:
    """MCP 调用方的认证/授权上下文。

    未来由 MCP transport / WorkBuddy（TASK-023）填充真实身份。
    tenant_id / user_id 用于 Tenant Scope 与 RBAC。
    """
    tenant_id: int
    user_id: Optional[int] = None
    task_id: Optional[str] = None
    roles: list[str] = field(default_factory=list)


class MCPError(Exception):
    """MCP 工具层基础错误。"""


class MCPAuthError(MCPError):
    """认证/授权失败。"""


class MCPScopeError(MCPError):
    """Task Scope 越权（请求未授权数据）。"""


# 工具需要的最小权限
TOOL_PERMISSIONS = {
    "get_task_package": "tender.read",
    "get_project_context": "project.read",
    "get_score_items": "tender.read",
    "get_strategy": "tender.read",
    "get_products": "tender.read",
    "get_indicators": "tender.read",
    "get_knowledge_context": "tender.read",
    "submit_result": "tender.write",
    "update_job_status": "tender.write",
    # Phase 28 — WorkBuddy External Executor 生命周期工具
    "get_executor_contract": "tender.read",
    "list_claimable_dispatches": "tender.read",
    "claim_dispatch": "tender.write",
    "heartbeat": "tender.write",
    "get_dispatch_context": "tender.read",
    "submit_dispatch_result": "tender.write",
    "get_dispatch_status": "tender.read",
    "process_dispatch_submission": "tender.write",
    "deposit_dispatch_knowledge": "tender.write",
    "retry_dispatch": "tender.write",
    # WAVE1-UNSEAL-FIX-001 F-3：执行器失败上报通道（FAILED 真实落库）
    "report_dispatch_failure": "tender.write",
    # Phase5-003 — 投标方案编制工作流工具入口（权限码已登记于 rbac.py 权限
    # 目录 L117-123，无需新增权限点 → MIGRATION_REQUIRED=NO）
    "create_proposal_draft_plan": "bid.proposal_generation.create",
    "generate_proposal_draft_sections": "bid.proposal_generation.create",
    "execute_proposal_draft_section": "bid.proposal_generation.execute",
    "get_proposal_draft_plan": "bid.proposal_generation.read",
    "get_proposal_draft_section": "bid.proposal_generation.read",
    "get_proposal_draft_status": "bid.proposal_generation.read",
}


class MCPTools:
    """MCP 工具集合（Business Service Boundary）。

    每个工具：
      1. 校验 Authentication（auth context 存在 + tenant 合法）；
      2. 校验 Authorization（RBAC 权限）；
      3. 强制 Tenant Scope（跨租户拒绝）；
      4. 只返回 Task Scope 授权数据（最小权限）；
      5. 只调用业务服务层（无任意 SQL）。
    """

    def __init__(self, db: Session, auth: MCPAuthContext) -> None:
        self._db = db
        self._auth = auth
        self._authorize()
        self._require_task_scope()

    # ---------- 认证 / 授权 ----------

    def _authorize(self) -> None:
        if not self._auth or not self._auth.tenant_id:
            raise MCPAuthError("缺少认证上下文")
        self._resolve_bound_principal()

    def _resolve_bound_principal(self) -> TenantUser:
        """Resolve the authenticated TenantUser and its explicit legacy bridge."""
        if self._auth.user_id is None:
            raise MCPAuthError("缺少可信 Launcher 用户身份")
        principal = self._db.query(TenantUser).filter_by(
            id=self._auth.user_id, tenant_id=self._auth.tenant_id,
            status="active").first()
        if principal is None:
            raise MCPAuthError("Launcher 身份未绑定或不属于该租户")
        binding = self._db.query(LegacyUserMembership).filter_by(
            tenant_id=self._auth.tenant_id,
            tenant_user_id=principal.id).first()
        legacy_user = None if binding is None else self._db.query(User).filter_by(
            id=binding.user_id).first()
        if binding is None or not binding.bridge_bound_at or legacy_user is None:
            raise MCPAuthError("Launcher 身份缺少显式身份桥绑定")
        return principal

    def _require_permission(self, tool_name: str) -> None:
        perm = TOOL_PERMISSIONS.get(tool_name)
        if perm is None:
            raise MCPError(f"未知工具: {tool_name}")
        if not has_permission(self._db, self._auth.tenant_id,
                              self._auth.user_id, perm):
            raise MCPAuthError(f"用户无权限 {perm} 调用 {tool_name}")

    def _require_task_scope(self, task_id: Optional[str] = None) -> AITaskPackage:
        """Bind execution to the server-issued task, not client credentials."""
        if not self._auth.task_id:
            raise MCPScopeError("缺少服务端 Task Scope")
        if task_id is not None and str(task_id) != str(self._auth.task_id):
            raise MCPScopeError("请求任务不属于服务端 Task Scope")
        try:
            package = tp.get_task_package(self._db, self._auth.task_id)
        except tp.TaskPackageNotFoundError as exc:
            raise MCPScopeError("Task Scope 不存在或未授权") from exc
        if package.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("任务包不属于该租户")
        return package

    def _require_attempt_scope(self, attempt_id: int) -> ExternalExecutionAttempt:
        attempt = self._db.query(ExternalExecutionAttempt).filter_by(
            id=attempt_id, tenant_id=self._auth.tenant_id).first()
        if attempt is None:
            raise MCPScopeError("attempt 不存在或无权访问")
        dispatch = self._db.query(ExternalDispatch).filter_by(
            id=attempt.dispatch_id, tenant_id=self._auth.tenant_id).first()
        if dispatch is None:
            raise MCPScopeError("dispatch 不存在或无权访问")
        self._require_task_scope(dispatch.task_id)
        return attempt

    def _load_task_package(self) -> Optional[dict]:
        """按 auth.task_id 加载授权任务包；无则返回 None。"""
        if not self._auth.task_id:
            return None
        try:
            pkg = tp.get_task_package(self._db, self._auth.task_id)
            if pkg.tenant_id != self._auth.tenant_id:
                raise MCPScopeError("任务包不属于该租户")
            return tp.task_package_detail(self._db, pkg.task_id)
        except tp.TaskPackageNotFoundError:
            return None

    # ---------- 工具：Task Package ----------

    def get_task_package(self) -> dict:
        """获取授权任务包。"""
        self._require_permission("get_task_package")
        pkg = self._load_task_package()
        if pkg is None:
            raise MCPScopeError("未找到授权任务包")
        return pkg

    # ---------- 工具：项目上下文 ----------

    def get_project_context(self, project_id: int) -> dict:
        """获取授权项目上下文（只含该租户项目）。"""
        self._require_permission("get_project_context")
        package = self._require_task_scope()
        if package.project_id != project_id:
            raise MCPScopeError("项目不属于服务端 Task Scope")
        p = ent.get_biz_project(self._db, project_id)
        if p.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("项目不属于该租户")
        return ent._biz_project_dict(p)

    # ---------- 工具：评分项 / 策略 ----------

    def _task_json(self, field: str) -> dict:
        package = self._require_task_scope()
        try:
            value = json.loads(getattr(package, field) or "{}")
        except json.JSONDecodeError as exc:
            raise MCPScopeError("服务端 Task Scope 内容无效") from exc
        if not isinstance(value, dict):
            raise MCPScopeError("服务端 Task Scope 内容无效")
        return value

    def _require_job_scope(self, job_id: int) -> None:
        task_input = self._task_json("input_json")
        if task_input.get("job_id") != job_id:
            raise MCPScopeError("Job 不属于服务端 Task Scope")

    def get_score_items(self, score_card_id: int) -> list[dict]:
        """获取 Task Package 显式授权的评分项。"""
        self._require_permission("get_score_items")
        context = self._task_json("allowed_context")
        if context.get("score_card_id") != score_card_id:
            raise MCPScopeError("评分卡不属于服务端 Task Scope")
        items = sc.list_score_items(self._db, self._auth.tenant_id, score_card_id)
        return [sc._item_dict(i) for i in items]

    def get_strategy(self, strategy_id: int) -> dict:
        """获取 Task Package 显式授权的策略。"""
        self._require_permission("get_strategy")
        context = self._task_json("allowed_context")
        if (context.get("strategy") or {}).get("id") != strategy_id:
            raise MCPScopeError("策略不属于服务端 Task Scope")
        s = st.get_strategy(self._db, strategy_id)
        if s.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("策略不属于该租户")
        return st._strategy_dict(s)

    # ---------- 工具：产品 / 指标（Task Scope 内引用） ----------

    def get_products(self, task_id: str) -> list[dict]:
        """获取授权产品引用（来自任务包 allowed_context，不查 legacy 单租户表）。"""
        self._require_permission("get_products")
        pkg = self._require_task_scope(task_id)
        if pkg.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("任务包不属于该租户")
        ctx = json.loads(pkg.allowed_context or "{}")
        # 从授权上下文取 products（最小权限）；未授权则为空
        return ctx.get("products", []) if isinstance(ctx.get("products"), list) else []

    def get_indicators(self, task_id: str) -> list[dict]:
        """获取授权指标引用（来自任务包 allowed_context）。"""
        self._require_permission("get_indicators")
        pkg = self._require_task_scope(task_id)
        if pkg.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("任务包不属于该租户")
        ctx = json.loads(pkg.allowed_context or "{}")
        return ctx.get("indicators", []) if isinstance(ctx.get("indicators"), list) else []

    # ---------- 工具：知识上下文 ----------

    def get_knowledge_context(self, task_id: str) -> dict:
        """获取授权知识上下文（最小权限：只含 allowed_document_ids）。"""
        self._require_permission("get_knowledge_context")
        pkg = self._require_task_scope(task_id)
        if pkg.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("任务包不属于该租户")
        ctx = json.loads(pkg.allowed_context or "{}")
        kctx = ctx.get("knowledge", {})
        if not isinstance(kctx, dict):
            kctx = {}
        # 只返回授权文档引用，不返回文档内容 dump
        return {"allowed_document_ids": kctx.get("allowed_document_ids", [])}

    # ---------- 工具：结果提交 / 状态更新 ----------

    def submit_result(self, job_id: int, result: dict) -> dict:
        """提交 AI 执行结果（Recommendation，写 AIJob；不写 Final Solution）。"""
        self._require_permission("submit_result")
        self._require_job_scope(job_id)
        from job import get_job, set_job_result
        job = get_job(self._db, job_id)
        if job.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("Job 不属于该租户")
        set_job_result(self._db, job_id, result)
        return {"ok": True, "job_id": job_id}

    def update_job_status(self, job_id: int, status: str) -> dict:
        """更新 AI Job 状态（走 job.py 状态机）。"""
        self._require_permission("update_job_status")
        self._require_job_scope(job_id)
        from job import get_job, transition_job, AWAITING_REVIEW, COMPLETED, FAILED
        job = get_job(self._db, job_id)
        if job.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("Job 不属于该租户")
        transition_job(self._db, job_id, status)
        return {"ok": True, "job_id": job_id, "status": status}


    # ======================================================================
    # Phase 28 — WorkBuddy External Executor 生命周期工具
    # ----------------------------------------------------------------------
    # 安全边界（与既有工具一致）：
    # - 所有工具强制 auth.tenant_id（不信任客户端自声明 tenant）。
    # - executor 恒为 WORKBUDDY_EXECUTOR（真实 WorkBuddy 身份，禁止伪造）。
    # - 每次状态变更落地 AuditLog（executor=WorkBuddy, simulated=false）。
    # - 只经 routers.external_dispatch 既有契约（不重设计域模型）。
    # ======================================================================

    def _audit(self, action: str, entity_id: Any, detail: dict,
               *, commit: bool = True) -> None:
        """落地外部执行审计；业务提交可显式共享同一事务。"""
        try:
            a = self._db.query(ExternalExecutionAttempt).filter_by(
                id=entity_id, tenant_id=self._auth.tenant_id).first()
            project_id = None
            if a is not None:
                d = self._db.query(ExternalDispatch).filter_by(
                    id=a.dispatch_id, tenant_id=self._auth.tenant_id).first()
                if d is not None:
                    pkg = self._db.query(AITaskPackage).filter_by(
                        task_id=d.task_id, tenant_id=self._auth.tenant_id).first()
                    project_id = pkg.project_id if pkg else None
            self._db.add(AuditLog(
                tenant_id=self._auth.tenant_id,
                user_id=self._auth.user_id,
                project_id=project_id,
                entity_type="external_execution_attempt",
                entity_id=entity_id,
                action=action,
                detail=json.dumps(detail, ensure_ascii=False),
            ))
            self._db.flush()
            if commit:
                self._db.commit()
        except Exception:
            self._db.rollback()
            original_error = self._db.info.get("mcp_original_business_error")
            raise MCPError("执行审计写入失败，业务变更已回滚") from original_error
        else:
            self._db.info.pop("mcp_original_business_error", None)

    # ---------- F-4：拒绝路径安全审计 ----------

    def _deny_reason(self, exc: Exception, keyword: str, code: str,
                     default: str) -> str:
        """把异常文本归类为**稳定审计码**（code），未命中则回落 default。

        审计码需稳定可检索，不能直接落中文异常文案。
        """
        return code if keyword in str(exc) else default

    def _audit_denied(self, action: str, entity_id: Any, reason: Any,
                      extra: Optional[dict] = None) -> None:
        self._db.info["mcp_original_business_error"] = reason
        """Record a rejection without committing a failed business transaction.

        Only the two explicit domain transitions below may survive the rejection.
        All other pending changes belong to the failed operation and must be rolled
        back before the independent denial audit is written.
        """
        reason_code = (extra or {}).get("reason_code")
        expired_callback = self._db.info.pop("callback_expired_attempt_id", None)
        if reason_code == "lease_expired" and expired_callback == entity_id:
            self._audit(f"{action}.denied", entity_id, {
                "executor": WORKBUDDY_EXECUTOR, "simulated": False,
                "denied": True, "reason": str(reason)[:300], **(extra or {})})
            return
        detail = {"executor": WORKBUDDY_EXECUTOR, "simulated": False,
                  "denied": True, "reason": str(reason)[:300]}
        if extra:
            detail.update(extra)
        preserve_domain_transition = (
            isinstance(reason, HTTPException)
            and reason_code in {"lease_expired", "retry_exhausted"})
        persisted_transition = None
        if preserve_domain_transition:
            attempt = self._db.query(ExternalExecutionAttempt).filter_by(
                id=entity_id, tenant_id=self._auth.tenant_id).first()
            if attempt is not None and self._db.info.get(
                    "callback_expired_attempt_id") != entity_id:
                persisted_transition = {
                    "status": attempt.status,
                    "failure": attempt.failure,
                    "updated_at": attempt.updated_at,
                }
        self._db.rollback()
        if persisted_transition is not None:
            attempt = self._db.query(ExternalExecutionAttempt).filter_by(
                id=entity_id, tenant_id=self._auth.tenant_id).first()
            if attempt is not None:
                for attribute, value in persisted_transition.items():
                    setattr(attempt, attribute, value)
        self._audit(f"{action}.denied", entity_id, detail)

    def _human_gate_reason(self, attempt_id: Any) -> str:
        """判定知识沉淀被拒的人工门原因。

        - human_reject：存在 reject 决策（人工明确拒绝）
        - no_human_accept：从未发生人工确认
        - human_gate：已有决策但未满足 Accept+Final
        说明：result_pipeline.human_review 本身不写审计，且不在本次授权范围，
              故人工拒绝的审计由 dispatch 沉淀门禁侧如实记录。
        """
        try:
            a = self._db.query(ExternalExecutionAttempt).filter_by(
                id=attempt_id, tenant_id=self._auth.tenant_id).first()
            if a is None:
                return "unknown"
            d = self._db.query(ExternalDispatch).filter_by(
                id=a.dispatch_id, tenant_id=self._auth.tenant_id).first()
            if d is None:
                return "unknown"
            pkg = self._db.query(AITaskPackage).filter_by(
                task_id=d.task_id, tenant_id=self._auth.tenant_id).first()
            if pkg is None:
                return "unknown"
            job_id = json.loads(pkg.input_json or "{}").get("job_id")
            if job_id is None:
                return "unknown"
            rv = (self._db.query(ResultReview)
                  .filter_by(tenant_id=self._auth.tenant_id, job_id=job_id)
                  .order_by(ResultReview.id.desc()).first())
            if rv is None:
                return "no_human_accept"
            return "human_reject" if rv.decision == "reject" else "human_gate"
        except Exception:
            return "unknown"

    def get_executor_contract(self) -> dict:
        """返回 External Executor 注册/配置契约（身份、lease、工具、生命周期）。"""
        self._require_permission("get_executor_contract")
        self._require_task_scope()
        from routers.external_dispatch import LEASE_TTL_MINUTES
        return {
            "executor": WORKBUDDY_EXECUTOR,
            "auth_mode": "mcp_launcher_or_token",
            "lease_ttl_minutes": LEASE_TTL_MINUTES,
            "heartbeat_interval_seconds": 60,
            "supported_tools": [
                "get_executor_contract", "list_claimable_dispatches",
                "claim_dispatch", "heartbeat", "get_dispatch_context",
                "submit_dispatch_result", "get_dispatch_status",
                "process_dispatch_submission", "deposit_dispatch_knowledge",
                "retry_dispatch", "report_dispatch_failure",
            ],
            # F-3：FAILED/EXPIRED 现可真实落库，不再是死状态
            "terminal_states": ["FAILED", "EXPIRED"],
            # F-2：重试策略（max_retry + 指数退避）
            "retry_policy": {"max_retry": 3, "base_delay_seconds": 1.0,
                             "max_delay_seconds": 60.0},
            "task_scope_required": True,
            "simulated_required": False,
            "lifecycle": ["DISPATCHED", "CLAIMED", "RUNNING", "SUBMITTED"],
            "result_flow": ["External Result", "AI Review", "Score Simulation",
                            "Human Accept", "Final", "Knowledge Deposit"],
            "notes": ("WorkBuddy 经 MCP 接入；不得直接访问数据库；不得绕过 "
                      "tenant/RBAC/task scope；不得自行 Human Accept 或写 "
                      "Final/Knowledge（须人工确认）。"),
        }

    def list_claimable_dispatches(self) -> list:
        """列出本租户可领取/可恢复的 attempt（最小必要信息）。"""
        self._require_permission("list_claimable_dispatches")
        self._require_task_scope()
        now = datetime.now().isoformat()
        rows = self._db.query(ExternalDispatch).filter_by(
            tenant_id=self._auth.tenant_id, task_id=self._auth.task_id).all()
        out: list = []
        for d in rows:
            attempts = (self._db.query(ExternalExecutionAttempt)
                        .filter_by(tenant_id=self._auth.tenant_id, dispatch_id=d.id)
                        .order_by(ExternalExecutionAttempt.attempt_no).all())
            for a in attempts:
                lease_expired = (a.lease_expires_at is not None
                                 and a.lease_expires_at < now
                                 and a.status in ("CLAIMED", "RUNNING"))
                claimable = (a.status in ("READY", "DISPATCHED")
                             or lease_expired)
                out.append({
                    "dispatch_id": d.id,
                    "task_id": d.task_id,
                    "attempt_id": a.id,
                    "attempt_no": a.attempt_no,
                    "status": a.status,
                    "executor": a.executor,
                    "lease_expires_at": a.lease_expires_at,
                    "claimable": claimable,
                })
        return out

    def claim_dispatch(self, dispatch_id: int) -> dict:
        """认领一个 dispatch attempt（executor=WorkBuddy），进入 CLAIMED。"""
        self._require_permission("claim_dispatch")
        dispatch = self._db.query(ExternalDispatch).filter_by(
            id=dispatch_id, tenant_id=self._auth.tenant_id).first()
        if dispatch is None:
            raise MCPScopeError("dispatch 不存在或无权访问")
        self._require_task_scope(dispatch.task_id)
        from routers import external_dispatch as _api
        try:
            out = _api.claim(dispatch_id,
                             {"tenant_id": self._auth.tenant_id,
                              "executor": WORKBUDDY_EXECUTOR}, self._db,
                             defer_commit=True)
        except Exception as exc:
            self._audit_denied("claim", dispatch_id, exc,
                               {"reason_code": self._deny_reason(
                                   exc, "lease 未过期", "lease_active", "claim_denied")})
            raise
        self._audit("claim", out.get("id"),
                    {"executor": WORKBUDDY_EXECUTOR, "simulated": False,
                     "lifecycle": "CLAIMED"})
        return out

    def heartbeat(self, attempt_id: int) -> dict:
        """lease 续约（首次心跳 CLAIMED→RUNNING）。"""
        self._require_permission("heartbeat")
        self._require_attempt_scope(attempt_id)
        from routers import external_dispatch as _api
        try:
            out = _api.heartbeat(attempt_id,
                                 {"tenant_id": self._auth.tenant_id,
                                  "executor": WORKBUDDY_EXECUTOR}, self._db,
                                 defer_commit=True)
        except Exception as exc:
            self._audit_denied("heartbeat", attempt_id, exc, {
                "reason_code": self._deny_reason(
                    exc, "lease 已过期", "lease_expired", "heartbeat_denied")})
            raise
        self._audit("heartbeat", attempt_id,
                    {"executor": WORKBUDDY_EXECUTOR, "simulated": False,
                     "lifecycle": out.get("status")})
        return out

    def get_dispatch_context(self, attempt_id: int) -> dict:
        """获取 task-scoped / 最小必要上下文（禁止 dump 全库）。"""
        self._require_permission("get_dispatch_context")
        self._require_attempt_scope(attempt_id)
        try:
            return self._dispatch_context_inner(attempt_id)
        except Exception as exc:
            self._audit_denied("get_dispatch_context", attempt_id, exc,
                               {"reason_code": "permission_denied"})
            raise

    def _dispatch_context_inner(self, attempt_id: int) -> dict:
        a = self._db.query(ExternalExecutionAttempt).filter_by(
            id=attempt_id, tenant_id=self._auth.tenant_id).first()
        if a is None:
            raise MCPScopeError("attempt 不存在或无权访问")
        if a.status not in ("CLAIMED", "RUNNING"):
            raise MCPError("attempt 未被合法 claim，无法获取上下文")
        d = self._db.query(ExternalDispatch).filter_by(
            id=a.dispatch_id, tenant_id=self._auth.tenant_id).first()
        if d is None:
            raise MCPScopeError("dispatch 不存在或无权访问")
        pkg = tp.get_task_package(self._db, d.task_id)
        if pkg.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("task 不属于该租户")
        detail = tp.task_package_detail(self._db, pkg.task_id)
        # 最小必要：仅暴露授权字段，不返回未授权数据库内容
        return {
            "task_id": pkg.task_id,
            "attempt_id": a.id,
            "objective": detail.get("objective"),
            "allowed_context": detail.get("allowed_context"),
            "input": detail.get("input"),
            "constraints": detail.get("constraints"),
            "output_schema": detail.get("output_schema"),
            "executor": a.executor,
        }

    def submit_dispatch_result(self, attempt_id: int, result: dict) -> dict:
        """提交执行结果（Recommendation，非 Final）；进入 SUBMITTED。"""
        self._require_permission("submit_dispatch_result")
        self._require_attempt_scope(attempt_id)
        from routers import external_dispatch as _api
        try:
            out = _api.submit(attempt_id,
                              {"tenant_id": self._auth.tenant_id,
                               "executor": WORKBUDDY_EXECUTOR, "result": result},
                              self._db,
                              authenticated_principal=self._resolve_bound_principal(),
                              defer_commit=True)
        except Exception as exc:
            expiring_callback = self._db.info.pop("callback_expiring_attempt_id", None)
            if expiring_callback == attempt_id:
                # 过期沉降 SQL 失败没有可独立留痕的业务结果，回滚并传播原异常。
                self._db.rollback()
                raise
            expired_callback = self._db.info.get("callback_expired_attempt_id")
            if (isinstance(exc, HTTPException)
                    and exc.detail == "CALLBACK_LEASE_EXPIRED"):
                if expired_callback == attempt_id:
                    self._audit_denied("submit", attempt_id, exc, {
                        "reason_code": "lease_expired"})
                else:
                    self._db.rollback()
                raise
            self._audit_denied("submit", attempt_id, exc, {
                # F-1：普通提交与 Collaboration Callback 共用稳定过期审计码
                "reason_code": self._deny_reason(
                    exc, "CALLBACK_LEASE_EXPIRED", "lease_expired",
                    self._deny_reason(
                        exc, "lease 已过期", "lease_expired", "submit_denied"))})
            raise
        self._audit("submit", attempt_id,
                    {"executor": WORKBUDDY_EXECUTOR, "simulated": False,
                     "lifecycle": "SUBMITTED"})
        return out

    def get_dispatch_status(self, attempt_id: int) -> dict:
        """查询 attempt 状态与 lease 是否过期（审计视图）。"""
        self._require_permission("get_dispatch_status")
        self._require_attempt_scope(attempt_id)
        try:
            return self._dispatch_status_inner(attempt_id)
        except Exception as exc:
            self._audit_denied("get_dispatch_status", attempt_id, exc,
                               {"reason_code": "permission_denied"})
            raise

    def _dispatch_status_inner(self, attempt_id: int) -> dict:
        a = self._db.query(ExternalExecutionAttempt).filter_by(
            id=attempt_id, tenant_id=self._auth.tenant_id).first()
        if a is None:
            raise MCPScopeError("attempt 不存在或无权访问")
        now = datetime.now().isoformat()
        expired = (a.lease_expires_at is not None
                   and a.lease_expires_at < now
                   and a.status in ("CLAIMED", "RUNNING"))
        out = serialize(a)
        out["lease_expired"] = expired
        return out

    def process_dispatch_submission(self, attempt_id: int) -> dict:
        """submit 后触发下游：AI Review + Score Simulation（不替代 Human Accept）。"""
        self._require_permission("process_dispatch_submission")
        self._require_attempt_scope(attempt_id)
        from routers import external_dispatch as _api
        try:
            out = _api.process_submitted(attempt_id,
                                         {"tenant_id": self._auth.tenant_id}, self._db,
                                         defer_commit=True)
        except Exception as exc:
            self._audit_denied("process", attempt_id, exc, {"reason_code": "process_denied"})
            raise
        self._audit("process", attempt_id,
                    {"executor": WORKBUDDY_EXECUTOR,
                     "review_id": out.get("review_id"),
                     "simulation_id": out.get("simulation_id")})
        return out

    def deposit_dispatch_knowledge(self, attempt_id: int,
                                  review_id: Optional[int] = None,
                                  simulation_id: Optional[int] = None) -> dict:
        """沉淀知识（要求已 Human Accept 并产生 Final；WorkBuddy 不自行产生）。"""
        self._require_permission("deposit_dispatch_knowledge")
        self._require_attempt_scope(attempt_id)
        from routers import external_dispatch as _api
        payload: dict = {"tenant_id": self._auth.tenant_id}
        if review_id is not None:
            payload["review_id"] = review_id
        if simulation_id is not None:
            payload["simulation_id"] = simulation_id
        try:
            out = _api.deposit_accepted(attempt_id, payload, self._db,
                                        defer_commit=True)
        except Exception as exc:
            # F-4：Human Gate 拒绝留痕（区分人工 reject / 从未 accept）
            self._audit_denied("deposit", attempt_id, exc,
                               {"reason_code": self._human_gate_reason(attempt_id)})
            raise
        self._audit("deposit", attempt_id, {"executor": WORKBUDDY_EXECUTOR})
        return out

    def retry_dispatch(self, attempt_id: int) -> dict:
        """失败/过期 attempt 重试（新建 READY attempt；受 RetryPolicy 约束）。"""
        self._require_permission("retry_dispatch")
        self._require_attempt_scope(attempt_id)
        from routers import external_dispatch as _api
        try:
            out = _api.retry(attempt_id,
                             {"tenant_id": self._auth.tenant_id}, self._db,
                             defer_commit=True)
        except Exception as exc:
            self._audit_denied("retry", attempt_id, exc, {
                # F-2：重试耗尽 / backoff 未满足 / 非终态 → 均留痕
                "reason_code": self._deny_reason(
                    exc, "retry 已耗尽", "retry_exhausted", "retry_denied")})
            raise
        self._audit("retry", attempt_id, {"executor": WORKBUDDY_EXECUTOR})
        return out

    def report_dispatch_failure(self, attempt_id: int,
                                reason: Optional[str] = None) -> dict:
        """F-3：执行器上报失败 → attempt 进入 FAILED 终态（此前无落库通道）。"""
        self._require_permission("report_dispatch_failure")
        self._require_attempt_scope(attempt_id)
        from routers import external_dispatch as _api
        try:
            out = _api.fail_attempt(attempt_id,
                                    {"tenant_id": self._auth.tenant_id,
                                     "executor": WORKBUDDY_EXECUTOR,
                                     "reason": reason or "executor_reported_failure"},
                                    self._db, defer_commit=True)
        except Exception as exc:
            self._audit_denied("fail", attempt_id, exc, {"reason_code": "fail_denied"})
            raise
        self._audit("fail", attempt_id,
                    {"executor": WORKBUDDY_EXECUTOR, "simulated": False,
                     "lifecycle": "FAILED", "reason": (reason or "executor_reported_failure")[:200]})
        return out

    # ======================================================================
    # Phase5-003 — 投标方案编制工作流 MCP 工具入口（受治理，零新增业务权威）
    # ----------------------------------------------------------------------
    # 边界（既有三层安全 + 编排服务层第四层授权，全部复用）：
    # - 身份：auth.user_id 恒为服务端授权上下文填充的 TenantUser principal id
    #   （客户端自声明参数不可信；严禁用调用参数中的 tenant_id 代替认证）。
    # - 反向身份桥：principal → legacy User 只经 LegacyUserMembership.
    #   tenant_user_id 显式绑定解析（identity_binding 唯一写通道的读侧镜像），
    #   缺失 / 悬空 / 非激活 → fail closed；禁建 Membership、禁 ID 等同猜测。
    # - 编排：只调用 Phase5-002 ProposalGenerationOrchestrator（唯一编排权威），
    #   不复制 execution 状态、不建第二工作流状态机、不复制 Context Manifest。
    # - 内部生成：注入真实 business_ai_launcher.launch_business_ai（Provider
    #   唯一经 AI Gateway）；MCP 不直调 Provider SDK、不读 API Key、不做
    #   Provider fallback；Provider 不可用 → 如实 ExternalPathError（不伪造）。
    # - Human Gate：创建/生成 draft ≠ APPROVED；本工具面不提供 review/approve/
    #   assemble，不写最终投标文件，不自动 application。
    # ======================================================================

    def _draft_principal(self) -> TenantUser:
        """服务端 principal 解析（fail closed，绝不退化匿名授权）。

        auth.user_id 由 transport 授权提供方填充，语义为 TenantUser 主键
        （rbac.has_permission 授权主体）。缺失 / 不存在 / 跨租户 / 非激活
        一律拒绝；身份只来自服务端授权上下文，禁按名称猜测、禁参数推断。
        """
        if self._auth.user_id is None:
            raise MCPAuthError("缺少服务端身份主体（principal），拒绝执行")
        principal = self._db.query(TenantUser).filter(
            TenantUser.id == self._auth.user_id).first()
        if principal is None:
            raise MCPAuthError("身份主体不存在（fail closed）")
        if principal.tenant_id != self._auth.tenant_id:
            raise MCPAuthError("身份主体与授权租户不匹配（fail closed）")
        if (principal.status or "").strip().lower() != "active":
            raise MCPAuthError("身份主体非激活状态（fail closed）")
        return principal

    def _draft_orchestrator(
            self, tool_name: str) -> "ProposalGenerationOrchestrator":
        """构造 Phase5-002 编排器（显式身份映射 + 真实 launcher 注入）。

        legacy User 侧经 LegacyUserMembership.tenant_user_id 反向绑定解析
        （与 identity_bridge 正向解析互为镜像，UNIQUE 约束保证一对一）；
        未绑定 / 悬空 → 审计留痕后 fail closed——create_plan.created_by 为
        NOT NULL 外键，且缺失身份绝不允许退化放行。
        correlation_id 贯穿 MCP 层与编排器审计，便于跨层串联同一调用。
        """
        principal = self._draft_principal()
        membership = self._db.query(LegacyUserMembership).filter(
            LegacyUserMembership.tenant_user_id == principal.id).first()
        legacy_user = None
        if membership is not None:
            legacy_user = self._db.query(User).filter(
                User.id == membership.user_id).first()
        if legacy_user is None:
            self._audit_draft_denied(tool_name, None, "identity_not_bound")
            raise MCPAuthError(
                "principal 未显式绑定 legacy User（identity bridge），拒绝执行")
        # lazy import：proposal_generation_orchestrator → external_agent_gateway
        # → mcp_agent_connector → mcp_tools，顶层导入会成环（既有工具均用
        # 方法内 lazy import，此处保持一致）。
        from proposal_generation_orchestrator import (
            MODE_MIXED, OrchestratorAuthorizationContext,
            ProposalGenerationOrchestrator,
        )
        ctx = OrchestratorAuthorizationContext(
            tenant_id=self._auth.tenant_id,
            legacy_user_id=legacy_user.id,
            principal_id=principal.id,
            actor_username=legacy_user.username,
            legacy_role=legacy_user.role,
            correlation_id=f"mcp-pg-{uuid.uuid4().hex[:12]}",
        )
        # 真实内部链入口（测试可经 monkeypatch business_ai_launcher 模块属性
        # 替换；生产恒为真实 launcher，绝不伪造 Provider 成功）。
        from business_ai_launcher import launch_business_ai
        return ProposalGenerationOrchestrator(
            self._db, ctx, ai_launcher=launch_business_ai)

    def _draft_error(self, tool_name: str, exc: Exception,
                     entity_id: Optional[int] = None) -> MCPError:
        """编排器异常 → MCPError 家族（镜像 HTTP _map_error 语义，fail closed）。

        拒绝转成功为零容忍：任何异常都必须以错误语义抛出并留痕。
        """
        from proposal_generation_orchestrator import (
            ExternalPathError, InputChangedError, InvalidStateTransitionError,
            OrchestratorError, PermissionDeniedError, PlanNotFoundError,
            SectionTaskNotFoundError,
        )
        if isinstance(exc, PermissionDeniedError):
            code, err = "permission_denied", MCPAuthError(str(exc))
        elif isinstance(exc, (PlanNotFoundError, SectionTaskNotFoundError)):
            code, err = "not_found", MCPError(str(exc))
        elif isinstance(exc, (InputChangedError, InvalidStateTransitionError)):
            code, err = "invalid_state", MCPError(str(exc))
        elif isinstance(exc, ExternalPathError):
            code, err = "external_path_failed", MCPError(str(exc))
        elif isinstance(exc, OrchestratorError):
            code, err = "orchestrator_rejected", MCPError(str(exc))
        else:
            code, err = "internal_error", MCPError(
                f"proposal draft 工具执行失败: {exc}")
        self._audit_draft_denied(tool_name, entity_id, code)
        return err

    def _audit_draft_denied(self, tool_name: str, entity_id: Optional[int],
                            reason_code: str) -> None:
        """F-4：方案编制工具拒绝路径审计（稳定 reason_code，可检索）。

        刻意不记录 instruction / prompt / token / manifest 原文（MCP-18）；
        业务成功语义由编排器既有审计（plan_created / section_tasks_generated
        / section_internal_executed / authorization_denied）负责，本层只留
        「拒绝证据」，不重复落敏感内容。
        """
        try:
            self._db.add(AuditLog(
                tenant_id=self._auth.tenant_id,
                user_id=self._auth.user_id,
                entity_type="proposal_generation_mcp_tool",
                entity_id=entity_id if entity_id is not None else 0,
                action=f"mcp.proposal_draft.{tool_name}.denied",
                detail=json.dumps({
                    "tool": tool_name, "reason_code": reason_code,
                    "denied": True, "executor": WORKBUDDY_EXECUTOR,
                }, ensure_ascii=False),
            ))
            self._db.commit()
        except Exception as exc:
            self._db.rollback()
            raise MCPError(
                "AUDIT_WRITE_FAILED：拒绝审计写入失败，操作已回滚") from exc

    def _require_draft_permission(self, tool_name: str) -> None:
        """RBAC 校验 + 拒绝留痕（TOOL_PERMISSIONS → has_permission）。"""
        try:
            self._require_permission(tool_name)
        except MCPError:
            code = ("unknown_tool" if tool_name not in TOOL_PERMISSIONS
                    else "rbac_denied")
            self._audit_draft_denied(tool_name, None, code)
            raise

    # ---------- 参数校验（declarative schema 不强制 → 工具层 fail closed） ----------

    def _draft_require_id(self, tool_name: str, field: str, value: Any,
                          allow_none: bool = False) -> Optional[int]:
        """标识参数必须为正整数；缺失/畸形 → 留痕后 MCPError（禁静默放行）。"""
        if value is None:
            if allow_none:
                return None
            self._audit_draft_denied(tool_name, None, "param_invalid")
            raise MCPError(f"缺少必填参数 {field}")
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            self._audit_draft_denied(tool_name, None, "param_invalid")
            raise MCPError(f"参数 {field} 必须为正整数（收到 {value!r}）")
        return value

    def _draft_require_list(self, tool_name: str, field: str,
                            value: Any) -> Optional[list]:
        if value is None:
            return None
        if not isinstance(value, list):
            self._audit_draft_denied(tool_name, None, "param_invalid")
            raise MCPError(f"参数 {field} 必须为数组（收到 {type(value).__name__}）")
        return value

    def _draft_require_text(self, tool_name: str, field: str,
                            value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            self._audit_draft_denied(tool_name, None, "param_invalid")
            raise MCPError(f"参数 {field} 必须为字符串")
        return value

    # ---------- 六、工具面（Phase5-003，6 个） ----------

    def _require_draft_plan_scope(self, tool_name: str, plan_id: int) -> None:
        context = self._task_json("allowed_context")
        scope = context.get("proposal_draft") or {}
        if scope.get("plan_id") != plan_id:
            self._audit_draft_denied(tool_name, plan_id, "task_scope_denied")
            raise MCPScopeError("编制计划不属于服务端 Task Scope")

    def _require_draft_section_scope(self, tool_name: str,
                                     section_task_id: int) -> None:
        from models_proposal_generation import ProposalSectionTask
        section = self._db.query(ProposalSectionTask).filter_by(
            section_task_id=section_task_id,
            tenant_id=self._auth.tenant_id).first()
        if section is None:
            self._audit_draft_denied(tool_name, section_task_id, "not_found")
            raise MCPScopeError("章节不属于服务端 Task Scope")
        self._require_draft_plan_scope(tool_name, section.plan_id)

    def _require_draft_create_scope(self, bid_id: int,
                                    solution_id: Optional[int]) -> None:
        from models import Solution
        context = self._task_json("allowed_context")
        scope = context.get("proposal_draft") or {}
        if scope.get("bid_id") != bid_id:
            raise MCPScopeError("招标不属于服务端 Task Scope")
        if solution_id is not None:
            solution = self._db.query(Solution).filter_by(
                id=solution_id, tenant_id=self._auth.tenant_id).first()
            if solution is None or solution.tender_id != bid_id:
                raise MCPScopeError("方案不属于服务端 Task Scope")

    def create_proposal_draft_plan(
        self, bid_id: Optional[int] = None,
        generation_strategy: Optional[str] = None,
        solution_id: Optional[int] = None,
        context_package_id: Optional[int] = None,
        section_plan: Optional[list] = None,
        knowledge_asset_refs: Optional[list] = None,
        source_document_refs: Optional[list] = None,
    ) -> dict:
        """创建投标方案编制计划（draft 规划；≠ APPROVED，不写最终投标文件）。

        幂等：同 (tenant, bid, content_hash) 复用既有计划（idempotent=True）。
        """
        self._require_draft_permission("create_proposal_draft_plan")
        bid_id = self._draft_require_id(
            "create_proposal_draft_plan", "bid_id", bid_id)
        solution_id = self._draft_require_id(
            "create_proposal_draft_plan", "solution_id", solution_id,
            allow_none=True)
        context_package_id = self._draft_require_id(
            "create_proposal_draft_plan", "context_package_id",
            context_package_id, allow_none=True)
        section_plan = self._draft_require_list(
            "create_proposal_draft_plan", "section_plan", section_plan)
        knowledge_asset_refs = self._draft_require_list(
            "create_proposal_draft_plan", "knowledge_asset_refs",
            knowledge_asset_refs)
        source_document_refs = self._draft_require_list(
            "create_proposal_draft_plan", "source_document_refs",
            source_document_refs)
        self._require_draft_create_scope(bid_id, solution_id)
        orch = self._draft_orchestrator("create_proposal_draft_plan")
        from proposal_generation_orchestrator import MODE_MIXED
        try:
            result = orch.create_plan(
                bid_id=bid_id,
                generation_strategy=generation_strategy or MODE_MIXED,
                solution_id=solution_id,
                context_package_id=context_package_id,
                section_plan=section_plan,
                knowledge_asset_refs=knowledge_asset_refs,
                source_document_refs=source_document_refs, commit=False)
            package = self._require_task_scope()
            context = self._task_json("allowed_context")
            scope = dict(context.get("proposal_draft") or {})
            scope.update({"bid_id": bid_id, "solution_id": solution_id,
                          "plan_id": result["plan_id"]})
            context["proposal_draft"] = scope
            package.allowed_context = json.dumps(context, ensure_ascii=False)
            self._db.commit()
            return result
        except Exception as exc:  # noqa: BLE001  统一映射，禁把拒绝转成功
            self._db.rollback()
            if "AUDIT_WRITE_FAILED" in str(exc):
                raise MCPError(str(exc)) from exc
            raise self._draft_error("create_proposal_draft_plan", exc)

    def generate_proposal_draft_sections(self,
                                         plan_id: Optional[int] = None) -> dict:
        """按计划展开章节任务（PENDING → READY；幂等，不重复建任务）。"""
        self._require_draft_permission("generate_proposal_draft_sections")
        plan_id = self._draft_require_id(
            "generate_proposal_draft_sections", "plan_id", plan_id)
        self._require_draft_plan_scope("generate_proposal_draft_sections", plan_id)
        orch = self._draft_orchestrator("generate_proposal_draft_sections")
        try:
            return orch.generate_section_tasks(plan_id=plan_id)
        except Exception as exc:  # noqa: BLE001
            raise self._draft_error(
                "generate_proposal_draft_sections", exc, plan_id)

    def execute_proposal_draft_section(
            self, section_task_id: Optional[int] = None,
            instruction: Optional[str] = None) -> dict:
        """内部执行章节（READY/WAITING_HUMAN_APPROVAL → … → WAITING_HUMAN_REVIEW）。

        真实 AI 调用经 business_ai_launcher（AI Gateway 唯一入口）；
        Provider 不可用 → 章节 FAILED + ExternalPathError（诚实失败）。
        执行产物进入 WAITING_HUMAN_REVIEW，**不**自动审批、不写正式正文。
        """
        self._require_draft_permission("execute_proposal_draft_section")
        section_task_id = self._draft_require_id(
            "execute_proposal_draft_section", "section_task_id", section_task_id)
        self._require_draft_section_scope(
            "execute_proposal_draft_section", section_task_id)
        instruction = self._draft_require_text(
            "execute_proposal_draft_section", "instruction", instruction)
        orch = self._draft_orchestrator("execute_proposal_draft_section")
        try:
            return orch.execute_section_internal(
                section_task_id=section_task_id, instruction=instruction)
        except Exception as exc:  # noqa: BLE001
            raise self._draft_error(
                "execute_proposal_draft_section", exc, section_task_id)

    def get_proposal_draft_plan(self,
                                plan_id: Optional[int] = None) -> dict:
        """查询方案编制计划（含章节列表；只读，租户内）。"""
        self._require_draft_permission("get_proposal_draft_plan")
        plan_id = self._draft_require_id(
            "get_proposal_draft_plan", "plan_id", plan_id)
        self._require_draft_plan_scope("get_proposal_draft_plan", plan_id)
        orch = self._draft_orchestrator("get_proposal_draft_plan")
        try:
            return orch.get_plan(plan_id=plan_id)
        except Exception as exc:  # noqa: BLE001
            raise self._draft_error("get_proposal_draft_plan", exc, plan_id)

    def get_proposal_draft_section(
            self, section_task_id: Optional[int] = None) -> dict:
        """查询单个章节任务真实状态（只读，租户内）。"""
        self._require_draft_permission("get_proposal_draft_section")
        section_task_id = self._draft_require_id(
            "get_proposal_draft_section", "section_task_id", section_task_id)
        self._require_draft_section_scope(
            "get_proposal_draft_section", section_task_id)
        orch = self._draft_orchestrator("get_proposal_draft_section")
        try:
            return orch.get_section_task(section_task_id=section_task_id)
        except Exception as exc:  # noqa: BLE001
            raise self._draft_error(
                "get_proposal_draft_section", exc, section_task_id)

    def get_proposal_draft_status(self,
                                  plan_id: Optional[int] = None) -> dict:
        """聚合计划状态（部分失败不静默标记整体成功）。"""
        self._require_draft_permission("get_proposal_draft_status")
        plan_id = self._draft_require_id(
            "get_proposal_draft_status", "plan_id", plan_id)
        self._require_draft_plan_scope("get_proposal_draft_status", plan_id)
        orch = self._draft_orchestrator("get_proposal_draft_status")
        try:
            return orch.aggregate_plan_status(plan_id=plan_id)
        except Exception as exc:  # noqa: BLE001
            raise self._draft_error("get_proposal_draft_status", exc, plan_id)


def dispatch(db: Session, auth: MCPAuthContext, tool: str,
             **params) -> dict:
    """MCP 工具分发入口。

    供 MCP transport（未来 TASK-023 WorkBuddy）调用。
    返回 {tool, result} 或抛 MCPError。
    """
    tools = MCPTools(db, auth)
    method = getattr(tools, tool, None)
    if method is None or not callable(method) or tool.startswith("_"):
        raise MCPError(f"未知工具: {tool}")
    result = method(**params)
    return {"tool": tool, "result": result}
