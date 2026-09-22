"""Phase 10.4-D — 身份绑定签发 / 撤销与审计（写入侧）。

与 ``identity_bridge.py``（纯只读解析）刻意分离：本模块是**唯一**允许写
``LegacyUserMembership.tenant_user_id`` 的通道，便于审计与收敛权限。

授权规则（特权管理动作 + 重新认证 + 审计）
------------------------------------------
1. actor 必须是存在的 legacy ``User`` 且 ``role == 'admin'``；
2. actor 必须在**目标租户**内拥有 ``LegacyUserMembership``（租户作用域的权威，
   避免 A 租户管理员去签发 B 租户的绑定）；
3. actor 必须提供**正确口令**（重新认证，作为签发"证明"）；
4. **actor 不得为自己签发**：否则管理员可自我获得某个 TenantUser 的 RBAC
   权限，等于自我提权。撤销不受此限（撤销只会降低权限）。

任何一步不满足一律抛错，**绝不静默放宽**。

审计
----
每次签发 / 撤销都向 ``identity_binding_events`` 追加一行（append-only）。
撤销以新增 ``revoke`` 事件表达，**不删除、不覆盖**历史；成员关系上的
``bridge_bound_at`` / ``bridge_bound_by`` 只保留**当前**绑定的溯源，撤销时清空。
"""
from __future__ import annotations

import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from auth import verify_password
from models import (
    IdentityBindingEvent,
    LegacyUserMembership,
    TenantGovernanceGrant,
    TenantUser,
    User,
)


ADMIN_ROLE = "admin"
ACTIVE_STATUS = "active"
BIND_ACTION = "bind"
REVOKE_ACTION = "revoke"
MAX_REASON_CHARS = 500
MAX_EVENTS = 200


class IdentityBindingError(Exception):
    """身份绑定基础错误。"""


class IdentityBindingNotAllowedError(IdentityBindingError):
    """签发 / 撤销未被授权（含重新认证失败、自我签发、跨租户）。"""


class IdentityBindingConflictError(IdentityBindingError):
    """绑定冲突（已绑定，或 TenantUser 已被其他身份占用）。"""


class IdentityBindingNotFoundError(IdentityBindingError):
    """目标成员关系或 TenantUser 不存在。"""


def _positive_int(value: Any) -> Optional[int]:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _required_int(value: Any, field: str) -> int:
    parsed = _positive_int(value)
    if parsed is None:
        raise IdentityBindingError(f"{field} 必须是正整数")
    return parsed


def _now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _clean_reason(reason: Any) -> Optional[str]:
    if reason is None:
        return None
    if not isinstance(reason, str):
        raise IdentityBindingError("reason 必须是字符串")
    text = reason.strip()
    if len(text) > MAX_REASON_CHARS:
        raise IdentityBindingError(f"reason 超过 {MAX_REASON_CHARS} 字符上限")
    return text or None


def _load_actor(db: Session, actor_user_id: Any, actor_password: Any,
                tenant_id: int) -> User:
    """校验签发者：存在 + 管理员 + 目标租户成员 + 口令重新认证。"""
    uid = _positive_int(actor_user_id)
    if uid is None:
        raise IdentityBindingNotAllowedError("缺少合法的操作者身份")

    actor = db.query(User).filter(User.id == uid).first()
    if actor is None:
        raise IdentityBindingNotAllowedError("操作者不存在")
    if (actor.role or "").strip().lower() != ADMIN_ROLE:
        # 兼容旧 admin；否则须为该租户的治理主体（TenantGovernanceGrant）。
        gov = db.query(TenantGovernanceGrant).filter_by(
            tenant_id=tenant_id, user_id=uid).first()
        if gov is None:
            raise IdentityBindingNotAllowedError(
                "仅管理员或租户治理主体可签发或撤销身份绑定")
    if not isinstance(actor_password, str) or not actor_password:
        raise IdentityBindingNotAllowedError("缺少操作者口令，拒绝签发或撤销")
    if not verify_password(actor_password, actor.password_hash):
        raise IdentityBindingNotAllowedError("操作者口令校验失败，拒绝签发或撤销")

    scoped = (
        db.query(LegacyUserMembership)
        .filter(
            LegacyUserMembership.user_id == uid,
            LegacyUserMembership.tenant_id == tenant_id,
        )
        .first()
    )
    if scoped is None:
        raise IdentityBindingNotAllowedError("操作者不属于目标租户，拒绝跨租户签发")
    return actor


def _load_membership(db: Session, user_id: int, tenant_id: int) -> LegacyUserMembership:
    membership = (
        db.query(LegacyUserMembership)
        .filter(
            LegacyUserMembership.user_id == user_id,
            LegacyUserMembership.tenant_id == tenant_id,
        )
        .first()
    )
    if membership is None:
        raise IdentityBindingNotFoundError(f"用户 {user_id} 不属于租户 {tenant_id}")
    return membership


def _load_principal(db: Session, tenant_user_id: int,
                    tenant_id: int) -> TenantUser:
    principal = db.query(TenantUser).filter(TenantUser.id == tenant_user_id).first()
    if principal is None:
        raise IdentityBindingNotFoundError(f"TenantUser 不存在: {tenant_user_id}")
    if principal.tenant_id != tenant_id:
        raise IdentityBindingNotAllowedError("TenantUser 不属于目标租户")
    if (principal.status or "").strip().lower() != ACTIVE_STATUS:
        raise IdentityBindingNotAllowedError("TenantUser 已停用")
    return principal


def bind_principal(
    db: Session,
    *,
    user_id: Any,
    tenant_id: Any,
    tenant_user_id: Any,
    actor_user_id: Any,
    actor_password: Any,
    reason: Any = None,
) -> dict:
    """把某个 User 在某个租户下的成员关系绑定到指定 TenantUser。

    只写绑定与溯源，不创建 TenantUser / Organization / Membership / 角色——
    **绑定本身不授予任何权限**。
    """
    uid = _required_int(user_id, "user_id")
    tid = _required_int(tenant_id, "tenant_id")
    tuid = _required_int(tenant_user_id, "tenant_user_id")
    note = _clean_reason(reason)

    actor = _load_actor(db, actor_user_id, actor_password, tid)
    if uid == actor.id:
        raise IdentityBindingNotAllowedError("禁止自我签发身份绑定")

    membership = _load_membership(db, uid, tid)
    principal = _load_principal(db, tuid, tid)

    if membership.tenant_user_id is not None:
        raise IdentityBindingConflictError("该成员关系已绑定，请先撤销")

    taken = (
        db.query(LegacyUserMembership)
        .filter(
            LegacyUserMembership.tenant_user_id == principal.id,
            LegacyUserMembership.id != membership.id,
        )
        .first()
    )
    if taken is not None:
        raise IdentityBindingConflictError("该 TenantUser 已绑定到其他身份")

    now = _now_iso()
    membership.tenant_user_id = principal.id
    membership.bridge_bound_at = now
    membership.bridge_bound_by = actor.id
    db.add(IdentityBindingEvent(
        membership_id=membership.id,
        user_id=uid,
        tenant_id=tid,
        tenant_user_id=principal.id,
        action=BIND_ACTION,
        actor_user_id=actor.id,
        reason=note,
        created_at=now,
    ))
    db.commit()
    return {
        "action": BIND_ACTION,
        "membership_id": membership.id,
        "user_id": uid,
        "tenant_id": tid,
        "tenant_user_id": principal.id,
        "bound_at": now,
        "bound_by": actor.id,
    }


def revoke_binding(
    db: Session,
    *,
    user_id: Any,
    tenant_id: Any,
    actor_user_id: Any,
    actor_password: Any,
    reason: Any = None,
) -> dict:
    """撤销绑定：清空当前绑定与溯源，并以 revoke 事件保留证据。

    撤销后 ``resolve_principal`` 立即 fail closed；历史事件**不删除**。
    """
    uid = _required_int(user_id, "user_id")
    tid = _required_int(tenant_id, "tenant_id")
    note = _clean_reason(reason)

    actor = _load_actor(db, actor_user_id, actor_password, tid)
    membership = _load_membership(db, uid, tid)
    if membership.tenant_user_id is None:
        raise IdentityBindingNotFoundError("该成员关系当前未绑定")

    previous = membership.tenant_user_id
    now = _now_iso()
    membership.tenant_user_id = None
    membership.bridge_bound_at = None
    membership.bridge_bound_by = None
    db.add(IdentityBindingEvent(
        membership_id=membership.id,
        user_id=uid,
        tenant_id=tid,
        tenant_user_id=previous,
        action=REVOKE_ACTION,
        actor_user_id=actor.id,
        reason=note,
        created_at=now,
    ))
    db.commit()
    return {
        "action": REVOKE_ACTION,
        "membership_id": membership.id,
        "user_id": uid,
        "tenant_id": tid,
        "tenant_user_id": previous,
        "revoked_at": now,
        "revoked_by": actor.id,
    }


def binding_events(db: Session, *, user_id: Any = None,
                   tenant_id: Any = None, limit: Any = 100) -> list[dict]:
    """读取绑定审计事件（只读；按时间正序）。"""
    query = db.query(IdentityBindingEvent)
    uid = _positive_int(user_id)
    tid = _positive_int(tenant_id)
    if uid is not None:
        query = query.filter(IdentityBindingEvent.user_id == uid)
    if tid is not None:
        query = query.filter(IdentityBindingEvent.tenant_id == tid)

    size = _positive_int(limit)
    if size is None:
        size = 100
    rows = query.order_by(IdentityBindingEvent.id).limit(min(size, MAX_EVENTS)).all()
    return [
        {
            "id": row.id,
            "membership_id": row.membership_id,
            "user_id": row.user_id,
            "tenant_id": row.tenant_id,
            "tenant_user_id": row.tenant_user_id,
            "action": row.action,
            "actor_user_id": row.actor_user_id,
            "reason": row.reason,
            "created_at": row.created_at,
        }
        for row in rows
    ]
