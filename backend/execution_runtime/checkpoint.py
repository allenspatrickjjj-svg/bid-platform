"""Execution Checkpoint (Phase C5-2) - State persistence for crash recovery.



Supports:

- Saving execution state at any point

- Resuming from last checkpoint after crash

- Recovery of completed/failed/pending nodes

- Context snapshot reference for consistency



Security Constraints:

- Tenant Isolation: all checkpoints reference tenant_id

- Read-only state: no business data modification

- Consistent state snapshot reference

"""

from __future__ import annotations



import json

from typing import Dict, List, Optional, Set, Any

from time_utils import utcnow

from uuid import uuid4

from sqlalchemy.orm import Session



from agent_runtime.models import AgentExecutionStep





def _checkpoint_row(**kw):
    """构造检查点 ORM 行（延迟导入 ``models``，避免执行域与中央模型注册耦合）。"""
    from models import ExecutionCheckpointRow

    return ExecutionCheckpointRow(
        checkpoint_id=kw["checkpoint_id"],
        execution_id=str(kw["execution_id"]),
        tenant_id=int(kw["tenant_id"]),
        graph_id=str(kw["graph_id"]),
        completed_nodes_json=json.dumps(list(kw["completed_nodes"] or []),
                                        ensure_ascii=False),
        pending_nodes_json=json.dumps(list(kw["pending_nodes"] or []),
                                      ensure_ascii=False),
        failed_nodes_json=json.dumps(dict(kw["failed_nodes"] or {}),
                                     ensure_ascii=False),
        context_snapshot_id=kw["context_snapshot_id"],
        status="saved",
        created_at=utcnow().isoformat(),
    )


def _row_to_dict(row) -> Dict[str, Any]:
    """ORM 行 → 检查点字典（保持 47A-35 之前对外暴露的键集合）。"""
    return {
        "checkpoint_id": row.checkpoint_id,
        "execution_id": row.execution_id,
        "graph_id": row.graph_id,
        "tenant_id": row.tenant_id,
        "created_at": row.created_at,
        "completed_nodes": json.loads(row.completed_nodes_json or "[]"),
        "pending_nodes": json.loads(row.pending_nodes_json or "[]"),
        "failed_nodes": json.loads(row.failed_nodes_json or "{}"),
        "context_snapshot_id": row.context_snapshot_id,
        "status": row.status,
    }


class ExecutionCheckpoint:

    """Persistent execution checkpoint for crash recovery and resume.

    

    Stores complete state of an execution at a point in time:

    - Completed nodes

    - Pending nodes

    - Failed nodes

    - Current graph state

    - Context snapshot reference

    

    Allows recovery after process restart or system failure.

    """

    

    def __init__(self, db: Session, tenant_id: int):

        self._db = db

        self._tenant_id = tenant_id

    def _tenant_rows(self):
        """本租户的检查点查询基座 —— 所有读/删路径都必须经过它。"""
        from models import ExecutionCheckpointRow

        return (self._db.query(ExecutionCheckpointRow)
                .filter(ExecutionCheckpointRow.tenant_id == int(self._tenant_id)))

    

    def save_checkpoint(
        self,
        execution_id: str,
        graph_id: str,
        completed_nodes: List[str],
        pending_nodes: List[str],
        failed_nodes: Dict[str, str],
        context_snapshot_id: Optional[str] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Save current execution state as checkpoint（真实落库）。

        Args:
            execution_id: Unique execution identifier
            graph_id: Execution graph ID
            completed_nodes: List of completed node IDs
            pending_nodes: List of pending node IDs
            failed_nodes: Dict of failed node IDs to error messages
            context_snapshot_id: Optional context snapshot reference
            commit: ``True``（默认）立即提交；``False`` 加入调用方事务

        Returns:
            Checkpoint record with metadata

        Raises:
            ValueError: 租户上下文缺失（fail closed，绝不写无租户的检查点）
            Exception: 持久化或审计写入失败时上抛（不静默降级）

        Note:
            检查点行与 ``CHECKPOINT_SAVED`` 审计事件在**同一事务**内写入：
            任一失败整体回滚，不存在「检查点已存但无审计」或反向的半写状态。
        """
        if self._tenant_id is None:
            raise ValueError("ExecutionCheckpoint requires tenant_id")

        row = _checkpoint_row(
            checkpoint_id=f"checkpoint-{uuid4().hex[:16]}",
            execution_id=execution_id,
            tenant_id=int(self._tenant_id),
            graph_id=graph_id,
            completed_nodes=completed_nodes,
            pending_nodes=pending_nodes,
            failed_nodes=failed_nodes,
            context_snapshot_id=context_snapshot_id,
        )
        checkpoint = _row_to_dict(row)

        try:
            self._db.add(row)
            self._db.flush()          # 提前暴露唯一/外键错误，不把脏状态留到提交
            self._log_checkpoint_to_audit(execution_id, checkpoint, commit=False)
            if commit:
                self._db.commit()
        except Exception:
            if commit:
                self._db.rollback()
            raise

        return checkpoint

    

    def load_checkpoint(self, execution_id: str) -> Optional[Dict[str, Any]]:
        """Load latest checkpoint for an execution.

        「最新」按自增 ``id`` 倒序判定（单调、跨方言一致），不使用
        ``created_at`` 字符串比较 —— 同秒内多次保存时字符串无法区分先后。

        Args:
            execution_id: Execution to load checkpoint for

        Returns:
            Checkpoint data if found, **None** otherwise

        Note:
            旧实现无论是否存在都返回一个节点全空的「检查点」，
            调用方无法区分「没有检查点」与「检查点为空」；现在如实返回 ``None``。
        """

        from models import ExecutionCheckpointRow
        row = (self._tenant_rows()
               .filter(ExecutionCheckpointRow.execution_id == str(execution_id))
               .order_by(ExecutionCheckpointRow.id.desc())
               .first())
        return None if row is None else _row_to_dict(row)

    

    def list_checkpoints(self, execution_id: str) -> List[Dict[str, Any]]:
        """List all checkpoints for an execution（按保存顺序升序）。

        Returns:
            List of checkpoint records; 空列表表示该执行确实没有检查点
        """

        from models import ExecutionCheckpointRow
        rows = (self._tenant_rows()
                .filter(ExecutionCheckpointRow.execution_id == str(execution_id))
                .order_by(ExecutionCheckpointRow.id.asc())
                .all())
        return [_row_to_dict(row) for row in rows]

    

    def delete_checkpoint(self, checkpoint_id: str, commit: bool = True) -> bool:
        """Delete a checkpoint by business id（真实删除 + 租户过滤 + ORM 对象级）。

        Args:
            checkpoint_id: 业务主键（``checkpoint-<hex16>``）
            commit: ``True``（默认）立即提交；``False`` 加入调用方事务

        Returns:
            True 表示确实删掉了一行；False 表示不存在或不属于本租户
            （旧实现恒返回 True，等于永远「删成功」）
        """

        from models import ExecutionCheckpointRow
        rows = (self._tenant_rows()
                .filter(ExecutionCheckpointRow.checkpoint_id == str(checkpoint_id))
                .all())
        if not rows:
            return False
        # ORM 对象级删除：不用 Core bulk delete —— 租户会话禁 bulk 写，
        # 且 synchronize_session=False 会在 identity map 留下已删脏对象。
        for row in rows:
            self._db.delete(row)
        if commit:
            self._db.commit()
        else:
            self._db.flush()
        return True

    

    def get_recovery_state(self, execution_id: str) -> Dict[str, Any]:

        """Get state for recovery after crash.

        

        Combines:

        - Latest checkpoint

        - Current in-memory state (from active execution)

        - Any in-progress step records

        

        Returns:

            Recovery state for resume

        """

        checkpoint = self.load_checkpoint(execution_id)

        

        # Get in-progress steps from database

        steps = self._get_in_progress_steps(execution_id)

        

        return {

            "checkpoint": checkpoint,

            "in_progress_steps": steps,

            "recovery_timestamp": utcnow().isoformat(),

        }

    

    def _log_checkpoint_to_audit(self, execution_id: str, checkpoint: Dict[str, Any],
                                 commit: bool = True) -> None:

        """把检查点创建事件写入 append-only 审计表（``ai_execution_events``）。

        关联关系：``event_id = "<checkpoint_id>-saved"``，``execution_id`` 落列，
        ``details.checkpoint_id`` 落 JSON —— 因此「某次执行的检查点序列」可按
        execution_id 直接检索，单条事件也可反查回具体检查点。

        失败处理：不吞异常。审计是检查点唯一可持久化的证据，写不进去就必须让
        调用方知道；``commit=True`` 时先回滚（会话已进入失败态）再上抛。
        """

        from ai.execution_persistence import ExecutionPersistenceService

        failed_nodes = checkpoint.get("failed_nodes") or {}

        payload = {

            "event_id": f"{checkpoint['checkpoint_id']}-saved",

            "execution_id": str(execution_id),

            "event_type": "CHECKPOINT_SAVED",

            "tenant_id": int(self._tenant_id),

            "timestamp": checkpoint.get("created_at") or utcnow().isoformat(),

            "actor": "system",

            "details": {

                "checkpoint_id": checkpoint.get("checkpoint_id"),

                "graph_id": checkpoint.get("graph_id"),

                "completed_nodes": list(checkpoint.get("completed_nodes") or []),

                "pending_nodes": list(checkpoint.get("pending_nodes") or []),

                "failed_node_count": len(failed_nodes),

                "context_snapshot_id": checkpoint.get("context_snapshot_id"),

                "status": checkpoint.get("status"),

            },

        }

        try:

            ExecutionPersistenceService(self._db).persist_audit_event(payload)

            if commit:

                self._db.commit()

        except Exception:

            if commit:

                self._db.rollback()

            raise

    

    def _get_in_progress_steps(self, execution_id: str) -> List[Dict[str, Any]]:

        """Get steps currently in progress for recovery."""

        # Query AgentExecutionStep table for execution_id where status != completed

        return []
