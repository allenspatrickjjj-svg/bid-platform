"""Human Gate (Phase C-2) — enforce manual review for all AI output.

Responsible for:
- Marking all AI outputs with `AI_GENERATED` prefix
- Enforcing `WAITING_HUMAN` state for all Agent results
- Preventing automatic writing of formal business data (Proposal/Cost/Product/Solution)
- Supporting approval/rejection workflow

Security Constraints:
- **NEVER** allow direct writing to business models
- All AI-generated content must be marked `AI_GENERATED`
- All execution results must start in `WAITING_HUMAN` state
- Only manual approval can transition to COMPLETED state
"""
from __future__ import annotations

from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from .models import AgentTask


class HumanGate:
    """Human Gate — enforce manual review for all AI output.
    
    Core rules:
    1. All AI output must be marked `AI_GENERATED`
    2. All Agent results start in `WAITING_HUMAN` state
    3. No automatic application to business data
    4. Must have explicit approval workflow
    
    Usage:
    ```python
    gate = HumanGate(db)
    result = gate.apply(raw_ai_result)
    if result["approved"]:
        # Only after manual approval can apply changes
        apply_business_data(result)
    ```
    """
    
    # Approval states
    STATUS_PENDING = "WAITING_HUMAN"
    STATUS_APPROVED = "APPROVED"
    STATUS_REJECTED = "REJECTED"
    STATUS_CANCELLED = "CANCELLED"
    
    def __init__(self, db: Session):
        self._db = db
    
    def apply(self, raw_result: Dict[str, Any]) -> Dict[str, Any]:
        """Apply Human Gate to raw AI result.
        
        Args:
            raw_result: Raw execution result from Agent
        
        Returns:
            Formatted result with AI_GENERATED mark and WAITING_HUMAN status
        
        Enforces:
        - Adds `AI_GENERATED` prefix to content
        - Sets state to `WAITING_HUMAN` (cannot be COMPLETED directly)
        - Prepares for manual review
        """
        # 1. Validate input
        if not isinstance(raw_result, dict):
            raw_result = {"content": str(raw_result)}
        
        # 2. Mark as AI_GENERATED (enforced)
        content = raw_result.get("content", str(raw_result))
        if not content.startswith("AI_GENERATED:"):
            content = f"AI_GENERATED: {content}"
        
        # 3. Prepare result with safety metadata
        gated = {
            "content": content,
            "status": self.STATUS_PENDING,
            "is_ai_generated": True,
            "requires_human_review": True,
            "review_instructions": "请审核此 AI 生成内容，确认是否应用到业务数据。\n审核通过后才可正式使用，禁止自动写入。",
            "tool_used": raw_result.get("tool_name"),
            "execution_id": raw_result.get("execution_id"),
            # Safety flags for API response
            "security_flags": {
                "allow_direct_write": False,
                "allow_auto_apply": False,
                "must_review": True,
                "human_gate_enforced": True,
            },
        }
        
        # Preserve original metadata
        if "metadata" in raw_result:
            gated["metadata"] = raw_result["metadata"]
        
        return gated
    
    def approve(
        self,
        task_id: int,
        approved_by: str,
        notes: Optional[str] = None,
    ) -> AgentTask:
        """Approve an Agent task result.
        
        Args:
            task_id: Agent task ID
            approved_by: User who approved the result
            notes: Optional review notes
        
        Returns:
            Updated AgentTask record
        
        Raises:
            ValueError: If task not found or not in review state
        """
        task = self._db.query(AgentTask).filter(AgentTask.id == task_id).first()
        if not task:
            raise ValueError(f"Task not found: {task_id}")
        
        if task.status != self.STATUS_PENDING:
            raise ValueError(f"Task cannot be approved: status is {task.status} (must be WAITING_HUMAN)")
        
        # Transition to APPROVED
        task.status = self.STATUS_APPROVED
        task.output_summary = f"APPROVED: {task.output_summary} (approved by {approved_by})"
        
        self._db.commit()
        self._db.refresh(task)
        return task
    
    def reject(
        self,
        task_id: int,
        rejected_by: str,
        reason: str,
    ) -> AgentTask:
        """Reject an Agent task result.
        
        Args:
            task_id: Agent task ID
            rejected_by: User who rejected the result
            reason: Rejection reason
        
        Returns:
            Updated AgentTask record
        
        Raises:
            ValueError: If task not found or not in review state
        """
        task = self._db.query(AgentTask).filter(AgentTask.id == task_id).first()
        if not task:
            raise ValueError(f"Task not found: {task_id}")
        
        if task.status != self.STATUS_PENDING:
            raise ValueError(f"Task cannot be rejected: status is {task.status} (must be WAITING_HUMAN)")
        
        # Transition to REJECTED
        task.status = self.STATUS_REJECTED
        task.output_summary = f"REJECTED: {task.output_summary} (rejected by {rejected_by}: {reason})"
        
        self._db.commit()
        self._db.refresh(task)
        return task
    
    def get_status(self, task_id: int) -> Dict[str, Any]:
        """Get current Human Gate status for a task.
        
        Returns:
            Status details with review information
        """
        task = self._db.query(AgentTask).filter(AgentTask.id == task_id).first()
        if not task:
            raise ValueError(f"Task not found: {task_id}")
        
        return {
            "task_id": task_id,
            "status": task.status,
            "is_waiting_human": task.status == self.STATUS_PENDING,
            "can_approve": task.status == self.STATUS_PENDING,
            "can_reject": task.status == self.STATUS_PENDING,
            "output_summary": task.output_summary,
        }
