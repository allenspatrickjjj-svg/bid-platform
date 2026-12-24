"""Agent Audit Center (Phase C5-4) - Append-only audit logging.

Responsible for:
- Recording all Agent actions
- Policy decision audit trail
- Tool selection history
- Human approval/rejection records
- Execution outcome tracking

Security Constraints:
- Append-only: No modification or deletion of audit records
- Immutable audit log for compliance
- Full traceability for governance
- Tenant isolation enforced
- No security or data exposed

REPAIR-47A-32（持久化）：
本模块此前把审计事件只 append 到实例内存列表 ``_pending_records``，而
``AgentAuditCenter`` 在 ``agent_governance/api.py`` 的每个请求里新建一次 ——
记录随请求结束即丢弃，「审计中心」实际上没有留下任何可追溯证据。

现在统一复用**执行域已有的审计存储与写入机制**
（``ai_execution_events`` 表 + ``ExecutionPersistenceService.persist_audit_event``）：
- 写入：``db.add`` → ``flush`` →（按 ``commit`` 参数）``commit``；
- 完整性：每条事件带 ``integrity_hash``（sha256），``verify_append_only`` 逐行复算；
- 脱敏：沿用 ``_sanitize_metadata``（剔除 api_key/secret/password/credential 键）；
- 租户：``tenant_id`` 为表列且所有查询强制过滤；
- 失败：不吞异常 —— ``commit=True`` 时 rollback 后重新抛出，``commit=False`` 时
  直接抛出（事务归调用方所有，不回滚调用方的其它待提交改动）。

不新建表、不新增迁移：``AIExecutionEvent`` 已是 append-only、带租户列与
唯一 ``event_id`` 的执行审计表，语义与本模块一致。
"""

from __future__ import annotations

import json
import logging
from typing import Dict, List, Optional, Any
from time_utils import utcnow
from enum import Enum
from uuid import uuid4

logger = logging.getLogger("agent_governance.audit_center")

#: 非执行域事件的 scope 前缀。
#: ``AIExecutionEvent.execution_id`` 非空，而 ``record_event`` 允许不传
#: ``execution_id``（如 AGENT_CREATED / POLICY_UPDATED 这类 agent 生命周期事件）。
#: 这类事件以 ``agent:<agent_id>`` 作为 scope，并在 details 中标记
#: ``execution_scoped=False``，避免与真实执行 ID 混淆。
_AGENT_SCOPE_PREFIX = "agent:"


class AuditEventType(str, Enum):
    """Types of audit events to track."""
    AGENT_CREATED = "AGENT_CREATED"
    AGENT_STATE_CHANGE = "AGENT_STATE_CHANGE"
    POLICY_UPDATED = "POLICY_UPDATED"
    POLICY_VALIDATION_PASSED = "POLICY_VALIDATION_PASSED"
    POLICY_VALIDATION_FAILED = "POLICY_VALIDATION_FAILED"
    EXECUTION_STARTED = "EXECUTION_STARTED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    TOOL_SELECTED = "TOOL_SELECTED"
    TOOL_EXECUTED = "TOOL_EXECUTED"
    HUMAN_APPROVAL = "HUMAN_APPROVAL"
    HUMAN_REJECTION = "HUMAN_REJECTION"
    RETRY_ATTEMPT = "RETRY_ATTEMPT"


class AuditRecord:
    """Single audit record with all event details.
    
    Attributes:
        audit_id: Unique audit record ID
        timestamp: Event timestamp
        tenant_id: Tenant isolation
        agent_id: Agent identifier
        execution_id: Associated execution (if any)
        event_type: Type of audit event
        details: Event-specific details
        actor: User or system that performed action
        is_append_only: Always True - audit records cannot be modified
    """
    
    def __init__(
        self,
        tenant_id: int,
        agent_id: str,
        event_type: AuditEventType,
        details: Dict[str, Any],
        execution_id: Optional[str] = None,
        actor: Optional[str] = None,
    ):
        self.audit_id = str(uuid4())
        self.timestamp = utcnow().isoformat()
        self.tenant_id = tenant_id
        self.agent_id = agent_id
        self.execution_id = execution_id
        self.event_type = event_type
        self.details = details
        self.actor = actor
        self.is_append_only = True  # All audit records are append-only


def _persist_event(db, payload: Dict[str, Any]) -> str:
    """复用执行域审计写入器：脱敏 + 完整性哈希 + ``flush``。

    延迟导入：``ai.execution_persistence`` 会牵入 ``ai`` 包与 ``models``，
    放在模块顶层会把 agent_governance 的导入顺序耦合进 AI 子系统。
    """
    from ai.execution_persistence import ExecutionPersistenceService

    return ExecutionPersistenceService(db).persist_audit_event(payload)


def _coerce_event_type(value: str):
    """回读时尽量还原枚举；未知类型保留原字符串（不静默丢弃）。"""
    try:
        return AuditEventType(value)
    except ValueError:
        return value


def _record_from_row(row) -> AuditRecord:
    """把 ``AIExecutionEvent`` 行还原成 ``AuditRecord``。

    必须保留原始 ``event_id`` / ``timestamp``：审计记录的可追溯性依赖它们，
    重新生成 UUID 会让同一条事件在两次读取间「换身份」。
    """
    stored = json.loads(row.details_json or "{}")
    inner = stored.get("details")
    record = AuditRecord(
        tenant_id=row.tenant_id,
        agent_id=str(stored.get("agent_id") or ""),
        event_type=_coerce_event_type(row.event_type),
        details=inner if isinstance(inner, dict) else {},
        execution_id=(None if stored.get("execution_scoped") is False
                      else row.execution_id),
        actor=row.actor,
    )
    record.audit_id = row.event_id
    record.timestamp = row.timestamp
    return record


class AgentAuditCenter:
    """Agent Audit Center - append-only audit logging and compliance.
    
    Features:
    - Append-only audit log (no modification, no deletion)
    - All events tracked: agent actions, policy decisions, tool usage, human approvals
    - Tenant Isolation enforced for all queries
    - Full traceability for compliance and debugging
    
    Security Constraints:
    - Append-only: records can only be added, never changed
    - No deletion: audit history preserved for compliance
    - Tenant isolation: cannot query other tenant's audit data
    - No sensitive data: secrets not stored in audit
    - Full audit trail for all security decisions
    """
    
    def __init__(self, db, tenant_id: int):
        """Initialize Audit Center.

        Args:
            db: Database session（读写：审计事件落库；查询强制按 tenant_id 过滤）
            tenant_id: Current tenant ID for isolation
        """
        self._db = db
        self._tenant_id = tenant_id

    def _tenant_rows(self):
        """本租户的审计事件查询基座 —— 所有读路径都必须经过它。"""
        from models import AIExecutionEvent

        return (self._db.query(AIExecutionEvent)
                .filter(AIExecutionEvent.tenant_id == int(self._tenant_id)))

    def record_event(
        self,
        agent_id: str,
        event_type: AuditEventType,
        details: Dict[str, Any],
        execution_id: Optional[str] = None,
        actor: Optional[str] = None,
        commit: bool = True,
    ) -> AuditRecord:
        """Record a new audit event - append-only operation.

        This is the ONLY way to add audit records - they cannot be modified.

        Args:
            agent_id: Agent identifier
            event_type: Type of audit event
            details: Event-specific metadata
            execution_id: Optional associated execution ID
            actor: User/system performing the action
            commit: ``True``（默认）立即提交，审计行独立持久化；
                ``False`` 只 ``flush``，与调用方其它改动同一事务，
                提交/回滚由调用方负责。

        Returns:
            Created AuditRecord (already persisted)

        Raises:
            ValueError: 租户上下文缺失（fail closed，绝不写无租户的审计行）
            Exception: 持久化失败原样上抛（不静默吞掉审计失败）
        """
        if self._tenant_id is None:
            raise ValueError("AgentAuditCenter.record_event requires tenant_id")

        record = AuditRecord(
            tenant_id=self._tenant_id,
            agent_id=agent_id,
            event_type=event_type,
            details=details,
            execution_id=execution_id,
            actor=actor
        )

        payload = {
            "event_id": record.audit_id,
            "execution_id": execution_id or f"{_AGENT_SCOPE_PREFIX}{agent_id}",
            "event_type": record.event_type.value,
            "tenant_id": int(self._tenant_id),
            "timestamp": record.timestamp,
            "actor": record.actor or "system",
            "details": {
                "agent_id": agent_id,
                "execution_scoped": execution_id is not None,
                "details": record.details,
            },
        }

        try:
            _persist_event(self._db, payload)
            if commit:
                self._db.commit()
        except Exception:
            if commit:
                # 提交路径下会话已进入失败态，必须回滚才能继续使用；
                # 延迟提交路径下事务属于调用方，回滚会误伤其待提交改动。
                self._db.rollback()
            logger.exception(
                "agent audit persist failed agent_id=%s event_type=%s",
                agent_id, record.event_type.value)
            raise

        return record
    
    def record_policy_validation(
        self,
        agent_id: str,
        execution_id: str,
        passed: bool,
        violations: List[str],
        actor: Optional[str] = None,
    ) -> AuditRecord:
        """Record policy validation event (specialized).
        
        Args:
            agent_id: Agent identifier
            execution_id: Execution ID
            passed: Whether validation passed
            violations: List of violations (if failed)
            actor: User/system performing validation
            
        Returns:
            Created audit record
        """
        event_type = AuditEventType.POLICY_VALIDATION_PASSED if passed else AuditEventType.POLICY_VALIDATION_FAILED
        
        return self.record_event(
            agent_id=agent_id,
            event_type=event_type,
            details={"violations": violations} if not passed else {},
            execution_id=execution_id,
            actor=actor
        )
    
    def record_human_approval(
        self,
        agent_id: str,
        execution_id: str,
        approved: bool,
        reason: str,
        approver: str,
    ) -> AuditRecord:
        """Record human approval/rejection event.
        
        Args:
            agent_id: Agent identifier
            execution_id: Execution ID
            approved: Whether approved (True) or rejected (False)
            reason: Approval/rejection reason
            approver: User who approved/rejected
            
        Returns:
            Created audit record
        """
        event_type = AuditEventType.HUMAN_APPROVAL if approved else AuditEventType.HUMAN_REJECTION
        
        return self.record_event(
            agent_id=agent_id,
            event_type=event_type,
            details={"reason": reason},
            execution_id=execution_id,
            actor=approver
        )
    
    def get_execution_audit(self, execution_id: str) -> List[AuditRecord]:
        """Get audit records for an execution.

        Args:
            execution_id: Execution to get audit for

        Returns:
            List of AuditRecord instances for this execution

        Raises:
            PermissionError: If tenant isolation violated
        """
        from models import AIExecutionEvent

        rows = (self._tenant_rows()
                .filter(AIExecutionEvent.execution_id == str(execution_id))
                .order_by(AIExecutionEvent.id).all())
        return [_record_from_row(row) for row in rows]

    def get_agent_audit(self, agent_id: str, limit: int = 100) -> List[AuditRecord]:
        """Get audit records for an agent.

        Args:
            agent_id: Agent identifier
            limit: Maximum records to return

        Returns:
            List of AuditRecord instances

        Raises:
            PermissionError: If tenant isolation violated

        Note:
            ``ai_execution_events`` 没有独立的 ``agent_id`` 列（agent 归属存放在
            ``details_json`` 中），因此这里按 JSON 文本做前缀匹配。已转义
            LIKE 通配符；``agent_id`` 若恰好是另一个 agent_id 的子串，
            仍可能多匹配 —— 取回后再按 ``details.agent_id`` 精确复核一遍。
        """
        from models import AIExecutionEvent

        escaped = (str(agent_id)
                   .replace("\\", "\\\\")
                   .replace("%", "\\%")
                   .replace("_", "\\_"))
        rows = (self._tenant_rows()
                .filter(AIExecutionEvent.details_json.like(
                    f'%"agent_id": "{escaped}"%', escape="\\"))
                .order_by(AIExecutionEvent.id.desc())
                .limit(limit).all())

        records = [_record_from_row(row) for row in rows]
        exact = [rec for rec in records if rec.agent_id == str(agent_id)]
        return list(reversed(exact))

    def verify_append_only(self) -> bool:
        """Verify audit records cannot be modified.

        逐行复算 ``integrity_hash``：任何 UPDATE 都会让哈希失配，
        这比「遍历内存对象看 is_append_only 字段」是真实得多的检查。

        Returns:
            True if all persisted records still match their integrity hash
        """
        from ai.execution_persistence import _event_hash

        for row in self._tenant_rows().all():
            event = {
                "event_id": row.event_id,
                "execution_id": row.execution_id,
                "event_type": row.event_type,
                "tenant_id": row.tenant_id,
                "timestamp": row.timestamp,
                "actor": row.actor,
                "details": json.loads(row.details_json or "{}"),
            }
            if _event_hash(event) != row.integrity_hash:
                logger.error("audit integrity mismatch event_id=%s", row.event_id)
                return False
        return True

    def get_audit_statistics(self) -> Dict[str, Any]:
        """Get audit statistics for current tenant.

        Returns:
            Dictionary with audit stats by event type
        """
        from models import AIExecutionEvent

        rows = self._tenant_rows().with_entities(AIExecutionEvent.event_type).all()
        stats: Dict[str, int] = {}
        for (event_type,) in rows:
            stats[event_type] = stats.get(event_type, 0) + 1

        return {
            "total_records": len(rows),
            "by_event_type": stats,
            "tenant_id": self._tenant_id
        }
