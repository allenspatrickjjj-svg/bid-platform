"""Phase 10.4-D — 服务端身份桥解析器（只读、fail closed）。

职责边界
--------
- 只做「已认证 ``User`` + 已校验租户 → 单个 ``TenantUser``」的**解析**；
- **不做**绑定签发 / 吊销（后续子阶段），**不**创建 TenantUser、Organization、
  Membership 或任何角色；
- **不**接受客户端提交的 ``tenant_user_id``：入参一律来自服务端会话与已校验的
  租户成员关系；
- **不确定一律返回 None**（fail closed）。

桥只证明身份对应关系，**不授予任何角色**。调用方拿到 TenantUser 后仍需经
``rbac.has_permission`` 判定权限；解析成功不等于获得授权。

失败语义（下列任一情况均返回 None，``require_principal`` 则抛错）：
- ``user_id`` / ``tenant_id`` 非正整数；
- 该 User 在该租户下没有 ``LegacyUserMembership``；
- 该成员关系**未绑定**（``tenant_user_id`` 为 NULL）；
- 绑定的 TenantUser 不存在、租户不一致或已停用。
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from models import LegacyUserMembership, TenantUser


ACTIVE_STATUS = "active"


class IdentityBridgeError(Exception):
    """身份桥基础错误。"""


class IdentityNotBoundError(IdentityBridgeError):
    """未绑定或绑定不可用（fail closed）。"""


def _positive_int(value: Any) -> Optional[int]:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def resolve_principal(db: Session, user_id: Any, tenant_id: Any) -> Optional[TenantUser]:
    """把「已认证 User + 已校验租户」解析为 TenantUser；不确定返回 None。

    返回对象仅供读取用于授权判定（``rbac.has_permission``），**不是**会话身份，
    也不代表已获得任何权限。
    """
    uid = _positive_int(user_id)
    tid = _positive_int(tenant_id)
    if uid is None or tid is None:
        return None

    membership = (
        db.query(LegacyUserMembership)
        .filter(
            LegacyUserMembership.user_id == uid,
            LegacyUserMembership.tenant_id == tid,
        )
        .first()
    )
    if membership is None or membership.tenant_user_id is None:
        return None

    principal = (
        db.query(TenantUser)
        .filter(TenantUser.id == membership.tenant_user_id)
        .first()
    )
    if principal is None:
        return None

    # 纵深防御：复合外键已在数据库层强制同租户，但在约束建立之前写入的历史库
    # 可能残留不一致行，这里必须再次判定并 fail closed。
    if principal.tenant_id != tid:
        return None
    if (principal.status or "").strip().lower() != ACTIVE_STATUS:
        return None
    return principal


def require_principal(db: Session, user_id: Any, tenant_id: Any) -> TenantUser:
    """解析成功返回 TenantUser；否则抛 ``IdentityNotBoundError``（fail closed）。"""
    principal = resolve_principal(db, user_id, tenant_id)
    if principal is None:
        raise IdentityNotBoundError(
            f"身份未绑定或不可用: user={user_id} tenant={tenant_id}")
    return principal


def principal_id(db: Session, user_id: Any, tenant_id: Any) -> Optional[int]:
    """只返回解析出的 TenantUser 主键；未绑定返回 None。"""
    principal = resolve_principal(db, user_id, tenant_id)
    return principal.id if principal is not None else None


class DbPrincipalResolver:
    """``workflow_runtime.PrincipalResolver`` 的数据库实现（持有 db 会话）。

    workflow_runtime 装配层**只**依赖 PrincipalResolver 协议、不 import 数据层；
    本类位于身份桥模块（允许 import 数据层），由路由层持有 db 会话时构造并注入。
    它把只读解析器 ``resolve_principal`` 的结果映射为可序列化的身份摘要，供工作流
    节点在 Workflow → Agent 工具身份链路中消费。
    """

    def __init__(self, db: Session) -> None:
        self._db = db

    def resolve(self, user_id: int, tenant_id: int) -> Optional[dict]:
        principal = resolve_principal(self._db, user_id, tenant_id)
        if principal is None:
            return None
        return {"id": principal.id, "status": principal.status}
