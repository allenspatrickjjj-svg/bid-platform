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


# ---------------------------------------------------------------------------
# Deployment-controlled sole-administrator identity bootstrap recovery
# ---------------------------------------------------------------------------
#
# Normal business identity binding is two-party governed and explicitly
# forbids self-issuance (``uid == actor.id`` → 禁止自我签发身份绑定). That
# rule is NOT changed here.
#
# A freshly deployed/recovered instance can however reach a legitimate
# deadlock: exactly one system administrator exists, they can authenticate,
# the business tenant / TenantUser / tenant RBAC already exist through
# canonical governance, and no second privileged actor exists to issue the
# binding. This deployment-controlled recovery resolves ONLY that deadlock.
#
# Hard boundaries:
#   * it does NOT create or grant any authority (no role, permission,
#     governance grant, project authority, or cross-tenant authority);
#   * it writes ONLY the identity mapping plus a truthful audit event;
#   * it is reachable ONLY from the deployment/operator CLI, never from a
#     normal HTTP/REST endpoint;
#   * every precondition fails closed.
SOLE_ADMIN_BOOTSTRAP_MARKER = "[DEPLOYMENT-SOLE-ADMIN-BOOTSTRAP]"
_ALREADY_BOUND = "ALREADY_BOUND"


def bind_principal_sole_admin_bootstrap(
    db: Session,
    *,
    user_id: Any,
    tenant_id: Any,
    tenant_user_id: Any,
    operator_password: Any,
    reason: Any = None,
    confirm: bool = False,
) -> dict:
    """Deployment-controlled sole-administrator identity bootstrap recovery.

    Establishes ONLY the mapping ``(User, Tenant) → TenantUser`` for a target
    that already holds every required authority independently. Returns
    ``{"status": "ALREADY_BOUND", ...}`` when the identical mapping is already
    in place (idempotent, no duplicate event). Fails closed otherwise.
    """
    from models import (Membership, Role, SystemRoleAssignment,
                        Tenant, TenantGovernanceGrant)
    from rbac import is_platform_admin, permissions_of_user

    uid = _required_int(user_id, "user_id")
    tid = _required_int(tenant_id, "tenant_id")
    tuid = _required_int(tenant_user_id, "tenant_user_id")

    # P. explicit operator confirmation for sole-admin recovery.
    if confirm is not True:
        raise IdentityBindingNotAllowedError(
            "缺少显式 SOLE ADMIN RECOVERY 操作确认，拒绝引导")

    # A. target legacy User exists exactly once.
    user = db.query(User).filter(User.id == uid).one_or_none()
    if user is None:
        raise IdentityBindingNotAllowedError("目标用户不存在")
    if db.query(User).filter(User.id == uid).count() != 1:
        raise IdentityBindingNotAllowedError("目标用户不唯一，拒绝引导")

    # B. operator proof: current administrator password, password-current.
    if not isinstance(operator_password, str) or not operator_password:
        raise IdentityBindingNotAllowedError("缺少操作者口令，拒绝引导")
    if not verify_password(operator_password, user.password_hash):
        raise IdentityBindingNotAllowedError("操作者口令校验失败，拒绝引导")
    if getattr(user, "must_change_password", False):
        raise IdentityBindingNotAllowedError("目标用户口令非当前状态，拒绝引导")

    # C. target User possesses legitimate SYSTEM platform-admin authority.
    if not is_platform_admin(db, uid):
        raise IdentityBindingNotAllowedError("目标用户不是系统治理主体，拒绝引导")

    # D. platform_admin must remain system-level only (never tenant-scoped).
    sys_role = db.query(Role).filter(Role.code == "platform_admin").first()
    if sys_role is None or not sys_role.is_system or sys_role.tenant_id is not None:
        raise IdentityBindingNotAllowedError(
            "系统 platform_admin 角色不是系统级（tenant_id 必须为空），拒绝引导")
    if db.query(SystemRoleAssignment).filter_by(user_id=uid,
                                                role_id=sys_role.id).first() is None:
        raise IdentityBindingNotAllowedError("目标用户缺少系统角色分配，拒绝引导")

    # E/F. target tenant exists and is exactly the explicitly selected one.
    tenant = db.query(Tenant).filter(Tenant.id == tid).one_or_none()
    if tenant is None:
        raise IdentityBindingNotAllowedError("目标租户不存在")
    if tenant.id != tid:
        raise IdentityBindingNotAllowedError("目标租户不匹配，拒绝引导")

    # G. legitimate tenant governance relationship already exists.
    if db.query(TenantGovernanceGrant).filter_by(
            tenant_id=tid, user_id=uid).first() is None:
        raise IdentityBindingNotAllowedError(
            "目标用户不是该租户治理主体（须先经既有治理流程授权），拒绝引导")

    # H. membership exists for that tenant.
    membership = db.query(LegacyUserMembership).filter_by(
        user_id=uid, tenant_id=tid).first()
    if membership is None:
        raise IdentityBindingNotAllowedError("目标成员关系不存在，拒绝引导")

    # J/K. target TenantUser exists and belongs to the SAME tenant.
    principal = db.query(TenantUser).filter(TenantUser.id == tuid).one_or_none()
    if principal is None:
        raise IdentityBindingNotAllowedError("目标租户身份不存在")
    if principal.tenant_id != tid:
        raise IdentityBindingNotAllowedError("跨租户租户身份，拒绝引导")
    if (principal.status or "").strip().lower() != "active":
        raise IdentityBindingNotAllowedError("目标租户身份非激活状态，拒绝引导")

    # I. membership binding state: idempotent OR conflict.
    if membership.tenant_user_id is not None:
        if membership.tenant_user_id == principal.id:
            # 11. idempotent rerun: identical mapping, no duplicate state.
            return {
                "status": _ALREADY_BOUND,
                "action": "none",
                "user_id": uid,
                "tenant_id": tid,
                "tenant_user_id": principal.id,
                "membership_id": membership.id,
            }
        raise IdentityBindingConflictError("该成员关系已绑定到其他租户身份，请先撤销")

    # L. target TenantUser is not already bound to another User.
    taken = (db.query(LegacyUserMembership)
             .filter(LegacyUserMembership.tenant_user_id == principal.id,
                     LegacyUserMembership.id != membership.id)
             .first())
    if taken is not None:
        raise IdentityBindingConflictError("该 TenantUser 已绑定到其他身份")

    # M. target TenantUser already has legitimate tenant RBAC assignment.
    if not permissions_of_user(db, tid, principal.id):
        raise IdentityBindingNotAllowedError(
            "目标租户身份缺少既有租户 RBAC 授权，拒绝引导")
    if db.query(Membership).filter_by(tenant_id=tid,
                                      user_id=principal.id).first() is None:
        raise IdentityBindingNotAllowedError("目标租户身份缺少租户组织成员关系，拒绝引导")

    # N. no legitimate second privileged binder is available.
    candidates = {row.user_id for row in db.query(TenantGovernanceGrant)
                  .filter(TenantGovernanceGrant.tenant_id == tid).all()}
    candidates |= {row.id for row in db.query(User)
                   .filter(User.role == "admin").all()}
    candidates.discard(uid)
    second_binder = None
    for cid in sorted(candidates):
        if db.query(LegacyUserMembership).filter_by(
                user_id=cid, tenant_id=tid).first() is not None:
            second_binder = cid
            break
    if second_binder is not None:
        raise IdentityBindingNotAllowedError(
            f"存在第二合法签发主体(user_id={second_binder})，请改用常规身份绑定流程")

    # O. the normal canonical binding must be blocked *specifically* by the
    #    self-binding prohibition (proves the deadlock is genuine).
    try:
        bind_principal(db, user_id=uid, tenant_id=tid, tenant_user_id=tuid,
                       actor_user_id=uid, actor_password=operator_password,
                       reason="sole-admin bootstrap precondition probe")
    except IdentityBindingNotAllowedError as exc:
        if "禁止自我签发身份绑定" not in str(exc):
            raise IdentityBindingNotAllowedError(
                f"常规绑定未因自我签发禁令而拒绝（{exc}），拒绝引导") from exc
    else:  # pragma: no cover — defensive
        raise IdentityBindingNotAllowedError(
            "常规绑定居然成功，请改用常规身份绑定流程")

    # 8/10. write ONLY the mapping + a truthful, distinguishable audit record.
    note = _clean_reason(reason) or ""
    audit_reason = f"{SOLE_ADMIN_BOOTSTRAP_MARKER} {note}".strip()
    now = _now_iso()
    membership.tenant_user_id = principal.id
    membership.bridge_bound_at = now
    membership.bridge_bound_by = uid
    db.add(IdentityBindingEvent(
        membership_id=membership.id,
        user_id=uid,
        tenant_id=tid,
        tenant_user_id=principal.id,
        action=BIND_ACTION,
        actor_user_id=uid,      # truthful: the administrator self-recovered
        reason=audit_reason,
        created_at=now,
    ))
    db.commit()
    return {
        "status": "BOUND",
        "action": BIND_ACTION,
        "user_id": uid,
        "tenant_id": tid,
        "tenant_user_id": principal.id,
        "membership_id": membership.id,
        "actor_user_id": uid,
        "bootstrap": True,
        "audit_reason": audit_reason,
    }

def bootstrap_principal(db: Session, *, user: Any, tenant_id: Any) -> dict:
    """为**已有租户成员关系**的 legacy 用户建立初始 principal 绑定。

    与 ``bind_principal`` 的区别：
    * 不需要 actor 口令（由服务端初始化流程调用，非人工签发）；
    * 仍然拒绝跨租户、拒绝覆盖已有绑定、拒绝抢占他人 principal；
    * 幂等：已绑定则原样返回，不重复写事件；
    * 只在 ``LegacyUserMembership`` 已存在时工作 —— 成员关系仍是前提，
      绝不凭用户名/邮箱猜测归属。

    审计：写 ``IdentityBindingEvent``，reason 固定为 ``bootstrap:seed``。
    """
    from models import TenantUser, User as _User  # noqa: F401

    uid = _required_int(user.id, "user_id")
    tid = _required_int(tenant_id, "tenant_id")

    membership = (
        db.query(LegacyUserMembership)
        .filter(LegacyUserMembership.user_id == uid,
                LegacyUserMembership.tenant_id == tid)
        .first()
    )
    if membership is None:
        raise IdentityBindingNotAllowedError("用户不是该租户成员，拒绝绑定")

    if membership.tenant_user_id is not None:
        return {
            "action": "noop",
            "membership_id": membership.id,
            "tenant_user_id": membership.tenant_user_id,
            "reason": "already_bound",
        }

    username = f"legacy:{user.username}"
    principal = (
        db.query(TenantUser)
        .filter(TenantUser.username == username)
        .first()
    )
    # username 全局唯一：同一 legacy 用户加入第二个租户时，必须显式派生
    # 租户级登录名，否则会被误判为「principal 属于其他租户」而初始化失败。
    if principal is not None and int(principal.tenant_id) != tid:
        username = f"legacy:{user.username}@{tid}"
        principal = (
            db.query(TenantUser)
            .filter(TenantUser.username == username)
            .first()
        )
    if principal is None:
        principal = TenantUser(
            tenant_id=tid, username=username, name=user.name or user.username,
            password_hash="!bootstrap-no-login", title=user.title, status="active",
        )
        db.add(principal); db.flush()
    if int(principal.tenant_id) != tid:
        raise IdentityBindingNotAllowedError("principal 属于其他租户")

    taken = (
        db.query(LegacyUserMembership)
        .filter(LegacyUserMembership.tenant_user_id == principal.id,
                LegacyUserMembership.id != membership.id)
        .first()
    )
    if taken is not None:
        raise IdentityBindingConflictError("该 TenantUser 已绑定到其他身份")

    now = _now_iso()
    membership.tenant_user_id = principal.id
    membership.bridge_bound_at = now
    membership.bridge_bound_by = uid
    db.add(IdentityBindingEvent(
        membership_id=membership.id, user_id=uid, tenant_id=tid,
        tenant_user_id=principal.id, action=BIND_ACTION, actor_user_id=uid,
        reason="bootstrap:seed", created_at=now,
    ))
    db.commit()
    return {"action": BIND_ACTION, "membership_id": membership.id,
            "tenant_user_id": principal.id, "bound_at": now}
