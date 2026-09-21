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
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from database import serialize
from models import (
    ExternalDispatch,
    ExternalExecutionAttempt,
    AITaskPackage,
    AuditLog,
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

    # ---------- 认证 / 授权 ----------

    def _authorize(self) -> None:
        if not self._auth or not self._auth.tenant_id:
            raise MCPAuthError("缺少认证上下文")

    def _require_permission(self, tool_name: str) -> None:
        perm = TOOL_PERMISSIONS.get(tool_name)
        if perm is None:
            raise MCPError(f"未知工具: {tool_name}")
        # 未提供 user_id 时，视为通过授权（transport 层负责填充真实身份）
        if self._auth.user_id is not None:
            if not has_permission(self._db, self._auth.tenant_id,
                                  self._auth.user_id, perm):
                raise MCPAuthError(f"用户无权限 {perm} 调用 {tool_name}")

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
        p = ent.get_biz_project(self._db, project_id)
        if p.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("项目不属于该租户")
        return ent._biz_project_dict(p)

    # ---------- 工具：评分项 / 策略 ----------

    def get_score_items(self, score_card_id: int) -> list[dict]:
        """获取授权评分项（走业务服务层，无 SQL）。"""
        self._require_permission("get_score_items")
        items = sc.list_score_items(self._db, self._auth.tenant_id, score_card_id)
        return [sc._item_dict(i) for i in items]

    def get_strategy(self, strategy_id: int) -> dict:
        """获取授权策略。"""
        self._require_permission("get_strategy")
        s = st.get_strategy(self._db, strategy_id)
        if s.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("策略不属于该租户")
        return st._strategy_dict(s)

    # ---------- 工具：产品 / 指标（Task Scope 内引用） ----------

    def get_products(self, task_id: str) -> list[dict]:
        """获取授权产品引用（来自任务包 allowed_context，不查 legacy 单租户表）。"""
        self._require_permission("get_products")
        pkg = tp.get_task_package(self._db, task_id)
        if pkg.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("任务包不属于该租户")
        ctx = json.loads(pkg.allowed_context or "{}")
        # 从授权上下文取 products（最小权限）；未授权则为空
        return ctx.get("products", []) if isinstance(ctx.get("products"), list) else []

    def get_indicators(self, task_id: str) -> list[dict]:
        """获取授权指标引用（来自任务包 allowed_context）。"""
        self._require_permission("get_indicators")
        pkg = tp.get_task_package(self._db, task_id)
        if pkg.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("任务包不属于该租户")
        ctx = json.loads(pkg.allowed_context or "{}")
        return ctx.get("indicators", []) if isinstance(ctx.get("indicators"), list) else []

    # ---------- 工具：知识上下文 ----------

    def get_knowledge_context(self, task_id: str) -> dict:
        """获取授权知识上下文（最小权限：只含 allowed_document_ids）。"""
        self._require_permission("get_knowledge_context")
        pkg = tp.get_task_package(self._db, task_id)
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
        from job import get_job, set_job_result
        job = get_job(self._db, job_id)
        if job.tenant_id != self._auth.tenant_id:
            raise MCPScopeError("Job 不属于该租户")
        set_job_result(self._db, job_id, result)
        return {"ok": True, "job_id": job_id}

    def update_job_status(self, job_id: int, status: str) -> dict:
        """更新 AI Job 状态（走 job.py 状态机）。"""
        self._require_permission("update_job_status")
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

    def _audit(self, action: str, entity_id: Any, detail: dict) -> None:
        """落地外部执行审计（executor=WorkBuddy, simulated=false）。"""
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
            self._db.commit()
        except Exception:
            try:
                self._db.rollback()
            except Exception:
                pass

    def get_executor_contract(self) -> dict:
        """返回 External Executor 注册/配置契约（身份、lease、工具、生命周期）。"""
        self._require_permission("get_executor_contract")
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
                "retry_dispatch",
            ],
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
        now = datetime.now().isoformat()
        rows = self._db.query(ExternalDispatch).filter_by(
            tenant_id=self._auth.tenant_id).all()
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
        from routers import external_dispatch as _api
        out = _api.claim(dispatch_id,
                         {"tenant_id": self._auth.tenant_id,
                          "executor": WORKBUDDY_EXECUTOR}, self._db)
        self._audit("claim", out.get("id"),
                    {"executor": WORKBUDDY_EXECUTOR, "simulated": False,
                     "lifecycle": "CLAIMED"})
        return out

    def heartbeat(self, attempt_id: int) -> dict:
        """lease 续约（首次心跳 CLAIMED→RUNNING）。"""
        self._require_permission("heartbeat")
        from routers import external_dispatch as _api
        out = _api.heartbeat(attempt_id,
                             {"tenant_id": self._auth.tenant_id,
                              "executor": WORKBUDDY_EXECUTOR}, self._db)
        self._audit("heartbeat", attempt_id,
                    {"executor": WORKBUDDY_EXECUTOR, "simulated": False,
                     "lifecycle": out.get("status")})
        return out

    def get_dispatch_context(self, attempt_id: int) -> dict:
        """获取 task-scoped / 最小必要上下文（禁止 dump 全库）。"""
        self._require_permission("get_dispatch_context")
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
        from routers import external_dispatch as _api
        out = _api.submit(attempt_id,
                          {"tenant_id": self._auth.tenant_id,
                           "executor": WORKBUDDY_EXECUTOR, "result": result},
                          self._db)
        self._audit("submit", attempt_id,
                    {"executor": WORKBUDDY_EXECUTOR, "simulated": False,
                     "lifecycle": "SUBMITTED"})
        return out

    def get_dispatch_status(self, attempt_id: int) -> dict:
        """查询 attempt 状态与 lease 是否过期（审计视图）。"""
        self._require_permission("get_dispatch_status")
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
        from routers import external_dispatch as _api
        out = _api.process_submitted(attempt_id,
                                     {"tenant_id": self._auth.tenant_id}, self._db)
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
        from routers import external_dispatch as _api
        payload: dict = {"tenant_id": self._auth.tenant_id}
        if review_id is not None:
            payload["review_id"] = review_id
        if simulation_id is not None:
            payload["simulation_id"] = simulation_id
        out = _api.deposit_accepted(attempt_id, payload, self._db)
        self._audit("deposit", attempt_id, {"executor": WORKBUDDY_EXECUTOR})
        return out

    def retry_dispatch(self, attempt_id: int) -> dict:
        """失败/过期 attempt 重试（新建 READY attempt）。"""
        self._require_permission("retry_dispatch")
        from routers import external_dispatch as _api
        out = _api.retry(attempt_id,
                         {"tenant_id": self._auth.tenant_id}, self._db)
        self._audit("retry", attempt_id, {"executor": WORKBUDDY_EXECUTOR})
        return out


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
