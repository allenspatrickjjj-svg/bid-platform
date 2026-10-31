"""Context Cache (Phase C-3 / Wave2 C-5.6) — project context resolution cache.

D-14 scope ②③：C5 计划 §3.4「Cache frequently accessed context」落地。
语义契约（与裁决记录逐条对齐）：

- **tenant 强制**：构造注入 tenant_id（镜像 ContextSnapshotManager 范式），
  禁调用方传租户参数——服务端会话推导，fail closed；
- **键唯一性**：``UNIQUE(tenant_id, project_id, context_hash)``——同一租户
  同一项目同一 context_hash 只存一份；``put`` 走 upsert（同键刷新
  cached_data / created_at / expires_at，禁重复行）；
- **过期 = 读时过滤（诚实空态）**：``expires_at`` 到期即视为不存在，
  **不引入定时 purge**（D-14 scope ③）——清理走显式 invalidate_project
  或后续单独授权；
- **确定性可注入**：``now`` 可注入（测试/复盘确定性）；``ttl_seconds``
  构造注入，缺省 3600s；
- **无敏感数据**：只存解析后的 context 包（references/summaries）。
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session
from time_utils import utcnow

from .models import ContextCache

DEFAULT_TTL_SECONDS = 3600


class ContextCacheService:
    """Context Cache 服务——项目上下文解析缓存的读写与失效。

    Enforces:
    1. Tenant Isolation: all operations scoped to constructor tenant_id
    2. Idempotent upsert: same (tenant, project, context_hash) refreshes
    3. Expiry = read-time filter (honest empty state; no purge daemon)
    """

    def __init__(self, db: Session, tenant_id: int,
                 ttl_seconds: int = DEFAULT_TTL_SECONDS):
        self._db = db
        self._tenant_id = tenant_id
        self._ttl_seconds = ttl_seconds

    # ------------------------------------------------------------------ #
    # 读（过期即空态，不删行——读时过滤的诚实语义）
    # ------------------------------------------------------------------ #

    def get(self, project_id: int, context_hash: str, *,
            now: Optional[datetime.datetime] = None) -> Optional[Dict[str, Any]]:
        """按 (project, context_hash) 取未过期缓存；无/过期 → None（诚实空态）。"""
        row = self._db.query(ContextCache).filter(
            ContextCache.tenant_id == self._tenant_id,
            ContextCache.project_id == project_id,
            ContextCache.context_hash == context_hash,
        ).first()
        if row is None or self._expired(row, now):
            return None
        return self._project(row)

    def get_latest(self, project_id: int, *,
                   now: Optional[datetime.datetime] = None) -> Optional[Dict[str, Any]]:
        """取该项目最新一条未过期缓存（created_at desc）；无 → None。"""
        rows = self._db.query(ContextCache).filter(
            ContextCache.tenant_id == self._tenant_id,
            ContextCache.project_id == project_id,
        ).order_by(ContextCache.created_at.desc()).all()
        for row in rows:
            if not self._expired(row, now):
                return self._project(row)
        return None

    # ------------------------------------------------------------------ #
    # 写（upsert：同键刷新，禁重复行）
    # ------------------------------------------------------------------ #

    def put(self, project_id: int, context_hash: str,
            cached_data: Dict[str, Any], *,
            now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
        """写入/刷新缓存。同 (tenant, project, context_hash) → 同行更新；
        否则插入新行。返回投影（含 expires_at）。"""
        stamp = now or utcnow()
        expires_at = stamp + datetime.timedelta(seconds=self._ttl_seconds)
        row = self._db.query(ContextCache).filter(
            ContextCache.tenant_id == self._tenant_id,
            ContextCache.project_id == project_id,
            ContextCache.context_hash == context_hash,
        ).first()
        if row is None:
            row = ContextCache(
                tenant_id=self._tenant_id,
                project_id=project_id,
                context_hash=context_hash,
                created_at=stamp,
            )
            self._db.add(row)
        row.cached_data = cached_data
        row.created_at = stamp
        row.expires_at = expires_at
        self._db.commit()
        self._db.refresh(row)
        return self._project(row)

    def invalidate_project(self, project_id: int) -> int:
        """删除该项目（本租户）全部缓存条目；返回删除行数。

        显式清理入口（D-14 scope ③：不引入定时 purge 的替代手段）。

        实现纪律（契约测试 #665 实证修复）：**禁 bulk delete**——
        ``query(...).delete()`` 在租户绑定会话（canonical
        require_legacy_tenant → bind_tenant）上触发
        ``legacy_tenant_access`` 的 ``do_orm_execute`` 守卫
        （非 select 语句 → LegacyTenantDenied），使 HTTP 失效端点
        恒 500。改 ORM 对象级删除（项目既定范式：租户 scoped 会话
        写侧走 ORM 实例），语义不变（返回删除行数）。
        """
        rows = self._db.query(ContextCache).filter(
            ContextCache.tenant_id == self._tenant_id,
            ContextCache.project_id == project_id,
        ).all()
        for row in rows:
            self._db.delete(row)
        self._db.commit()
        return len(rows)

    # ------------------------------------------------------------------ #
    # 内部
    # ------------------------------------------------------------------ #

    def _expired(self, row: ContextCache,
                 now: Optional[datetime.datetime] = None) -> bool:
        if row.expires_at is None:
            return False  # NULL = 不过期
        return (now or utcnow()) >= row.expires_at

    @staticmethod
    def _project(row: ContextCache) -> Dict[str, Any]:
        """行投影（诚实：不泄露 tenant 之外的内部坐标）。"""
        return {
            "project_id": row.project_id,
            "context_hash": row.context_hash,
            "cached_data": row.cached_data,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        }
