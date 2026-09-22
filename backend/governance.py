"""Explicit system bootstrap and tenant administration authority.

System assignments do not participate in tenant RBAC or Human Accept.
"""
from datetime import datetime
import hmac

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from auth import verify_password
from config import get_settings
from models import (GovernanceEvent, LegacyUserMembership, Membership, Role,
                    SystemRoleAssignment, Tenant, TenantGovernanceGrant,
                    TenantUser, User)
from rbac import PLATFORM_ADMIN, is_platform_admin, permissions_of_user


class GovernanceDenied(Exception):
    pass


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _event(db, action, actor, tenant=None, target=None, target_id=None, reason=None):
    db.add(GovernanceEvent(action=action, actor_user_id=actor,
                           tenant_id=tenant, target_user_id=target,
                           target_id=target_id, reason=(reason or "")[:500],
                           created_at=_now()))


def system_bootstrap_available(db: Session) -> bool:
    return not db.query(SystemRoleAssignment.id).first() and not db.query(
        GovernanceEvent.id).filter_by(action="system.bootstrap").first()


def bootstrap_system_admin(db: Session, actor: User, token: str):
    """One-time, deployment-authorized, authenticated self-enrollment."""
    expected = get_settings().bid_system_bootstrap_token
    if not actor or not isinstance(actor.id, int) or not system_bootstrap_available(db):
        raise GovernanceDenied("系统初始化不可用")
    if len(expected) < 32 or not isinstance(token, str) or not hmac.compare_digest(token, expected):
        raise GovernanceDenied("系统初始化授权无效")
    role = db.query(Role).filter_by(code=PLATFORM_ADMIN, is_system=True,
                                    tenant_id=None).with_for_update().one_or_none()
    if role is None or not system_bootstrap_available(db):
        raise GovernanceDenied("系统初始化不可用")
    assignment = SystemRoleAssignment(user_id=actor.id, role_id=role.id, created_at=_now())
    db.add(assignment)
    _event(db, "system.bootstrap", actor.id, target=actor.id, target_id=role.id,
           reason="deployment-authorized first system principal")
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise GovernanceDenied("系统初始化已完成") from exc
    return {"system_principal_user_id": actor.id, "role": PLATFORM_ADMIN}


def is_orphan(db: Session, tenant_id: int) -> bool:
    if db.query(Tenant).filter_by(id=tenant_id, status="active").first() is None:
        return False
    return not any((
        db.query(LegacyUserMembership.id).filter_by(tenant_id=tenant_id).first(),
        db.query(TenantUser.id).filter_by(tenant_id=tenant_id).first(),
        db.query(Membership.id).filter_by(tenant_id=tenant_id).first(),
        db.query(TenantGovernanceGrant.id).filter_by(tenant_id=tenant_id).first(),
    ))


def bootstrap_orphan_governor(db: Session, actor: User, tenant_id: int,
                              target_user_id: int, reason: str):
    if not actor or not is_platform_admin(db, actor.id):
        raise GovernanceDenied("需要系统治理主体")
    # A system principal receives no tenant access implicitly. Explicitly
    # selecting that same User for an orphan tenant is a separate, audited
    # governance assignment and is permitted.
    tenant = db.query(Tenant).filter_by(id=tenant_id).with_for_update().one_or_none()
    target = db.query(User).filter_by(id=target_user_id).one_or_none()
    if tenant is None or target is None or not is_orphan(db, tenant_id):
        raise GovernanceDenied("租户不是可初始化的孤儿租户")
    if not isinstance(reason, str) or not reason.strip():
        raise GovernanceDenied("必须说明治理初始化原因")
    db.add(LegacyUserMembership(user_id=target.id, tenant_id=tenant_id, role_code="member"))
    db.add(TenantGovernanceGrant(user_id=target.id, tenant_id=tenant_id, created_at=_now()))
    _event(db, "tenant.orphan_bootstrap", actor.id, tenant_id, target.id,
           reason=reason)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise GovernanceDenied("租户初始化发生冲突") from exc
    return {"tenant_id": tenant_id, "governor_user_id": target.id}


def require_governor(db: Session, actor: User, tenant_id: int, password: str):
    if not actor or not isinstance(password, str) or not verify_password(password, actor.password_hash):
        raise GovernanceDenied("治理操作需要重新认证")
    if db.query(LegacyUserMembership.id).filter_by(user_id=actor.id, tenant_id=tenant_id).first() is None:
        raise GovernanceDenied("操作者不属于目标租户")
    if db.query(TenantGovernanceGrant.id).filter_by(user_id=actor.id, tenant_id=tenant_id).first() is None:
        raise GovernanceDenied("操作者不是目标租户治理主体")


def add_existing_user(db: Session, actor: User, tenant_id: int,
                      target_user_id: int, password: str):
    require_governor(db, actor, tenant_id, password)
    if db.query(Tenant).filter_by(id=tenant_id, status="active").first() is None:
        raise GovernanceDenied("目标租户不可用")
    target = db.query(User).filter_by(id=target_user_id).first()
    if target is None or db.query(LegacyUserMembership.id).filter_by(
            user_id=target_user_id, tenant_id=tenant_id).first():
        raise GovernanceDenied("目标账号不存在或已是成员")
    db.add(LegacyUserMembership(user_id=target.id, tenant_id=tenant_id, role_code="member"))
    _event(db, "tenant.member_added", actor.id, tenant_id, target.id)
    db.commit()
    return {"tenant_id": tenant_id, "user_id": target.id}


def remove_existing_user(db: Session, actor: User, tenant_id: int,
                         target_user_id: int, password: str, reason: str):
    require_governor(db, actor, tenant_id, password)
    if actor.id == target_user_id or db.query(TenantGovernanceGrant.id).filter_by(
            tenant_id=tenant_id, user_id=target_user_id).first():
        raise GovernanceDenied("治理主体不可通过普通成员移除流程删除")
    member = db.query(LegacyUserMembership).filter_by(
        tenant_id=tenant_id, user_id=target_user_id).first()
    if member is None or member.tenant_user_id is not None:
        raise GovernanceDenied("目标不存在或已绑定租户身份；请先走撤销绑定流程")
    if not isinstance(reason, str) or not reason.strip():
        raise GovernanceDenied("移除成员必须填写原因")
    db.delete(member)
    _event(db, "tenant.member_removed", actor.id, tenant_id, target_user_id,
           reason=reason)
    db.commit()
    return {"tenant_id": tenant_id, "user_id": target_user_id, "removed": True}


def provision_tenant_user(db: Session, actor: User, tenant_id: int,
                          target_user_id: int, password: str, initial_password: str):
    """Create a separate TenantUser for an explicitly selected legacy member."""
    from auth import hash_password
    require_governor(db, actor, tenant_id, password)
    member = db.query(LegacyUserMembership).filter_by(
        tenant_id=tenant_id, user_id=target_user_id).first()
    target = db.query(User).filter_by(id=target_user_id).first()
    if not member or not target or member.tenant_user_id is not None:
        raise GovernanceDenied("目标用户不是未绑定的租户成员")
    if not isinstance(initial_password, str) or len(initial_password) < 12:
        raise GovernanceDenied("租户身份初始口令至少 12 位")
    username = f"tenant{tenant_id}-user{target_user_id}"
    if db.query(TenantUser.id).filter_by(username=username).first():
        raise GovernanceDenied("租户身份已存在，拒绝重复创建")
    principal = TenantUser(tenant_id=tenant_id, username=username,
                           name=target.name or target.username,
                           password_hash=hash_password(initial_password))
    db.add(principal)
    db.flush()
    _event(db, "tenant.principal_provisioned", actor.id, tenant_id,
           target_user_id, principal.id)
    db.commit()
    return {"tenant_id": tenant_id, "target_user_id": target_user_id,
            "tenant_user_id": principal.id}


def create_tenant_role(db: Session, actor: User, tenant_id: int, password: str,
                       code: str, name: str):
    require_governor(db, actor, tenant_id, password)
    if not isinstance(code, str) or not code.strip() or not isinstance(name, str) or not name.strip():
        raise GovernanceDenied("角色编码与名称不能为空")
    if db.query(Role.id).filter_by(tenant_id=tenant_id, is_system=False,
                                    code=code.strip()).first():
        raise GovernanceDenied("租户角色已存在")
    role = Role(tenant_id=tenant_id, is_system=False, code=code.strip(), name=name.strip())
    db.add(role)
    db.flush()
    _event(db, "tenant.role_created", actor.id, tenant_id, target_id=role.id)
    db.commit()
    return {"role_id": role.id, "code": role.code}


def grant_role_permission(db: Session, actor: User, tenant_id: int, role_id: int,
                          permission_code: str, password: str):
    from models import Permission, RolePermission
    from rbac import SYSTEM_ONLY_PERMISSIONS
    require_governor(db, actor, tenant_id, password)
    role = db.query(Role).filter_by(id=role_id, tenant_id=tenant_id, is_system=False).first()
    permission = db.query(Permission).filter_by(code=permission_code).first()
    if not role or not permission or permission_code in SYSTEM_ONLY_PERMISSIONS:
        raise GovernanceDenied("角色或可授予权限不存在")
    if db.query(RolePermission.id).filter_by(role_id=role.id,
                                              permission_id=permission.id).first():
        raise GovernanceDenied("该角色已有此权限")
    db.add(RolePermission(role_id=role.id, permission_id=permission.id))
    _event(db, "tenant.role_permission_granted", actor.id, tenant_id,
           target_id=role.id, reason=permission_code)
    db.commit()
    return {"role_id": role.id, "permission": permission_code}


def grant_tenant_role(db: Session, actor: User, tenant_id: int,
                      tenant_user_id: int, role_id: int, password: str):
    from models import Organization
    from rbac import role_permission_codes
    require_governor(db, actor, tenant_id, password)
    principal = db.query(TenantUser).filter_by(id=tenant_user_id,
                                                tenant_id=tenant_id, status="active").first()
    role = db.query(Role).filter_by(id=role_id, tenant_id=tenant_id, is_system=False).first()
    if not principal or not role:
        raise GovernanceDenied("租户身份或角色不存在")
    if db.query(Membership.id).filter_by(tenant_id=tenant_id,
                                         user_id=tenant_user_id).first():
        raise GovernanceDenied("租户身份已有组织成员关系，请先核对有效权限")
    org = db.query(Organization).filter_by(tenant_id=tenant_id,
                                            code=f"tenant-{tenant_id}-governance").first()
    if org is None:
        org = Organization(tenant_id=tenant_id,
                           code=f"tenant-{tenant_id}-governance", name="Tenant Governance")
        db.add(org)
        db.flush()
    db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                      user_id=tenant_user_id, role_code=role.code))
    _event(db, "tenant.role_granted", actor.id, tenant_id,
           target_id=tenant_user_id, reason=f"role_id={role.id}")
    db.commit()
    return {"tenant_id": tenant_id, "tenant_user_id": tenant_user_id,
            "effective_permissions": sorted(permissions_of_user(db, tenant_id, tenant_user_id))}
