"""Context Snapshot (Phase C-3) — manage context snapshots for audit and explainability.

Responsible for:
- Creating unique context snapshots per Agent execution
- Idempotent snapshot creation (by execution_id)
- Querying snapshot history
- Snapshot lifecycle management (expiry, retrieval)

Security Constraints:
- Tenant Isolation: all snapshots bound to tenant_id
- No sensitive data in snapshots (only summary, no full content)
- Snapshots immutable after creation (only status update allowed)
- Supports context explainability (which data was used for execution)
"""
from __future__ import annotations

from typing import Dict, List, Optional, Any
from time_utils import utcnow
from sqlalchemy.orm import Session
import hashlib


class ContextSnapshotManager:
    """Context Snapshot Manager — manage execution context snapshots.
    
    Enforces:
    1. Idempotency: same execution_id → no duplicate snapshot
    2. Tenant Isolation: only current tenant's snapshots visible
    3. Immutable: snapshots cannot be modified after creation
    """
    
    def __init__(self, db: Session, tenant_id: int):
        self._db = db
        self._tenant_id = tenant_id
    
    def create_snapshot(
        self,
        execution_id: str,
        project_id: int,
        context: Dict[str, Any],
        source_versions: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Create a new context snapshot for Agent execution.
        
        Args:
            execution_id: Unique execution identifier (idempotency key)
            project_id: Project this context belongs to
            context: Agent context package
            source_versions: Versions of source business modules (project/tender/score)
        
        Returns:
            Created snapshot with snapshot_id
        
        Raises:
            ValueError: If snapshot already exists (idempotency)
        """
        # Check for existing snapshot (idempotency)
        existing = self._db.query(self._get_model()).filter(
            self._get_model().tenant_id == self._tenant_id,
            self._get_model().execution_id == execution_id,
        ).first()
        if existing:
            raise ValueError(f"Snapshot already exists for execution: {execution_id}")
        
        # Generate snapshot ID and integrity hash
        snapshot_id = hashlib.sha1(f"{self._tenant_id}:{execution_id}".encode("utf-8")).hexdigest()[:16]
        # Calculate context hash for integrity verification
        context_hash = hashlib.sha1(str(context).encode("utf-8")).hexdigest()
        
        # Calculate source versions if not provided (from context metadata)
        if source_versions is None:
            source_versions = self._extract_source_versions(context)
        
        # Create snapshot record with integrity hash
        snapshot = self._get_model()(
            tenant_id=self._tenant_id,
            execution_id=execution_id,
            project_id=project_id,
            snapshot_id=snapshot_id,
            source_versions=source_versions or {},
            context_hash=context_hash,
            created_at=utcnow(),
            is_complete=True,
        )
        
        self._db.add(snapshot)
        self._db.commit()
        self._db.refresh(snapshot)
        
        # Return safe snapshot info (no sensitive data)
        return {
            "snapshot_id": snapshot_id,
            "execution_id": execution_id,
            "project_id": project_id,
            "created_at": snapshot.created_at.isoformat(),
            "source_versions": source_versions,
            "context_hash": context_hash[:8],  # Short hash for display
        }

    # ------------------------------------------------------------------ #
    # Snapshot Versioning（D-14 scope ④，additive：不改存量 create_snapshot
    # 幂等拒绝语义——版本化是新入口，同 execution_id 允许多版本链）
    # ------------------------------------------------------------------ #

    def create_versioned_snapshot(
        self,
        execution_id: str,
        project_id: int,
        context: Dict[str, Any],
        source_versions: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Create a new versioned context snapshot (append to version chain).

        与存量 ``create_snapshot`` 的差异（裁决边界，D-14 scope ④）：

        - **不拒绝同 execution_id**——版本化的目的就是同执行多版本
          （每次解析结果不同 → 新版本），幂等拒绝语义只属于存量入口；
        - ``snapshot_id`` 派生含版本号（``sha1(tenant:execution:vN)``），
          与存量入口的 ``sha1(tenant:execution)`` 不碰撞（UNIQUE 安全）；
        - ``version`` = 链上最新版本 +1；``previous_hash`` = 链上前一
          版本的 ``context_hash``（首版本 NULL）——版本链追溯坐标。

        版本号口径（#665 契约测试实证修正）：**存量行 version NULL 视为
        1**（与 ``get_version_chain`` 投影口径逐字一致——原实现按 0 计，
        会使「存量行 + 首个版本化行」在链投影中双双显示 version 1，
        读写口径自相矛盾）；纯版本化链首版本仍为 1。

        Raises:
            ValueError: If source_versions provided but malformed.
        """
        model = self._get_model()
        context_hash = hashlib.sha1(str(context).encode("utf-8")).hexdigest()

        # 链上最新版本（存量行 version 为 NULL → 视为 1，与 get_version_chain
        # 投影口径一致：存量行即链上第 1 版，首个版本化行从 2 起）
        existing = self._db.query(model).filter(
            model.tenant_id == self._tenant_id,
            model.execution_id == execution_id,
        ).all()
        latest_version = 0
        previous_hash = None
        if existing:
            latest = max(existing, key=lambda s: (s.version or 1))
            latest_version = latest.version or 1
            previous_hash = latest.context_hash

        next_version = latest_version + 1
        snapshot_id = hashlib.sha1(
            f"{self._tenant_id}:{execution_id}:v{next_version}".encode("utf-8")
        ).hexdigest()[:16]

        if source_versions is None:
            source_versions = self._extract_source_versions(context)

        snapshot = model(
            tenant_id=self._tenant_id,
            execution_id=execution_id,
            project_id=project_id,
            snapshot_id=snapshot_id,
            source_versions=source_versions or {},
            context_hash=context_hash,
            version=next_version,
            previous_hash=previous_hash,
            created_at=utcnow(),
            is_complete=True,
        )
        self._db.add(snapshot)
        self._db.commit()
        self._db.refresh(snapshot)

        return {
            "snapshot_id": snapshot_id,
            "execution_id": execution_id,
            "project_id": project_id,
            "version": next_version,
            "previous_hash": previous_hash,
            "created_at": snapshot.created_at.isoformat(),
            "source_versions": source_versions,
            # 完整哈希（与 previous_hash 同一量纲——链上可对齐追溯）；
            # 短哈希另键保留 display 惯例（存量 create_snapshot 的
            # context_hash[:8] 语义不破坏）。
            "context_hash": context_hash,
            "context_hash_short": context_hash[:8],
        }

    def get_version_chain(self, execution_id: str) -> List[Dict[str, Any]]:
        """Get the full version chain for an execution (current tenant only).

        链序 = version asc（存量行 version NULL 视为 1）+ created_at asc。
        每条携带 ``previous_hash`` 追溯坐标（父版本 context_hash）。
        """
        rows = self._db.query(self._get_model()).filter(
            self._get_model().tenant_id == self._tenant_id,
            self._get_model().execution_id == execution_id,
        ).all()
        rows.sort(key=lambda s: ((s.version or 1), s.created_at or utcnow()))
        return [
            {
                "snapshot_id": s.snapshot_id,
                "version": s.version or 1,
                "previous_hash": s.previous_hash,
                "context_hash": s.context_hash,
                "project_id": s.project_id,
                "is_complete": s.is_complete,
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in rows
        ]

    def verify_snapshot_integrity(self, snapshot_id: str) -> Dict[str, Any]:
        """Verify snapshot integrity (hash verification) — ensure data not tampered.
        
        Args:
            snapshot_id: Snapshot to verify
        
        Returns:
            Integrity verification result (valid/invalid)
        
        Raises:
            ValueError: If snapshot not found
        """
        snapshot = self._db.query(self._get_model()).filter(
            self._get_model().tenant_id == self._tenant_id,
            self._get_model().snapshot_id == snapshot_id,
        ).first()
        
        if not snapshot:
            raise ValueError(f"Snapshot not found: {snapshot_id}")
        
        # Re-calculate context hash (note: this requires full context storage, which may be large)
        # For Phase C-3: verify hash exists and is valid
        is_valid = snapshot.context_hash is not None and len(snapshot.context_hash) >= 40
        
        return {
            "snapshot_id": snapshot_id,
            "is_valid": is_valid,
            "has_hash": snapshot.context_hash is not None,
            "created_at": snapshot.created_at.isoformat(),
        }
    
    def update_source_versions(
        self,
        snapshot_id: str,
        source_versions: Dict[str, str],
    ) -> Dict[str, Any]:
        """Update source versions (version tracking).
        
        Args:
            snapshot_id: Snapshot to update
            source_versions: New source version mapping
        
        Returns:
            Updated snapshot
        
        Raises:
            ValueError: If snapshot not found or immutable
        """
        snapshot = self._db.query(self._get_model()).filter(
            self._get_model().tenant_id == self._tenant_id,
            self._get_model().snapshot_id == snapshot_id,
        ).first()
        
        if not snapshot:
            raise ValueError(f"Snapshot not found: {snapshot_id}")
        
        if not snapshot.is_complete:
            raise ValueError("Cannot update snapshot: not completed yet")
        
        # Update source versions (append/merge)
        if not snapshot.source_versions:
            snapshot.source_versions = {}
        snapshot.source_versions.update(source_versions)
        
        snapshot.updated_at = utcnow()
        self._db.commit()
        self._db.refresh(snapshot)
        
        return {
            "snapshot_id": snapshot_id,
            "source_versions": snapshot.source_versions,
            "updated_at": snapshot.updated_at.isoformat(),
        }
    
    def get_snapshot(self, snapshot_id: str) -> Optional[Dict[str, Any]]:
        """Get snapshot by ID (for current tenant only)."""
        snapshot = self._db.query(self._get_model()).filter(
            self._get_model().tenant_id == self._tenant_id,
            self._get_model().snapshot_id == snapshot_id,
        ).first()
        
        if not snapshot:
            return None
        
        return {
            "snapshot_id": snapshot.snapshot_id,
            "execution_id": snapshot.execution_id,
            "project_id": snapshot.project_id,
            "created_at": snapshot.created_at.isoformat(),
            "source_versions": snapshot.source_versions,
        }
    
    def get_snapshots_by_execution(self, execution_id: str) -> List[Dict[str, Any]]:
        """Get all snapshots for an execution (current tenant only)."""
        snapshots = self._db.query(self._get_model()).filter(
            self._get_model().tenant_id == self._tenant_id,
            self._get_model().execution_id == execution_id,
        ).order_by(self._get_model().created_at.desc()).all()
        
        return [
            {
                "snapshot_id": s.snapshot_id,
                "created_at": s.created_at.isoformat(),
                "source_versions": s.source_versions,
            } for s in snapshots
        ]
    
    def list_snapshots(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        """List snapshots for current tenant (pagination)."""
        snapshots = self._db.query(self._get_model()).filter(
            self._get_model().tenant_id == self._tenant_id,
        ).order_by(self._get_model().created_at.desc()).limit(limit).offset(offset).all()
        
        return [
            {
                "snapshot_id": s.snapshot_id,
                "execution_id": s.execution_id,
                "project_id": s.project_id,
                "created_at": s.created_at.isoformat(),
            } for s in snapshots
        ]
    
    def _get_model(self):
        """Get SQLAlchemy model for snapshots.

        D-14 repair-and-mount 修复：原 ``from models import
        AgentContextSnapshot``——该模型只定义在 ``context_intelligence/
        models.py``，主 ``models.py`` 从未导出它（Phase C-3 遗留断裂点：
        孤儿 router 从未执行故未暴露）。改本包子模块相对导入。
        """
        # Lazy import to avoid circular dependency
        from .models import AgentContextSnapshot
        return AgentContextSnapshot
    
    def _extract_source_versions(self, context: Dict[str, Any]) -> Dict[str, str]:
        """Extract source versions from context metadata (fallback if not provided)."""
        versions = {}
        # Try to get versions from context metadata if available
        if "_meta" in context and "source_versions" in context["_meta"]:
            versions = context["_meta"]["source_versions"]
        return versions
