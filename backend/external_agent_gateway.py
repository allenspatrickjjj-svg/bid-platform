"""External Agent Gateway（Phase2，TASK-E 服务层授权边界恢复）
外部 Agent 协同网关，负责：
- Authentication & RBAC（服务层强制，HTTP/非 HTTP 调用一律受控）
- Tenant Isolation
- Human Gate A（外发前审核）
- 任务调度
- MCP Connector 调用
- Result Validation
- Human Gate B（结果导入前审核）
- Import as Draft（持久化 Draft 记录，AI 生成标记 + 引用追溯）
- 审计日志（AuthorizationDenied 与关键操作均留痕）
"""
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
import hashlib
import json
import logging
import uuid
from time_utils import utcnow

from fastapi import HTTPException

from identity_bridge import principal_id
from rbac import has_permission
from models import AuditLog, User
from models_agent_collaboration import (
    BidContextPackage,
    ExternalAgentDraft,
    ExternalAgentResult,
    ExternalAgentTask,
)
from context_package_builder import ContextPackageBuilder
from mcp_agent_connector import MCPAgentConnector
from agent_task_dispatcher import AgentTaskDispatcher
from external_agent_result_validator import ExternalAgentResultValidator

logger = logging.getLogger("external-agent-gateway")


# ----------------------------------------------------------------------
# AuthorizationContext —— 服务层授权的显式输入（路由负责解析身份）
# ----------------------------------------------------------------------

@dataclass
class AuthorizationContext:
    """Gateway 服务层授权上下文（由路由层构造，Gateway 不得自行猜测）。

    - tenant_id / legacy_user_id / principal_id 均来自服务端已认证会话
      与已校验的成员关系，绝不接受客户端直接提交；
    - principal_id = 身份桥解析出的 TenantUser 主键；未绑定时为 None，
      此时走正式的 legacy 兼容策略（legacy_role 白名单），绝不隐式放行；
    - correlation_id 贯穿审计。
    """
    tenant_id: int
    legacy_user_id: int
    principal_id: Optional[int]
    actor_username: str
    legacy_role: Optional[str]
    correlation_id: str


class ExternalAgentGateway:
    """外部 Agent 协同网关，严格遵循：
    1. 复用现有认证、RBAC、租户隔离、审计机制
    2. 复用 Phase4 Agent Execution 状态机与 Human Gate
    3. 强制 provider/capability allowlist
    4. 双重 Human Gate 隔离
    5. 服务层 RBAC 强校验（不依赖路由层单独把关）
    6. 审计日志完整（含授权拒绝事件）
    """

    # 操作 → (权限点, legacy 兼容角色白名单)。白名单仅用于「身份未绑定
    # TenantUser」的存量会话，属于显式、可审计的兼容策略，而非隐式放行。
    _OPERATION_PERMISSIONS: Dict[str, tuple] = {
        "create": ("bid.agent.create", ("admin", "manager")),
        "approve": ("bid.agent.approve", ("admin", "manager")),
        "dispatch": ("bid.agent.dispatch", ("admin", "manager")),
        "review": ("bid.agent.review", ("admin", "manager")),
        "import_draft": ("bid.agent.import_draft", ("admin", "manager")),
        "cancel_retry": ("bid.agent.dispatch", ("admin", "manager")),
        "read": ("bid.agent.read", ("admin", "manager", "member")),
    }

    def __init__(self, db: Session, auth_context: AuthorizationContext):
        self.db = db
        self.auth_context = auth_context
        self.tenant_id = auth_context.tenant_id
        # 初始化核心组件
        self.context_builder = ContextPackageBuilder(db, tenant_id=self.tenant_id)
        self.mcp_connector = MCPAgentConnector(db, tenant_id=self.tenant_id)
        self.task_dispatcher = AgentTaskDispatcher(db, tenant_id=self.tenant_id)
        self.result_validator = ExternalAgentResultValidator(db, tenant_id=self.tenant_id)

    # --------------------------------------------------------------
    # 服务层授权（HTTP/非 HTTP 调用必经）
    # --------------------------------------------------------------

    def _authorize(self, operation: str) -> None:
        """对当前 auth_context 执行服务层 RBAC 判定（fail closed）。

        顺序：
        1. principal_id 已绑定 → 真实 RBAC 判定；无权限即拒绝并记审计；
        2. principal_id 未绑定 → legacy 兼容策略：legacy_role 必须在白名单，
           否则拒绝并记审计。
        """
        permission_code, fallback_roles = self._OPERATION_PERMISSIONS[operation]
        if self.auth_context.principal_id is not None:
            allowed = has_permission(
                self.db, self.tenant_id,
                self.auth_context.principal_id, permission_code,
            )
        else:
            allowed = self.auth_context.legacy_role in fallback_roles
        if not allowed:
            self._write_audit(
                action="external_agent.authorization_denied",
                entity_type="external_agent_operation",
                entity_id=0,
                detail=json.dumps({
                    "operation": operation,
                    "permission": permission_code,
                    "actor": self.auth_context.actor_username,
                    "principal_id": self.auth_context.principal_id,
                    "legacy_role": self.auth_context.legacy_role,
                    "correlation_id": self.auth_context.correlation_id,
                }, ensure_ascii=False),
            )
            raise HTTPException(
                status_code=403,
                detail=f"Permission denied: requires {permission_code} (operation: {operation})",
            )

    def _write_audit(self, action: str, entity_type: str, entity_id: int,
                     detail: str) -> None:
        """持久化审计记录（user_id 为 TenantUser 主键，未绑定时为 None）。"""
        try:
            self.db.add(AuditLog(
                tenant_id=self.tenant_id,
                user_id=self.auth_context.principal_id,
                entity_type=entity_type,
                entity_id=entity_id,
                action=action,
                detail=detail,
            ))
            self.db.flush()
        except Exception as exc:
            self.db.rollback()
            logger.error("AUDIT_WRITE_FAILED", extra={
                "action": action,
                "tenant_id": self.tenant_id,
            })
            raise HTTPException(
                status_code=500, detail="AUDIT_WRITE_FAILED") from exc

    # --------------------------------------------------------------
    # 任务创建（Gate A 前置）
    # --------------------------------------------------------------

    def submit_agent_task(self, bid_id: int, analysis_result: Dict[str, Any], capability: str, task_instruction: str,
                         requested_sections: list, idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """提交外部 Agent 任务，完整流程：
        1. 服务层权限检查：bid.agent.create
        2. 构建 BidContextPackage（Human Gate A 前置审核）
        3. 创建 ExternalAgentTask（WAITING_HUMAN_APPROVAL）
        4. 任务停留在 WAITING_HUMAN_APPROVAL —— Human Gate A 必须人工审批，
           由独立授权主体通过 /tasks/{id}/approve 显式放行；
           本函数绝不自动批准（Gate A 红线）。
        """
        try:
            # 1. 服务层权限检查（HTTP/非 HTTP 调用均必经，不得绕过）
            self._authorize("create")

            # 2. 构建 BidContextPackage
            context_package = self.context_builder.build_from_bid_analysis(
                bid_id=bid_id,
                analysis_result=analysis_result,
                created_by=self.auth_context.legacy_user_id
            )

            # 3. 创建 ExternalAgentTask（幂等支持）
            existing_task = None
            if idempotency_key:
                existing_task = self.db.query(ExternalAgentTask).filter(
                    ExternalAgentTask.tenant_id == self.tenant_id,
                    ExternalAgentTask.idempotency_key == idempotency_key
                ).first()
                if existing_task:
                    # Idempotent response: return same structure as first request
                    # (backward compat: tests expect resp1.json() == resp2.json())
                    return {
                        "success": True,
                        "task_id": existing_task.task_id,
                        "status": existing_task.status,
                        "context_package_id": existing_task.context_package_id,
                        "correlation_id": existing_task.correlation_id,
                        "requires_human_gate_a": True,  # Always true (Gate A never auto-approved)
                    }

            task = ExternalAgentTask(
                tenant_id=self.tenant_id,
                bid_id=bid_id,
                context_package_id=context_package.context_package_id,
                capability=capability,
                task_instruction=task_instruction,
                requested_sections=requested_sections,
                provider=self.mcp_connector.get_default_provider(),
                status="WAITING_HUMAN_APPROVAL",  # Human Gate A 前置状态
                correlation_id=f"corr-{utcnow().timestamp()}",
                idempotency_key=idempotency_key,
                requested_by=self.auth_context.legacy_user_id
            )
            self.db.add(task)
            self.db.flush()

            # 4. Human Gate A —— 任务停留在 WAITING_HUMAN_APPROVAL，等待人工审批。
            #    绝不自动批准、绝不自动 dispatch。只有具备 bid.agent.approve 权限
            #    且非任务创建者的审批人，通过 POST /tasks/{id}/approve 显式放行后，
            #    状态才会流转到 APPROVED_FOR_DISPATCH。
            logger.info("AGENT_TASK_AWAITING_GATE_A", extra={
                "task_id": task.task_id,
                "tenant_id": self.tenant_id,
                "requested_by": self.auth_context.legacy_user_id,
            })

            # 5. 审计日志（logger + 持久化）
            logger.info("AGENT_TASK_SUBMIT", extra={
                "task_id": task.task_id,
                "bid_id": bid_id,
                "context_package_id": context_package.context_package_id,
                "tenant_id": self.tenant_id,
                "user_id": self.auth_context.legacy_user_id,
                "capability": capability
            })
            self._write_audit(
                action="external_agent.task_submit",
                entity_type="external_agent_task",
                entity_id=task.task_id,
                detail=json.dumps({
                    "task_id": task.task_id,
                    "bid_id": bid_id,
                    "context_package_id": context_package.context_package_id,
                    "capability": capability,
                    "actor": self.auth_context.actor_username,
                    "correlation_id": self.auth_context.correlation_id,
                }, ensure_ascii=False),
            )

            self.db.commit()
            return {
                "success": True,
                "task_id": task.task_id,
                "status": task.status,
                "context_package_id": context_package.context_package_id,
                "correlation_id": task.correlation_id,
                "requires_human_gate_a": True,
            }

        except Exception as e:
            logger.error("AGENT_TASK_SUBMIT_FAILED", extra={
                "bid_id": bid_id,
                "tenant_id": self.tenant_id,
                "error": str(e)
            })
            raise

    def persist_external_callback(self, *, task: ExternalAgentTask,
                                  raw_response: Any,
                                  proposed_sections: Dict,
                                  citations: List[Dict],
                                  raw_response_ref: str,
                                  execution_metadata: Dict[str, Any]) -> Dict[str, Any]:
        """Persist a provenance-checked callback; never auto-approve Gate B."""
        try:
            validation = self.result_validator.validate_result(
                task_id=task.task_id, provider=task.provider,
                proposed_sections=proposed_sections, citations=citations,
            )
            if not validation["passed"]:
                task.status = "FAILED"
                task.failure_code = "RESULT_VALIDATION_FAILED"
                task.failure_message = validation["message"]
                self._write_audit(
                    action="external_agent.result_validation_failed",
                    entity_type="external_agent_task", entity_id=task.task_id,
                    detail=json.dumps({
                        "task_id": task.task_id, "validation": validation,
                        "execution": execution_metadata,
                    }, ensure_ascii=False),
                )
                return {
                    "success": False, "task_id": task.task_id,
                    "status": task.status, "validation": validation,
                    "execution": execution_metadata,
                }
            result = ExternalAgentResult(
                task_id=task.task_id, tenant_id=self.tenant_id,
                provider=task.provider, raw_response_ref=raw_response_ref,
                normalized_content=json.dumps(raw_response, ensure_ascii=False),
                proposed_sections=proposed_sections, citations=citations,
                validation_status=validation["status"],
                validation_findings=json.dumps(validation["findings"], ensure_ascii=False),
                reviewed_by=None, accepted=None,
            )
            self.db.add(result)
            self.db.flush()
            task.status = "WAITING_RESULT_REVIEW"
            task.failure_code = None
            task.failure_message = None
            self._write_audit(
                action="external_agent.result_received",
                entity_type="external_agent_result", entity_id=result.result_id,
                detail=json.dumps({
                    "task_id": task.task_id, "result_id": result.result_id,
                    "validation_status": validation["status"],
                    "execution": execution_metadata,
                    "human_gate_b_required": True,
                }, ensure_ascii=False),
            )
            return {
                "success": True, "result_id": result.result_id,
                "task_id": task.task_id, "status": task.status,
                "validation": validation, "execution": execution_metadata,
            }
        except Exception:
            self.db.rollback()
            raise

    def receive_agent_result(self, task_id: int, provider: str, raw_response: Any,
                            proposed_sections: Dict, citations: List[Dict]) -> Dict[str, Any]:
        """旧直收入口没有执行来源证明，永久关闭；只接受认证 callback。"""
        raise HTTPException(
            status_code=409,
            detail="EXECUTION_PROVENANCE_REQUIRED: use authenticated dispatch callback")

    def approve_result(self, result_id: int, accept: bool, notes: Optional[str] = None) -> Dict[str, Any]:
        """兼容调用统一进入完整 Gate B，禁止独立写审批状态。"""
        result = self.db.query(ExternalAgentResult).filter(
            ExternalAgentResult.result_id == result_id,
            ExternalAgentResult.tenant_id == self.tenant_id,
        ).first()
        if result is None:
            raise HTTPException(status_code=404, detail="Result not found")
        return self.review_task_result(result.task_id, accept, notes)

    # --------------------------------------------------------------
    # 任务查询辅助
    # --------------------------------------------------------------

    def _get_task_or_404(self, task_id: int) -> ExternalAgentTask:
        """租户隔离地获取任务；不存在或跨租户一律 404（fail closed）。"""
        task = self.db.query(ExternalAgentTask).filter(
            ExternalAgentTask.task_id == task_id,
            ExternalAgentTask.tenant_id == self.tenant_id,
        ).first()
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    def _get_context_package(self, context_package_id: int) -> Optional[BidContextPackage]:
        return self.db.query(BidContextPackage).filter(
            BidContextPackage.context_package_id == context_package_id,
            BidContextPackage.tenant_id == self.tenant_id,
        ).first()

    # --------------------------------------------------------------
    # Gate A 审批 / 派发 / 取消 / 重试（服务层授权 + 状态机 + 审批失效检测）
    # --------------------------------------------------------------

    def approve_task_gate_a(self, task_id: int, notes: Optional[str] = None) -> Dict[str, Any]:
        """Gate A 人工审批：WAITING_HUMAN_APPROVAL → APPROVED_FOR_DISPATCH。

        红线：
        - 服务层授权 bid.agent.approve（非 HTTP 调用同样受控）；
        - 职责分离：任务创建者不得批准自己的任务；
        - 审批基于当前 Context Package 内容（approved_context_hash 失效检测）。
        """
        self._authorize("approve")
        task = self._get_task_or_404(task_id)
        if task.status != "WAITING_HUMAN_APPROVAL":
            raise HTTPException(
                status_code=400,
                detail=f"Task cannot be approved (current status: {task.status})",
            )
        # 职责分离（Gate A 红线）
        if task.requested_by == self.auth_context.legacy_user_id:
            raise HTTPException(
                status_code=403,
                detail="Self-approval forbidden: task creator cannot approve their own task (Gate A segregation of duties)",
            )
        context_package = self._get_context_package(task.context_package_id)
        if context_package and context_package.content_hash:
            approved_hash = getattr(task, "approved_context_hash", None)
            if approved_hash and approved_hash != context_package.content_hash:
                raise HTTPException(
                    status_code=409,
                    detail="Context package changed after prior approval; re-approval required",
                )
        task.human_gate_a_approved = True
        task.human_gate_a_approved_at = utcnow()
        task.human_gate_a_approved_by = self.auth_context.legacy_user_id
        if context_package and context_package.content_hash:
            task.approved_context_hash = context_package.content_hash
        task.status = "APPROVED_FOR_DISPATCH"
        self._write_audit(
            action="external_agent.task_approved_gate_a",
            entity_type="external_agent_task",
            entity_id=task.task_id,
            detail=json.dumps({
                "task_id": task.task_id,
                "approved_context_hash": task.approved_context_hash,
                "actor": self.auth_context.actor_username,
                "notes": notes,
                "correlation_id": self.auth_context.correlation_id,
            }, ensure_ascii=False),
        )
        self.db.commit()
        logger.info("TASK_APPROVED", extra={
            "task_id": task_id,
            "tenant_id": self.tenant_id,
            "approved_by": self.auth_context.actor_username,
        })
        return {
            "success": True,
            "task_id": task.task_id,
            "status": task.status,
            "message": "Task approved by Gate A",
            "notes": notes,
        }

    def dispatch_task(self, task_id: int) -> Dict[str, Any]:
        """派发任务：APPROVED_FOR_DISPATCH → QUEUED。

        前置校验：
        - 服务层授权 bid.agent.dispatch；
        - Gate A 审批必须真实存在；
        - 审批后 Context Package 未变化（变化则审批失效、状态回退、409）。
        """
        self._authorize("dispatch")
        task = self._get_task_or_404(task_id)
        if task.status != "APPROVED_FOR_DISPATCH":
            raise HTTPException(
                status_code=400,
                detail=f"Task cannot be dispatched (current status: {task.status})",
            )
        if not task.human_gate_a_approved:
            raise HTTPException(
                status_code=403,
                detail="Gate A approval missing; task cannot be dispatched without human approval",
            )
        if task.approved_context_hash:
            context_package = self._get_context_package(task.context_package_id)
            if context_package and context_package.content_hash != task.approved_context_hash:
                # 审批失效：回退状态，强制重新走 Gate A
                task.status = "WAITING_HUMAN_APPROVAL"
                task.human_gate_a_approved = False
                task.human_gate_a_approved_at = None
                task.human_gate_a_approved_by = None
                task.approved_context_hash = None
                self.db.commit()
                raise HTTPException(
                    status_code=409,
                    detail="Context package changed after Gate A approval; approval invalidated, re-approval required",
                )
        try:
            from models import BizProject
            project = self.db.query(BizProject).filter_by(
                id=task.bid_id, tenant_id=self.tenant_id).first()
            if project is None:
                raise HTTPException(status_code=403, detail="PROJECT_SCOPE_REQUIRED")
            from external_agent_execution_bridge import dispatch_collaboration_task
            execution = dispatch_collaboration_task(self.db, task)
            task.status = "QUEUED"
            task.started_at = utcnow()
            self._write_audit(
                action="external_agent.task_dispatched",
                entity_type="external_agent_task",
                entity_id=task.task_id,
                detail=json.dumps({
                    "task_id": task.task_id,
                    "actor": self.auth_context.actor_username,
                    "correlation_id": self.auth_context.correlation_id,
                    "execution": execution,
                }, ensure_ascii=False),
            )
            self.db.commit()
        except HTTPException:
            self.db.rollback()
            raise
        except Exception as exc:
            self.db.rollback()
            logger.error("TASK_DISPATCH_FAILED", extra={
                "task_id": task_id, "tenant_id": self.tenant_id,
            })
            raise HTTPException(
                status_code=502, detail="EXTERNAL_DISPATCH_PREPARATION_FAILED") from exc
        logger.info("TASK_DISPATCHED", extra={
            "task_id": task_id,
            "tenant_id": self.tenant_id,
            "dispatched_by": self.auth_context.actor_username,
        })
        return {
            "success": True,
            "task_id": task.task_id,
            "status": task.status,
            "execution": execution,
            "message": "Task dispatch prepared; external execution remains unverified",
        }

    def cancel_task(self, task_id: int, reason: str) -> Dict[str, Any]:
        """取消任务：仅 QUEUED/RUNNING 可取消。服务层授权 bid.agent.dispatch。"""
        self._authorize("cancel_retry")
        task = self._get_task_or_404(task_id)
        if task.status not in ["QUEUED", "RUNNING"]:
            raise HTTPException(
                status_code=400,
                detail=f"Task cannot be cancelled (current status: {task.status})",
            )
        task.status = "CANCELLED"
        task.completed_at = utcnow()
        self._write_audit(
            action="external_agent.task_cancelled",
            entity_type="external_agent_task",
            entity_id=task.task_id,
            detail=json.dumps({
                "task_id": task.task_id,
                "reason": reason,
                "actor": self.auth_context.actor_username,
                "correlation_id": self.auth_context.correlation_id,
            }, ensure_ascii=False),
        )
        self.db.commit()
        logger.info("TASK_CANCELLED", extra={
            "task_id": task_id,
            "tenant_id": self.tenant_id,
            "cancelled_by": self.auth_context.actor_username,
        })
        return {
            "success": True,
            "task_id": task.task_id,
            "status": task.status,
            "message": "Task cancelled",
            "reason": reason,
        }

    def retry_task(self, task_id: int) -> Dict[str, Any]:
        """重试失败任务：FAILED → APPROVED_FOR_DISPATCH。服务层授权 bid.agent.dispatch。"""
        self._authorize("cancel_retry")
        task = self._get_task_or_404(task_id)
        if task.status != "FAILED":
            raise HTTPException(
                status_code=400,
                detail=f"Only failed tasks can be retried (current status: {task.status})",
            )
        task.status = "APPROVED_FOR_DISPATCH"
        task.started_at = None
        task.completed_at = None
        task.retry_count = (task.retry_count or 0) + 1
        self._write_audit(
            action="external_agent.task_retried",
            entity_type="external_agent_task",
            entity_id=task.task_id,
            detail=json.dumps({
                "task_id": task.task_id,
                "retry_count": task.retry_count,
                "actor": self.auth_context.actor_username,
                "correlation_id": self.auth_context.correlation_id,
            }, ensure_ascii=False),
        )
        self.db.commit()
        logger.info("TASK_RETRIED", extra={
            "task_id": task_id,
            "tenant_id": self.tenant_id,
            "retry_count": task.retry_count,
        })
        return {
            "success": True,
            "task_id": task.task_id,
            "status": task.status,
            "message": "Task scheduled for retry",
            "retry_count": task.retry_count,
        }

    # --------------------------------------------------------------
    # Gate B 评审（hash 失效检测 + 职责分离）
    # --------------------------------------------------------------

    @staticmethod
    def _result_hash(result: ExternalAgentResult) -> str:
        return hashlib.sha256((result.normalized_content or "").encode("utf-8")).hexdigest()

    def _require_result_execution(self, result: ExternalAgentResult) -> None:
        """评审和导入只接受仍归属于当前 TASK-005 执行链的结果。"""
        from external_agent_execution_bridge import ATTEMPT_REF_PREFIX
        reference = result.raw_response_ref or ""
        if not reference.startswith(ATTEMPT_REF_PREFIX):
            raise HTTPException(status_code=409, detail="EXECUTION_PROVENANCE_REQUIRED")
        try:
            attempt_id = int(reference[len(ATTEMPT_REF_PREFIX):])
        except ValueError as exc:
            raise HTTPException(status_code=409, detail="EXECUTION_PROVENANCE_REQUIRED") from exc
        from external_agent_execution_bridge import current_attempt
        _attempt, _dispatch, _package, task = current_attempt(
            self.db, self.tenant_id, attempt_id)
        if task.task_id != result.task_id:
            raise HTTPException(status_code=409, detail="CALLBACK_RESULT_PROVENANCE_MISMATCH")

    def review_task_result(self, task_id: int, approved: bool,
                           notes: Optional[str] = None) -> Dict[str, Any]:
        """Gate B 人工评审：WAITING_RESULT_REVIEW → ACCEPTED / REJECTED。

        红线：
        - 服务层授权 bid.agent.review；
        - 职责分离：任务创建者不得审核自己任务的结果；
        - 记录审核时结果 hash（reviewed_result_hash），内容变化后审核失效。
        """
        self._authorize("review")
        task = self._get_task_or_404(task_id)
        if task.status != "WAITING_RESULT_REVIEW":
            raise HTTPException(
                status_code=400,
                detail=f"Result cannot be reviewed (current status: {task.status})",
            )
        result = self.db.query(ExternalAgentResult).filter(
            ExternalAgentResult.task_id == task_id,
            ExternalAgentResult.tenant_id == self.tenant_id,
        ).first()
        if not result:
            raise HTTPException(status_code=404, detail="Result not found")
        # 职责分离（Gate B 红线）先于执行来源读取：创建者自审始终是 403。
        if task.requested_by == self.auth_context.legacy_user_id:
            raise HTTPException(
                status_code=403,
                detail="Self-review forbidden: task creator cannot review their own task result (Gate B segregation of duties)",
            )
        self._require_result_execution(result)
        current_hash = self._result_hash(result)
        reviewed_hash = getattr(result, "reviewed_result_hash", None)
        if reviewed_hash and reviewed_hash != current_hash:
            raise HTTPException(
                status_code=409,
                detail="Result content changed after prior review; re-review required",
            )
        result.reviewed_by = self.auth_context.legacy_user_id
        result.reviewed_at = utcnow()
        result.accepted = approved
        result.reviewed_result_hash = current_hash
        if approved:
            task.status = "ACCEPTED"
            message = "Result approved by Gate B"
        else:
            task.status = "REJECTED"
            message = "Result rejected by Gate B"
        task.completed_at = utcnow()
        try:
            self._write_audit(
                action="external_agent.result_reviewed",
                entity_type="external_agent_result",
                entity_id=result.result_id,
                detail=json.dumps({
                    "task_id": task.task_id,
                    "result_id": result.result_id,
                    "approved": approved,
                    "reviewed_result_hash": current_hash,
                    "actor": self.auth_context.actor_username,
                    "notes": notes,
                    "correlation_id": self.auth_context.correlation_id,
                }, ensure_ascii=False),
            )
        except Exception:
            self.db.rollback()
            raise
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        logger.info("RESULT_REVIEWED", extra={
            "task_id": task_id,
            "result_id": result.result_id,
            "tenant_id": self.tenant_id,
            "reviewed_by": self.auth_context.actor_username,
            "approved": approved,
        })
        return {
            "success": approved,
            "task_id": task.task_id,
            "result_id": result.result_id,
            "status": task.status,
            "message": message,
            "notes": notes,
        }

    # --------------------------------------------------------------
    # Import as Draft（真实持久化语义，TASK-E 缺口三）
    # --------------------------------------------------------------

    def import_result_as_draft(self, task_id: int,
                               chapter_id: Optional[int] = None,
                               commit: bool = True) -> Dict[str, Any]:
        """把 Gate B 已接受的结果导入为持久化 Draft 记录（真实语义）。

        强制：
        - 服务层授权 bid.agent.import_draft；
        - 任务必须 ACCEPTED 且 Gate B 真实通过（accepted=True）；
        - Gate B 失效检测：评审后结果内容变化 → 审核失效、状态重置、409；
        - 幂等：同一 (task_id, result_id) 重复导入返回同一 Draft（不重复创建）；
        - Draft 携带 AI_GENERATED / EXTERNAL_AGENT_GENERATED / HUMAN_REVIEW_REQUIRED
          标记与 citation_trace；绝不写入正式 Proposal/ACTIVE Knowledge Asset。
        """
        self._authorize("import_draft")
        task = self._get_task_or_404(task_id)
        if task.status != "ACCEPTED":
            raise HTTPException(
                status_code=400,
                detail=f"Only accepted tasks can be imported (current status: {task.status})",
            )
        result = self.db.query(ExternalAgentResult).filter(
            ExternalAgentResult.task_id == task_id,
            ExternalAgentResult.tenant_id == self.tenant_id,
            ExternalAgentResult.accepted == True,
        ).first()
        if not result:
            raise HTTPException(status_code=403, detail="Result not approved by Gate B")
        self._require_result_execution(result)
        if not result.reviewed_result_hash:
            raise HTTPException(status_code=409, detail="GATE_B_REVIEW_HASH_REQUIRED")
        # Gate B 失效检测：评审后结果内容是否发生变化
        if result.reviewed_result_hash:
            current_hash = self._result_hash(result)
            if current_hash != result.reviewed_result_hash:
                # 评审失效：重置 Gate B 状态，强制重新评审
                result.accepted = False
                result.reviewed_by = None
                result.reviewed_at = None
                result.reviewed_result_hash = None
                task.status = "WAITING_RESULT_REVIEW"
                self.db.commit()
                raise HTTPException(
                    status_code=409,
                    detail="Result content changed after Gate B review; review invalidated, re-review required",
                )
        # 幂等：同 (task_id, result_id) 已导入则直接返回既有 Draft
        existing = self.db.query(ExternalAgentDraft).filter(
            ExternalAgentDraft.task_id == task.task_id,
            ExternalAgentDraft.result_id == result.result_id,
        ).first()
        if existing:
            return {
                "success": True,
                "task_id": task.task_id,
                "result_id": result.result_id,
                "draft_id": existing.draft_id,
                "status": "imported_as_draft",
                "message": "Result already imported as draft (idempotent)",
                "chapter_id": existing.chapter_id,
                "generation_flags": existing.generation_flags,
            }
        citation_trace = {
            "source": "external_agent_result",
            "task_id": task.task_id,
            "result_id": result.result_id,
            "bid_id": task.bid_id,
            "context_package_id": task.context_package_id,
            "provider": result.provider,
            "citations": result.citations or [],
            "reviewed_result_hash": result.reviewed_result_hash,
        }
        draft = ExternalAgentDraft(
            tenant_id=self.tenant_id,
            task_id=task.task_id,
            result_id=result.result_id,
            bid_id=task.bid_id,
            context_package_id=task.context_package_id,
            chapter_id=chapter_id,
            content=result.normalized_content,
            proposed_sections=result.proposed_sections,
            citation_trace=json.dumps(citation_trace, ensure_ascii=False),
            generation_flags=[
                "AI_GENERATED",
                "EXTERNAL_AGENT_GENERATED",
                "HUMAN_REVIEW_REQUIRED",
            ],
            status="DRAFT",
            idempotency_key=f"import-draft-{task.task_id}-{result.result_id}",
            imported_by=self.auth_context.legacy_user_id,
        )
        self.db.add(draft)
        try:
            self.db.flush()
            self._write_audit(
                action="external_agent.result_imported_as_draft",
                entity_type="external_agent_draft",
                entity_id=draft.draft_id,
                detail=json.dumps({
                    "task_id": task.task_id,
                    "result_id": result.result_id,
                    "draft_id": draft.draft_id,
                    "bid_id": task.bid_id,
                    "chapter_id": chapter_id,
                    "generation_flags": draft.generation_flags,
                    "actor": self.auth_context.actor_username,
                    "correlation_id": self.auth_context.correlation_id,
                }, ensure_ascii=False),
            )
        except Exception:
            self.db.rollback()
            raise
        if commit:
            try:
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
        logger.info("RESULT_IMPORTED_AS_DRAFT", extra={
            "task_id": task_id,
            "result_id": result.result_id,
            "draft_id": draft.draft_id,
            "tenant_id": self.tenant_id,
            "imported_by": self.auth_context.actor_username,
        })
        return {
            "success": True,
            "task_id": task.task_id,
            "result_id": result.result_id,
            "draft_id": draft.draft_id,
            "status": "imported_as_draft",
            "message": "Result imported as draft",
            "chapter_id": chapter_id,
            "generation_flags": draft.generation_flags,
        }

    # --------------------------------------------------------------
    # Draft 读取（供验证持久化语义；服务层授权 bid.agent.read）
    # --------------------------------------------------------------

    def get_draft(self, draft_id: int) -> Dict[str, Any]:
        """按 ID 读取导入的 Draft（租户隔离，bid.agent.read 授权）。"""
        self._authorize("read")
        draft = self.db.query(ExternalAgentDraft).filter(
            ExternalAgentDraft.draft_id == draft_id,
            ExternalAgentDraft.tenant_id == self.tenant_id,
        ).first()
        if not draft:
            raise HTTPException(status_code=404, detail="Draft not found")
        return {
            "draft_id": draft.draft_id,
            "task_id": draft.task_id,
            "result_id": draft.result_id,
            "bid_id": draft.bid_id,
            "context_package_id": draft.context_package_id,
            "chapter_id": draft.chapter_id,
            "generation_flags": draft.generation_flags,
            "citation_trace": json.loads(draft.citation_trace) if draft.citation_trace else None,
            "status": draft.status,
            "imported_by": draft.imported_by,
            "imported_at": draft.imported_at.isoformat() if draft.imported_at else None,
        }


# ----------------------------------------------------------------------
# 路由层工厂：把已认证 User + 已校验租户解析为 AuthorizationContext。
# 身份解析只发生在路由层；Gateway 只消费显式上下文，不自行猜测身份。
# ----------------------------------------------------------------------

def build_authorization_context(db: Session, user: User,
                                tenant_id: int) -> AuthorizationContext:
    """从已认证 User 构造 AuthorizationContext（显式身份桥，绝不假设 ID 等同）。"""
    return AuthorizationContext(
        tenant_id=tenant_id,
        legacy_user_id=user.id,
        principal_id=principal_id(db, user.id, tenant_id),
        actor_username=user.username,
        legacy_role=user.role,
        correlation_id=f"gw-{uuid.uuid4().hex[:12]}",
    )
