"""Phase 42 — 业务写审计统一入口（跨模块复用）。

目的：避免每个路由重复 6 行 record_audit 样板，同时保证**口径一致**：
- ``user_id`` 一律取 Identity Bridge 主体（``principal.id``），无主体时回退 ``None``
  （record_audit 允许 None，但调用方应先做权限断言）；
- ``entity_type`` / ``action`` 用稳定英文标识（便于报表聚合）；
- ``detail`` 截断由 record_audit 统一处理（500 字符）。

红线：本模块**只记录**，不做权限判断、不做业务副作用。
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session


def principal_of(db: Session, tenant_id: int, user: Any):
    """安全解析审计主体。

    容错场景：单元测试/内部代码可能**直接调用路由函数**，此时 ``user`` 仍是
    ``Depends(...)`` 默认值（无 ``id``），或为 None（执行端）。这类情况返回 None，
    由 ``record_audit`` 记 ``user_id=None``——不冒用他人身份、也不因取身份失败而 500。
    """
    uid = getattr(user, "id", None)
    if not isinstance(uid, int):
        return None
    from identity_bridge import resolve_principal
    return resolve_principal(db, uid, tenant_id)


def audit_write(
    db: Session,
    tenant_id: int,
    *,
    entity_type: str,
    action: str,
    principal: Any = None,
    entity_id: Optional[int] = None,
    project_id: Optional[int] = None,
    detail: str = "",
    commit: bool = True,
):
    """记录一次业务写（append-only）。失败不吞：审计缺失即缺陷，应由测试暴露。"""
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        project_id=project_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        detail=detail,
        commit=commit,
    )
