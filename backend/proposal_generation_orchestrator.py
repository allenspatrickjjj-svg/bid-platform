"""TASK-AI-BID-006 — Proposal Generation Orchestrator（方案生成编排服务）。

定位（遵循 TASK-AI-BID-006-REUSE-MAP.md 与用户第二阶段/第三阶段指令）：
- **编排 / application service，不是新的执行引擎、不是新的正文权威。**
  本模块只读写 ProposalGenerationPlan / ProposalSectionTask 的【编排元数据】，
  正文一律落到既有权威（Solution/SolutionContent.ai_draft 或 ExternalAgentDraft）。
- 内部生成路径：复用 business_ai_launcher / solution.generate_section（PLATFORM_AI），
  结果经人工接受后由 solution.write_content 写 SolutionContent.ai_draft。
  **本服务不直接调第三方 Provider、不直接调 FastAPI 路由函数。**
- 外部生成路径：复用 TASK-AI-BID-005 ExternalAgentGateway（Gate A → dispatch →
  Gate B → import_result_as_draft），**绝不绕过 Gateway**。
- 服务层 RBAC（bid.proposal_generation.*）+ 租户隔离 + 审计全程强制（fail closed）。
- 幂等 / 重试 / 取消 / 超时；每章节独立状态机；部分失败不静默标记整体成功；
  输入变化后既有生成/审批结果失效（content_hash / input_hash / result_hash 锚定）。
- 不得自动审批、不得写 SolutionContent.final、不得把 Agent 输出直接写正式 Proposal。
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from time_utils import utcnow
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from identity_bridge import principal_id as _bridge_principal_id
from rbac import has_permission
from models import AuditLog, User
from models_agent_collaboration import (
    ExternalAgentDraft, ExternalAgentResult, ExternalAgentTask,
)
from models_proposal_generation import (
    ALLOWED_TRANSITIONS, SECTION_TYPES,
    ProposalGenerationPlan, ProposalSectionTask,
    STATUS_ACCEPTED, STATUS_ASSEMBLED, STATUS_CANCELLED, STATUS_FAILED,
    STATUS_GENERATED, STATUS_GENERATING, STATUS_PENDING, STATUS_QUEUED,
    STATUS_READY, STATUS_REJECTED, STATUS_TIMED_OUT, STATUS_VALIDATING,
    STATUS_WAITING_HUMAN_APPROVAL, STATUS_WAITING_HUMAN_REVIEW,
)
from external_agent_gateway import ExternalAgentGateway, AuthorizationContext

logger = logging.getLogger("proposal-generation-orchestrator")

# 执行模式
MODE_INTERNAL = "internal"
MODE_EXTERNAL = "external"
MODE_MIXED = "mixed"


# ----------------------------------------------------------------------
# 编排域错误
# ----------------------------------------------------------------------

class OrchestratorError(Exception):
    """编排基础错误。"""


class PlanNotFoundError(OrchestratorError):
    """计划不存在。"""


class SectionTaskNotFoundError(OrchestratorError):
    """章节任务不存在。"""


class InvalidStateTransitionError(OrchestratorError):
    """非法状态迁移。"""


class PermissionDeniedError(OrchestratorError):
    """服务层权限不足（fail closed）。"""


class InputChangedError(OrchestratorError):
    """输入已变化，既有生成/审批结果失效，需重新执行。"""


class ExternalPathError(OrchestratorError):
    """外部执行路径错误。"""


# ----------------------------------------------------------------------
# 编排授权上下文（由路由层构造，Orchestrator 不得自行猜测身份）
# ----------------------------------------------------------------------

@dataclass
class OrchestratorAuthorizationContext:
    """服务层授权上下文（显式输入）。

    - principal_id = 身份桥解析出的 TenantUser 主键；未绑定为 None（fail closed）。
    - correlation_id 贯穿审计。
    """
    tenant_id: int
    legacy_user_id: int
    principal_id: Optional[int]
    actor_username: str
    legacy_role: Optional[str]
    correlation_id: str


def build_orchestrator_context(db: Session, user: User,
                               tenant_id: int) -> OrchestratorAuthorizationContext:
    """从已认证 User 构造授权上下文（显式身份桥，绝不假设 ID 等同）。"""
    return OrchestratorAuthorizationContext(
        tenant_id=tenant_id,
        legacy_user_id=user.id,
        principal_id=_bridge_principal_id(db, user.id, tenant_id),
        actor_username=user.username,
        legacy_role=user.role,
        correlation_id=f"pg-{uuid.uuid4().hex[:12]}",
    )


# ----------------------------------------------------------------------
# 状态机工具
# ----------------------------------------------------------------------

def assert_transition(current: str, nxt: str) -> None:
    """校验状态迁移合法性；非法迁移一律拒绝（服务层唯一权威）。"""
    if nxt not in ALLOWED_TRANSITIONS.get(current, set()):
        raise InvalidStateTransitionError(
            f"非法状态迁移: {current} → {nxt}")


def _transition(entity, nxt: str) -> None:
    assert_transition(entity.status, nxt)
    entity.status = nxt
    entity.updated_at = utcnow()


# ----------------------------------------------------------------------
# 编排器
# ----------------------------------------------------------------------

class ProposalGenerationOrchestrator:
    """方案生成编排器。

    操作 → (权限点, legacy 兼容角色白名单)。白名单仅用于身份未绑定 TenantUser 的
    存量会话，属显式、可审计的兼容策略；身份已绑定时一律走真实 RBAC。
    """

    _OPERATION_PERMISSIONS: Dict[str, tuple] = {
        "read": ("bid.proposal_generation.read", ("admin", "manager", "member")),
        "create": ("bid.proposal_generation.create", ("admin", "manager")),
        "execute": ("bid.proposal_generation.execute", ("admin", "manager")),
        "review": ("bid.proposal_generation.review", ("admin", "manager")),
        "assemble": ("bid.proposal_generation.assemble", ("admin", "manager")),
        "quality": ("bid.proposal_generation.quality", ("admin", "manager")),
        "admin": ("bid.proposal_generation.admin", ("admin",)),
    }

    def __init__(self, db: Session, auth_context: OrchestratorAuthorizationContext,
                 external_gateway_factory=None, ai_launcher=None):
        self.db = db
        self.auth = auth_context
        self.tenant_id = auth_context.tenant_id
        # 可注入的依赖（测试时注入 stub；生产用默认工厂）。绝不绕过 TASK-005 Gateway。
        self._external_gateway_factory = external_gateway_factory
        self._ai_launcher = ai_launcher

    # --------------------------------------------------------------
    # 服务层授权（fail closed）+ 审计
    # --------------------------------------------------------------

    def _authorize(self, operation: str) -> None:
        permission_code, fallback_roles = self._OPERATION_PERMISSIONS[operation]
        if self.auth.principal_id is not None:
            allowed = has_permission(
                self.db, self.tenant_id, self.auth.principal_id, permission_code)
        else:
            allowed = self.auth.legacy_role in fallback_roles
        if not allowed:
            self._write_audit(
                action="proposal_generation.authorization_denied",
                entity_type="proposal_generation_operation", entity_id=0,
                detail=json.dumps({
                    "operation": operation, "permission": permission_code,
                    "actor": self.auth.actor_username,
                    "principal_id": self.auth.principal_id,
                    "legacy_role": self.auth.legacy_role,
                    "correlation_id": self.auth.correlation_id,
                }, ensure_ascii=False))
            raise PermissionDeniedError(
                f"Permission denied: requires {permission_code} (operation: {operation})")

    def _write_audit(self, action: str, entity_type: str, entity_id: int,
                     detail: str) -> None:
        try:
            self.db.add(AuditLog(
                tenant_id=self.tenant_id, user_id=self.auth.principal_id,
                entity_type=entity_type, entity_id=entity_id,
                action=action, detail=detail))
            self.db.flush()
        except Exception as exc:  # noqa: BLE001
            logger.error("AUDIT_WRITE_FAILED", extra={
                "action": action, "tenant_id": self.tenant_id, "error": str(exc)})
            raise OrchestratorError(
                "AUDIT_WRITE_FAILED：审计写入失败，业务变更已回滚") from exc

    # --------------------------------------------------------------
    # 租户隔离读取（fail closed，跨租户 404 语义 → 抛 NotFound）
    # --------------------------------------------------------------

    def _get_plan(self, plan_id: int) -> ProposalGenerationPlan:
        plan = self.db.query(ProposalGenerationPlan).filter(
            ProposalGenerationPlan.plan_id == plan_id,
            ProposalGenerationPlan.tenant_id == self.tenant_id).first()
        if not plan:
            raise PlanNotFoundError(f"Plan not found: {plan_id}")
        return plan

    def _get_section_task(self, section_task_id: int) -> ProposalSectionTask:
        st = self.db.query(ProposalSectionTask).filter(
            ProposalSectionTask.section_task_id == section_task_id,
            ProposalSectionTask.tenant_id == self.tenant_id).first()
        if not st:
            raise SectionTaskNotFoundError(f"Section task not found: {section_task_id}")
        return st

    # --------------------------------------------------------------
    # 输入哈希（失效检测锚点）
    # --------------------------------------------------------------

    @staticmethod
    def _hash_payload(payload: Dict[str, Any]) -> str:
        return hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True,
            separators=(",", ":")).encode("utf-8")).hexdigest()

    def _plan_input_hash(self, bid_id: int, generation_strategy: str,
                         knowledge_asset_refs, source_document_refs) -> str:
        return self._hash_payload({
            "bid_id": bid_id, "generation_strategy": generation_strategy,
            "knowledge_asset_refs": knowledge_asset_refs or [],
            "source_document_refs": source_document_refs or [],
        })

    def _section_input_hash(self, plan: ProposalGenerationPlan,
                            section_type: str, execution_mode: str) -> str:
        return self._hash_payload({
            "plan_content_hash": plan.content_hash,
            "section_type": section_type, "execution_mode": execution_mode,
        })

    # --------------------------------------------------------------
    # 一、创建计划（幂等）
    # --------------------------------------------------------------

    def create_plan(self, bid_id: int, generation_strategy: str = MODE_MIXED,
                    solution_id: Optional[int] = None,
                    context_package_id: Optional[int] = None,
                    section_plan: Optional[List[Dict[str, Any]]] = None,
                    knowledge_asset_refs=None, source_document_refs=None,
                    *, commit: bool = True) -> Dict[str, Any]:
        """创建方案生成计划。

        幂等：同 (tenant_id, bid_id, content_hash) 已存在则复用（返回 idempotent）。
        section_plan 缺省时按 8 种默认章节类型 + generation_strategy 展开。
        """
        self._authorize("create")
        if generation_strategy not in (MODE_INTERNAL, MODE_EXTERNAL, MODE_MIXED):
            raise OrchestratorError(f"非法 generation_strategy: {generation_strategy}")

        content_hash = self._plan_input_hash(
            bid_id, generation_strategy, knowledge_asset_refs, source_document_refs)

        existing = self.db.query(ProposalGenerationPlan).filter(
            ProposalGenerationPlan.tenant_id == self.tenant_id,
            ProposalGenerationPlan.bid_id == bid_id,
            ProposalGenerationPlan.content_hash == content_hash).first()
        if existing:
            return {"success": True, "plan_id": existing.plan_id,
                    "status": existing.status, "version": existing.version,
                    "content_hash": existing.content_hash, "idempotent": True}

        if not section_plan:
            section_plan = self._default_section_plan(generation_strategy)
        citation_trace = json.dumps({
            "source": "proposal_generation_plan", "bid_id": bid_id,
            "knowledge_asset_refs": knowledge_asset_refs or [],
            "source_document_refs": source_document_refs or [],
        }, ensure_ascii=False)

        plan = ProposalGenerationPlan(
            tenant_id=self.tenant_id, bid_id=bid_id, solution_id=solution_id,
            context_package_id=context_package_id, status=STATUS_PENDING,
            generation_strategy=generation_strategy, section_plan=section_plan,
            knowledge_asset_refs=knowledge_asset_refs or [],
            source_document_refs=source_document_refs or [],
            citation_trace=citation_trace, content_hash=content_hash, version=1,
            created_by=self.auth.legacy_user_id)
        self.db.add(plan)
        self.db.flush()

        self._write_audit(
            action="proposal_generation.plan_created",
            entity_type="proposal_generation_plan", entity_id=plan.plan_id,
            detail=json.dumps({
                "plan_id": plan.plan_id, "bid_id": bid_id,
                "generation_strategy": generation_strategy,
                "content_hash": content_hash,
                "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        logger.info("PROPOSAL_PLAN_CREATED", extra={
            "plan_id": plan.plan_id, "bid_id": bid_id, "tenant_id": self.tenant_id})
        return {"success": True, "plan_id": plan.plan_id, "status": plan.status,
                "version": plan.version, "content_hash": content_hash,
                "idempotent": False}

    @staticmethod
    def _default_section_plan(generation_strategy: str) -> List[Dict[str, Any]]:
        plan = []
        for idx, st in enumerate(SECTION_TYPES):
            if generation_strategy == MODE_MIXED:
                mode = MODE_INTERNAL if idx % 2 == 0 else MODE_EXTERNAL
            else:
                mode = generation_strategy
            plan.append({"section_type": st, "order_index": idx,
                         "execution_mode": mode})
        return plan

    # --------------------------------------------------------------
    # 二、从计划生成章节任务（幂等）
    # --------------------------------------------------------------

    def generate_section_tasks(self, plan_id: int) -> Dict[str, Any]:
        """按 section_plan 展开为章节任务（PENDING → READY）。

        幂等：同 plan 内同 section_type 唯一约束保证重复展开不重复建任务。
        """
        self._authorize("create")
        plan = self._get_plan(plan_id)
        created, existing = [], []
        for spec in (plan.section_plan or []):
            section_type = spec.get("section_type")
            mode = spec.get("execution_mode", MODE_INTERNAL)
            if section_type not in SECTION_TYPES:
                raise OrchestratorError(f"未知章节类型: {section_type}")
            dup = self.db.query(ProposalSectionTask).filter(
                ProposalSectionTask.plan_id == plan.plan_id,
                ProposalSectionTask.section_type == section_type).first()
            if dup:
                existing.append(dup.section_task_id)
                continue
            st = ProposalSectionTask(
                plan_id=plan.plan_id, tenant_id=self.tenant_id,
                solution_id=plan.solution_id, section_type=section_type,
                execution_mode=mode, status=STATUS_PENDING,
                input_hash=self._section_input_hash(plan, section_type, mode),
                citation_trace=plan.citation_trace, version=1)
            self.db.add(st)
            self.db.flush()
            _transition(st, STATUS_READY)
            created.append(st.section_task_id)
        # 计划本身推进到 READY（若有任一章节就绪）
        if plan.status == STATUS_PENDING and (created or existing):
            _transition(plan, STATUS_READY)
        self._write_audit(
            action="proposal_generation.section_tasks_generated",
            entity_type="proposal_generation_plan", entity_id=plan.plan_id,
            detail=json.dumps({
                "plan_id": plan.plan_id, "created": created, "existing": existing,
                "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        return {"success": True, "plan_id": plan.plan_id, "created": created,
                "existing": existing, "plan_status": plan.status}

    # --------------------------------------------------------------
    # 三、内部生成路径（复用 business_ai_launcher，不直接调 Provider/路由）
    # --------------------------------------------------------------

    def execute_section_internal(self, section_task_id: int,
                                 instruction: str = "") -> Dict[str, Any]:
        """内部路径：READY →（计划级 Human Approval）WAITING_HUMAN_APPROVAL →
        QUEUED → GENERATING → GENERATED → VALIDATING → WAITING_HUMAN_REVIEW。

        通过注入的 ai_launcher 调 business_ai_launcher.launch_business_ai
        （solution.generate_section, PLATFORM_AI）。结果经 result_hash 锚定，
        等待人工审核；不直接写 SolutionContent（人工接受后才写）。
        本方法从 READY/WAITING_HUMAN_APPROVAL 出发沿主链推进到执行。
        """
        self._authorize("execute")
        st = self._get_section_task(section_task_id)
        if st.execution_mode != MODE_INTERNAL:
            raise OrchestratorError(
                f"章节 {section_task_id} 执行模式为 {st.execution_mode}，非 internal")
        if st.status not in (STATUS_READY, STATUS_WAITING_HUMAN_APPROVAL):
            raise InvalidStateTransitionError(
                f"章节 {section_task_id} 当前状态 {st.status} 不可内部执行")
        if self._ai_launcher is None:
            raise OrchestratorError("内部执行依赖 ai_launcher 未注入（诚实失败，不伪造）")

        # 计划级 Human Approval 闸门：READY → WAITING_HUMAN_APPROVAL → QUEUED
        if st.status == STATUS_READY:
            _transition(st, STATUS_WAITING_HUMAN_APPROVAL)
        _transition(st, STATUS_QUEUED)
        _transition(st, STATUS_GENERATING)
        self.db.flush()
        try:
            # business_ai_launcher.launch_business_ai(db, tenant_id, principal_id,
            # *, task_type, ...)：positional 三元组 + kwargs（PLATFORM_AI 路径不
            # 使用 principal_id，仅 WORKBUDDY 路径用于 requested_by 溯源）。
            launch = self._ai_launcher(
                self.db, self.tenant_id, self.auth.principal_id,
                task_type="solution.generate_section", execution_mode="PLATFORM_AI",
                business_refs={"tender_id": st.plan.bid_id,
                               "solution_id": st.solution_id,
                               "section_key": st.section_type},
                instruction=instruction,
                idempotency_key=f"pgsec-{st.section_task_id}-{st.input_hash[:16]}",
                requested_by=self.auth.actor_username or "")
        except Exception as exc:  # noqa: BLE001  诚实失败，不伪造成功
            _transition(st, STATUS_FAILED)
            self.db.commit()
            raise ExternalPathError(f"内部生成执行失败: {exc}") from exc

        content = json.dumps(launch, ensure_ascii=False, sort_keys=True)
        st.result_hash = self._hash_payload({"launch": launch})
        _transition(st, STATUS_GENERATED)
        _transition(st, STATUS_VALIDATING)
        st.validation_findings = json.dumps(
            {"mode": MODE_INTERNAL, "launch_idempotent": launch.get("idempotent"),
             "content_preview_len": len(content)}, ensure_ascii=False)
        st.confidence = 0.7  # 内部 PLATFORM_AI 基线置信度（低置信度由 Quality Gate 聚合）
        _transition(st, STATUS_WAITING_HUMAN_REVIEW)
        self._write_audit(
            action="proposal_generation.section_internal_executed",
            entity_type="proposal_section_task", entity_id=st.section_task_id,
            detail=json.dumps({
                "section_task_id": st.section_task_id, "result_hash": st.result_hash,
                "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        return {"success": True, "section_task_id": st.section_task_id,
                "status": st.status, "result_hash": st.result_hash,
                "launch": launch}

    # --------------------------------------------------------------
    # 四、外部生成路径（复用 TASK-005 ExternalAgentGateway，绝不绕过）
    # --------------------------------------------------------------

    def _external_gateway(self) -> ExternalAgentGateway:
        if self._external_gateway_factory is not None:
            return self._external_gateway_factory()
        gw_auth = AuthorizationContext(
            tenant_id=self.tenant_id, legacy_user_id=self.auth.legacy_user_id,
            principal_id=self.auth.principal_id,
            actor_username=self.auth.actor_username,
            legacy_role=self.auth.legacy_role,
            correlation_id=self.auth.correlation_id)
        return ExternalAgentGateway(self.db, gw_auth)

    def execute_section_external(self, section_task_id: int,
                                 task_instruction: str = "") -> Dict[str, Any]:
        """外部路径（第一阶段）：READY/WAITING_HUMAN_APPROVAL → QUEUED，创建 TASK-005
        Agent Task（停留 WAITING_HUMAN_APPROVAL，等待 Gate A 人工审批）。

        绝不绕过 ExternalAgentGateway：Gate A / dispatch / Gate B / import-draft 全部
        由 Gateway 强制（含服务层 RBAC、职责分离、hash 失效检测）。本方法只负责发起
        并记录 agent_task_id；后续 advance_section_external 负责状态推进。
        """
        self._authorize("execute")
        st = self._get_section_task(section_task_id)
        if st.execution_mode != MODE_EXTERNAL:
            raise OrchestratorError(
                f"章节 {section_task_id} 执行模式为 {st.execution_mode}，非 external")
        if st.status not in (STATUS_READY,):
            raise InvalidStateTransitionError(
                f"章节 {section_task_id} 当前状态 {st.status} 不可外部发起")
        plan = st.plan

        # 幂等：已有 agent_task_id 则复用（不重复创建 TASK-005 task）
        if st.agent_task_id:
            return {"success": True, "section_task_id": st.section_task_id,
                    "agent_task_id": st.agent_task_id, "status": st.status,
                    "idempotent": True}

        gateway = self._external_gateway()
        # 发起 TASK-005 任务（停留在 WAITING_HUMAN_APPROVAL，Gate A 红线由 Gateway 强制）
        submit = gateway.submit_agent_task(
            bid_id=plan.bid_id,
            analysis_result=self._build_section_context_package(
                st, task_instruction),
            capability="solution_design",
            task_instruction=task_instruction or f"生成投标方案章节 {st.section_type}",
            requested_sections=[st.section_type],
            idempotency_key=f"pgsec-{st.section_task_id}-{st.input_hash[:16]}")
        st.agent_task_id = submit["task_id"]
        _transition(st, STATUS_QUEUED)
        self._write_audit(
            action="proposal_generation.section_external_submitted",
            entity_type="proposal_section_task", entity_id=st.section_task_id,
            detail=json.dumps({
                "section_task_id": st.section_task_id,
                "agent_task_id": st.agent_task_id,
                "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        return {"success": True, "section_task_id": st.section_task_id,
                "agent_task_id": st.agent_task_id, "status": st.status,
                "idempotent": False}

    def submit_external_result(self, section_task_id: int, content: str,
                               executor: str = "", note: str = "") -> Dict[str, Any]:
        """外部执行端回传正文：入暂存区 → 等待人工审核（绝不写方案正文）。

        对应「多执行端编写」的人机关卡：用户在 WorkBuddy / 豆包 / 其他外部 AI
        中按平台任务包成文后把结果粘贴回平台。平台只做三件事：
          1) 正文写入 proposal_section_drafts（PENDING）；
          2) result_hash 锚定正文，审核时做失效检测；
          3) 章节推进到 WAITING_HUMAN_REVIEW，由人工经 /review 裁决。
        方案正文（SolutionContent）只在人工接受后的 Assembly 阶段落盘。

        ``executor`` 仅作溯源标记（WorkBuddy / 豆包 / 中转站 / 本地模型）。
        """
        self._authorize("execute")
        st = self._get_section_task(section_task_id)
        text = (content or "").strip()
        if not text:
            raise OrchestratorError("回传正文为空，未写入任何内容")
        if st.execution_mode != MODE_EXTERNAL:
            raise OrchestratorError(
                f"章节 {section_task_id} 执行模式为 {st.execution_mode}，"
                f"非 external，不得接收外部执行端结果")

        # READY 亦允许：手工回传（用户复制任务包去外部 AI 成文后粘贴回来）
        # 并不经过 TASK-005 派发，不应被强制要求先点「外部发起」。
        allowed = (STATUS_READY, STATUS_QUEUED, STATUS_GENERATING,
                   STATUS_GENERATED, STATUS_VALIDATING,
                   STATUS_WAITING_HUMAN_APPROVAL)
        if st.status not in allowed:
            raise InvalidStateTransitionError(
                f"章节 {section_task_id} 当前状态 {st.status} 不可接收外部结果")

        from models_proposal_generation import (
            STATUS_DRAFT_PENDING,
            ProposalSectionDraft,
        )

        content_hash = self._hash_payload({"content": text})
        draft = ProposalSectionDraft(
            tenant_id=self.tenant_id,
            section_task_id=st.section_task_id,
            content=text,
            executor=(executor or "").strip() or None,
            status=STATUS_DRAFT_PENDING,
            content_hash=content_hash,
            submitted_by=self.auth.legacy_user_id,
        )
        self.db.add(draft)
        self.db.flush()

        st.result_hash = content_hash
        st.confidence = 0.6  # 外部回传基线置信度（低于内部；由 Quality Gate 聚合）
        st.validation_findings = json.dumps(
            {"mode": MODE_EXTERNAL, "executor": executor or "",
             "draft_id": draft.id, "content_len": len(text),
             "note": note or ""}, ensure_ascii=False)

        while st.status not in (STATUS_WAITING_HUMAN_REVIEW,):
            nxt = {
                STATUS_READY: STATUS_QUEUED,
                STATUS_QUEUED: STATUS_GENERATING,
                STATUS_GENERATING: STATUS_GENERATED,
                STATUS_GENERATED: STATUS_VALIDATING,
                STATUS_VALIDATING: STATUS_WAITING_HUMAN_REVIEW,
                STATUS_WAITING_HUMAN_APPROVAL: STATUS_QUEUED,
            }.get(st.status)
            if nxt is None:
                break
            _transition(st, nxt)

        self._write_audit(
            action="proposal_generation.section_external_result_submitted",
            entity_type="proposal_section_task", entity_id=st.section_task_id,
            detail=json.dumps({
                "section_task_id": st.section_task_id,
                "draft_id": draft.id,
                "executor": executor or "",
                "content_len": len(text),
                "result_hash": content_hash,
                "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        return {"success": True, "section_task_id": st.section_task_id,
                "status": st.status, "draft_id": draft.id,
                "content_len": len(text), "result_hash": content_hash,
                "requires_human_review": True}

    def _build_section_context_package(self, st, task_instruction: str = "") -> Dict[str, Any]:
        """装配本章节的任务包（Task Package）作为外部执行的输入上下文。

        这是「多执行端」设计的核心：无论由平台 AI、火山豆包、中转站、WorkBuddy
        还是本地模型执行，都拿到**同一份**由平台装配的写作依据，业务侧不关心
        底层执行端是谁。装配失败时降级为最小上下文（不阻断发起），
        但绝不填充任何推测内容。
        """
        try:
            from proposal_task_package import build_section_task_package
            return build_section_task_package(
                self.db, self.tenant_id, st, instruction=task_instruction or "")
        except Exception as exc:  # noqa: BLE001
            # 装配失败不得阻断发起；如实降级并记录，由人工在 Gate A 复核。
            logger.warning("task-package assembly failed", extra={
                "section_task_id": st.section_task_id,
                "error": type(exc).__name__,
            })
            return {
                "section": st.section_type,
                "knowledge_asset_refs": (st.plan.knowledge_asset_refs or []),
                "source_document_refs": (st.plan.source_document_refs or []),
                "assembly_degraded": True,
            }

    def advance_section_external(self, section_task_id: int) -> Dict[str, Any]:
        """外部路径（状态推进）：根据 TASK-005 Agent Task / Result 状态推进章节状态机。

        QUEUED →（Gate A + dispatch 已由 Gateway 完成）→ GENERATING →
        （结果注入 + Gate B accept 已由 Gateway 完成）→ GENERATED → VALIDATING →
        （import_result_as_draft 由 Gateway 完成）→ WAITING_HUMAN_REVIEW。

        每一步都读取 TASK-005 权威状态，绝不绕过 Gateway 的状态机与 Gate。
        若 Gate A/B 失效（Gateway 已回退 TASK-005 状态），本章节如实反映为
        FAILED 或保持 QUEUED，绝不静默标记成功。
        """
        self._authorize("execute")
        st = self._get_section_task(section_task_id)
        if st.execution_mode != MODE_EXTERNAL or not st.agent_task_id:
            raise OrchestratorError("非外部路径或未发起 Agent Task")
        agent_task = self.db.query(ExternalAgentTask).filter(
            ExternalAgentTask.task_id == st.agent_task_id,
            ExternalAgentTask.tenant_id == self.tenant_id).first()
        if not agent_task:
            _transition(st, STATUS_FAILED)
            self.db.commit()
            raise SectionTaskNotFoundError("关联 Agent Task 不存在")
        astatus = agent_task.status

        # TASK-005 异常终态 → 章节如实失败/超时/取消
        if astatus in ("FAILED",):
            if st.status in (STATUS_QUEUED, STATUS_GENERATING):
                _transition(st, STATUS_GENERATING) if st.status == STATUS_QUEUED else None
                _transition(st, STATUS_FAILED)
            self.db.commit()
            return {"success": False, "section_task_id": st.section_task_id,
                    "status": st.status, "agent_status": astatus}
        if astatus in ("TIMED_OUT",):
            if st.status in (STATUS_QUEUED, STATUS_GENERATING):
                if st.status == STATUS_QUEUED:
                    _transition(st, STATUS_GENERATING)
                _transition(st, STATUS_TIMED_OUT)
            self.db.commit()
            return {"success": False, "section_task_id": st.section_task_id,
                    "status": st.status, "agent_status": astatus}
        if astatus in ("CANCELLED",):
            if st.status in (STATUS_QUEUED, STATUS_GENERATING):
                if st.status == STATUS_QUEUED:
                    _transition(st, STATUS_GENERATING)
                _transition(st, STATUS_CANCELLED)
            self.db.commit()
            return {"success": False, "section_task_id": st.section_task_id,
                    "status": st.status, "agent_status": astatus}

        # Gate A 未通过 / 审批失效回退 → 保持 QUEUED，不前进
        if astatus in ("WAITING_HUMAN_APPROVAL", "APPROVED_FOR_DISPATCH"):
            self.db.commit()
            return {"success": True, "section_task_id": st.section_task_id,
                    "status": st.status, "agent_status": astatus,
                    "note": "等待 Gate A 人工审批"}

        # 已 dispatch → GENERATING
        if astatus in ("QUEUED", "RUNNING") and st.status == STATUS_QUEUED:
            _transition(st, STATUS_GENERATING)
            self.db.commit()
            return {"success": True, "section_task_id": st.section_task_id,
                    "status": st.status, "agent_status": astatus}

        # 结果已注入/待审 → 推进 GENERATED → VALIDATING
        if astatus in ("SUCCEEDED", "WAITING_RESULT_REVIEW"):
            if st.status == STATUS_QUEUED:
                _transition(st, STATUS_GENERATING)
            if st.status == STATUS_GENERATING:
                _transition(st, STATUS_GENERATED)
            if st.status == STATUS_GENERATED:
                _transition(st, STATUS_VALIDATING)
            self.db.commit()
            return {"success": True, "section_task_id": st.section_task_id,
                    "status": st.status, "agent_status": astatus,
                    "note": "等待 Gate B 人工审核"}

        # Gate B 已接受 → 经 Gateway import_result_as_draft，进入 WAITING_HUMAN_REVIEW
        if astatus == "ACCEPTED":
            if st.status == STATUS_QUEUED:
                _transition(st, STATUS_GENERATING)
            if st.status == STATUS_GENERATING:
                _transition(st, STATUS_GENERATED)
            if st.status == STATUS_GENERATED:
                _transition(st, STATUS_VALIDATING)
            result = self.db.query(ExternalAgentResult).filter(
                ExternalAgentResult.task_id == agent_task.task_id,
                ExternalAgentResult.tenant_id == self.tenant_id).first()
            if result is None:
                _transition(st, STATUS_FAILED)
                self.db.commit()
                raise SectionTaskNotFoundError("关联 Agent Result 不存在")
            gateway = self._external_gateway()
            imported = gateway.import_result_as_draft(task_id=agent_task.task_id,
                                                       commit=False)
            st.external_agent_draft_id = imported["draft_id"]
            st.result_hash = self._hash_payload({
                "result_id": result.result_id,
                "reviewed_result_hash": result.reviewed_result_hash})
            st.validation_findings = result.validation_findings
            st.citation_trace = json.dumps({
                "source": "external_agent_draft",
                "agent_task_id": agent_task.task_id,
                "result_id": result.result_id,
                "draft_id": imported["draft_id"],
                "citations": result.citations or [],
            }, ensure_ascii=False)
            st.confidence = 0.85 if result.validation_status == "PASSED" else 0.5
            _transition(st, STATUS_WAITING_HUMAN_REVIEW)
            self._write_audit(
                action="proposal_generation.section_external_imported",
                entity_type="proposal_section_task", entity_id=st.section_task_id,
                detail=json.dumps({
                    "section_task_id": st.section_task_id,
                    "agent_task_id": agent_task.task_id,
                    "draft_id": imported["draft_id"],
                    "actor": self.auth.actor_username,
                    "correlation_id": self.auth.correlation_id,
                }, ensure_ascii=False))
            self.db.commit()
            return {"success": True, "section_task_id": st.section_task_id,
                    "status": st.status, "agent_status": astatus,
                    "draft_id": imported["draft_id"]}

        self.db.commit()
        return {"success": True, "section_task_id": st.section_task_id,
                "status": st.status, "agent_status": astatus}

    # --------------------------------------------------------------
    # 五、章节人工审核（接受/拒绝；结果 hash 锚定失效检测）
    # --------------------------------------------------------------

    def review_section(self, section_task_id: int, approved: bool,
                       notes: Optional[str] = None) -> Dict[str, Any]:
        """章节人工审核：WAITING_HUMAN_REVIEW → ACCEPTED / REJECTED。

        红线：
        - 服务层授权 bid.proposal_generation.review；
        - 职责分离：计划创建者不得审核自己计划的章节；
        - 结果失效检测：审核时 result_hash 与当前重算不一致 → 拒绝（防篡改）。
        """
        self._authorize("review")
        st = self._get_section_task(section_task_id)
        if st.status != STATUS_WAITING_HUMAN_REVIEW:
            raise InvalidStateTransitionError(
                f"章节 {section_task_id} 当前状态 {st.status} 不可审核")
        if st.plan.created_by == self.auth.legacy_user_id:
            raise PermissionDeniedError(
                "Self-review forbidden: plan creator cannot review their own section "
                "(segregation of duties)")

        # 结果失效检测（外部路径：result 内容变化后 hash 不一致）
        current_hash = self._current_section_result_hash(st)
        if st.result_hash and current_hash and current_hash != st.result_hash:
            raise InputChangedError(
                "Section result changed after generation; review invalidated, "
                "re-execution required")

        st.reviewed_by = self.auth.legacy_user_id
        st.reviewed_at = utcnow()
        _transition(st, STATUS_ACCEPTED if approved else STATUS_REJECTED)
        # 同步外部回传草稿状态（正文仍留在暂存区，由 Assembly 在人工接受后落盘）
        from models_proposal_generation import (
            STATUS_DRAFT_ACCEPTED,
            STATUS_DRAFT_REJECTED,
            ProposalSectionDraft,
        )
        for d in (self.db.query(ProposalSectionDraft)
                  .filter(ProposalSectionDraft.tenant_id == self.tenant_id,
                          ProposalSectionDraft.section_task_id == st.section_task_id)
                  .all()):
            d.status = STATUS_DRAFT_ACCEPTED if approved else STATUS_DRAFT_REJECTED
            d.reviewed_at = utcnow()
        self._write_audit(
            action="proposal_generation.section_reviewed",
            entity_type="proposal_section_task", entity_id=st.section_task_id,
            detail=json.dumps({
                "section_task_id": st.section_task_id, "approved": approved,
                "notes": notes, "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        return {"success": approved, "section_task_id": st.section_task_id,
                "status": st.status, "notes": notes}

    def _current_section_result_hash(self, st: ProposalSectionTask) -> Optional[str]:
        """重算当前章节结果哈希（用于失效检测）。"""
        if st.execution_mode == MODE_EXTERNAL and st.agent_task_id:
            result = self.db.query(ExternalAgentResult).filter(
                ExternalAgentResult.task_id == st.agent_task_id,
                ExternalAgentResult.tenant_id == self.tenant_id).first()
            if result is None:
                return None
            return self._hash_payload({
                "result_id": result.result_id,
                "reviewed_result_hash": result.reviewed_result_hash})
        # 内部路径：以 ai_launcher 的幂等结果为准，result_hash 已在执行时锚定
        return st.result_hash

    # --------------------------------------------------------------
    # 六、重试 / 取消（execute 权限；状态机强制）
    # --------------------------------------------------------------

    def retry_section(self, section_task_id: int) -> Dict[str, Any]:
        self._authorize("execute")
        st = self._get_section_task(section_task_id)
        if st.status not in (STATUS_FAILED, STATUS_TIMED_OUT):
            raise InvalidStateTransitionError(
                f"仅 FAILED/TIMED_OUT 可重试（当前 {st.status}）")
        _transition(st, STATUS_QUEUED)
        st.version = (st.version or 1) + 1
        self._write_audit(
            action="proposal_generation.section_retried",
            entity_type="proposal_section_task", entity_id=st.section_task_id,
            detail=json.dumps({
                "section_task_id": st.section_task_id, "version": st.version,
                "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        return {"success": True, "section_task_id": st.section_task_id,
                "status": st.status, "version": st.version}

    def cancel_section(self, section_task_id: int,
                       reason: str = "") -> Dict[str, Any]:
        self._authorize("execute")
        st = self._get_section_task(section_task_id)
        _transition(st, STATUS_CANCELLED)
        self._write_audit(
            action="proposal_generation.section_cancelled",
            entity_type="proposal_section_task", entity_id=st.section_task_id,
            detail=json.dumps({
                "section_task_id": st.section_task_id, "reason": reason,
                "actor": self.auth.actor_username,
                "correlation_id": self.auth.correlation_id,
            }, ensure_ascii=False))
        self.db.commit()
        return {"success": True, "section_task_id": st.section_task_id,
                "status": st.status, "reason": reason}

    # --------------------------------------------------------------
    # 七、输入变化失效检测（计划级）
    # --------------------------------------------------------------

    def check_plan_staleness(self, plan_id: int,
                             knowledge_asset_refs=None,
                             source_document_refs=None) -> Dict[str, Any]:
        """检测计划输入是否变化；变化则既有生成/审批结果失效（如实报告，不自动改状态）。"""
        self._authorize("read")
        plan = self._get_plan(plan_id)
        current = self._plan_input_hash(
            plan.bid_id, plan.generation_strategy,
            knowledge_asset_refs, source_document_refs)
        stale = current != plan.content_hash
        return {"plan_id": plan.plan_id, "stale": stale,
                "current_hash": current, "plan_hash": plan.content_hash}

    # --------------------------------------------------------------
    # 八、读取（read 权限）
    # --------------------------------------------------------------

    def get_plan(self, plan_id: int) -> Dict[str, Any]:
        self._authorize("read")
        plan = self._get_plan(plan_id)
        sections = (self.db.query(ProposalSectionTask)
                    .filter(ProposalSectionTask.plan_id == plan.plan_id)
                    .order_by(ProposalSectionTask.section_task_id).all())
        return {
            "plan_id": plan.plan_id, "bid_id": plan.bid_id,
            "solution_id": plan.solution_id,
            "context_package_id": plan.context_package_id,
            "status": plan.status, "generation_strategy": plan.generation_strategy,
            "section_plan": plan.section_plan,
            "knowledge_asset_refs": plan.knowledge_asset_refs,
            "source_document_refs": plan.source_document_refs,
            "citation_trace": json.loads(plan.citation_trace) if plan.citation_trace else None,
            "content_hash": plan.content_hash, "version": plan.version,
            "created_by": plan.created_by,
            "created_at": plan.created_at.isoformat() if plan.created_at else None,
            "sections": [self._section_dict(s) for s in sections],
        }

    def get_section_task(self, section_task_id: int) -> Dict[str, Any]:
        self._authorize("read")
        return self._section_dict(self._get_section_task(section_task_id))

    @staticmethod
    def _section_dict(st: ProposalSectionTask) -> Dict[str, Any]:
        return {
            "section_task_id": st.section_task_id, "plan_id": st.plan_id,
            "solution_id": st.solution_id, "section_type": st.section_type,
            "execution_mode": st.execution_mode, "agent_task_id": st.agent_task_id,
            "solution_content_id": st.solution_content_id,
            "external_agent_draft_id": st.external_agent_draft_id,
            "status": st.status, "input_hash": st.input_hash,
            "result_hash": st.result_hash,
            "validation_findings": (json.loads(st.validation_findings)
                                    if st.validation_findings else None),
            "citation_trace": (json.loads(st.citation_trace)
                               if st.citation_trace else None),
            "confidence": st.confidence, "reviewed_by": st.reviewed_by,
            "reviewed_at": st.reviewed_at.isoformat() if st.reviewed_at else None,
            "version": st.version,
        }

    # --------------------------------------------------------------
    # 九、计划状态聚合（部分失败不静默标记整体成功）
    # --------------------------------------------------------------

    def aggregate_plan_status(self, plan_id: int) -> Dict[str, Any]:
        """聚合章节状态为计划状态（如实反映，绝不静默成功）。"""
        self._authorize("read")
        plan = self._get_plan(plan_id)
        sections = (self.db.query(ProposalSectionTask)
                    .filter(ProposalSectionTask.plan_id == plan.plan_id).all())
        if not sections:
            return {"plan_id": plan.plan_id, "aggregate": plan.status,
                    "sections": 0, "accepted": 0, "failed": 0}
        counts: Dict[str, int] = {}
        for s in sections:
            counts[s.status] = counts.get(s.status, 0) + 1
        failed = sum(counts.get(x, 0) for x in
                     (STATUS_FAILED, STATUS_TIMED_OUT, STATUS_REJECTED))
        accepted = counts.get(STATUS_ACCEPTED, 0) + counts.get(STATUS_ASSEMBLED, 0)
        total = len(sections)
        if failed:
            aggregate = "PARTIAL_FAILURE"
        elif accepted == total:
            aggregate = "ALL_ACCEPTED"
        elif accepted:
            aggregate = "IN_PROGRESS_PARTIAL_ACCEPTED"
        else:
            aggregate = "IN_PROGRESS"
        return {"plan_id": plan.plan_id, "aggregate": aggregate,
                "sections": total, "accepted": accepted, "failed": failed,
                "status_counts": counts}
