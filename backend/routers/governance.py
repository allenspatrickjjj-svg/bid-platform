"""Authenticated system and tenant governance operations."""
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import require_password_current
from database import get_db
from governance import (GovernanceDenied, add_existing_user, bootstrap_orphan_governor,
                        bootstrap_system_admin, create_tenant_role,
                        grant_role_permission, grant_tenant_role, is_orphan,
                        provision_tenant_user, remove_existing_user, require_governor,
                        system_bootstrap_available)
from models import (GovernanceEvent, LegacyUserMembership, Membership,
                    Role, TenantGovernanceGrant, TenantUser, User)
from rbac import is_platform_admin, permissions_of_user

router = APIRouter(prefix="/api/governance", tags=["governance"])


def _denied(exc):
    raise HTTPException(403, str(exc)) from exc


@router.get("/system/status")
def system_status(db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    return {"bootstrap_available": system_bootstrap_available(db),
            "is_platform_admin": is_platform_admin(db, user.id)}


@router.post("/system/bootstrap")
def system_bootstrap(payload: dict = Body(...), db: Session = Depends(get_db),
                     user: User = Depends(require_password_current)):
    try:
        return bootstrap_system_admin(db, user, payload.get("bootstrap_token"))
    except GovernanceDenied as exc:
        _denied(exc)


@router.get("/system/orphans")
def orphan_tenants(db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    if not is_platform_admin(db, user.id):
        raise HTTPException(403, "需要系统治理主体")
    from models import Tenant
    return [{"id": t.id, "code": t.code, "name": t.name} for t in db.query(Tenant).all()
            if is_orphan(db, t.id)]


@router.get("/system/users")
def system_users(db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    if not is_platform_admin(db, user.id):
        raise HTTPException(403, "需要系统治理主体")
    return [{"id": u.id, "username": u.username, "name": u.name}
            for u in db.query(User).order_by(User.id).all()]


@router.post("/system/orphans/{tenant_id}/governor")
def orphan_governor(tenant_id: int, payload: dict = Body(...),
                    db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    try:
        return bootstrap_orphan_governor(db, user, tenant_id,
                                         payload.get("target_user_id"), payload.get("reason"))
    except GovernanceDenied as exc:
        _denied(exc)


@router.get("/system/audit")
def system_audit(limit: int = 100, db: Session = Depends(get_db),
                 user: User = Depends(require_password_current)):
    """平台级治理审计（含 tenant_id 为空的系统事件）。

    背景（Phase 44）：租户硬删除时 AuditLog.tenant_id 非空外键会随租户级联消失，
    因此删除证据写入 GovernanceEvent(tenant_id=NULL, target_id=被删租户)。
    既有 `/tenants/{tid}/audit` 只能按租户查，看不到这类系统事件 → 补本端点。
    """
    if not is_platform_admin(db, user.id):
        raise HTTPException(403, "需要系统治理主体")
    rows = (db.query(GovernanceEvent)
            .order_by(GovernanceEvent.id.desc())
            .limit(max(1, min(limit, 500))).all())
    return [{"id": e.id, "action": e.action, "actor_user_id": e.actor_user_id,
             "tenant_id": e.tenant_id, "target_user_id": e.target_user_id,
             "target_id": e.target_id, "reason": e.reason,
             "created_at": e.created_at, "scope": "system" if e.tenant_id is None else "tenant"}
            for e in rows]


@router.get("/tenants/{tenant_id}/members")
def members(tenant_id: int, db: Session = Depends(get_db),
            user: User = Depends(require_password_current)):
    authorized = db.query(TenantGovernanceGrant.id).filter_by(
        tenant_id=tenant_id, user_id=user.id).first() is not None
    if not authorized or db.query(LegacyUserMembership.id).filter_by(
            tenant_id=tenant_id, user_id=user.id).first() is None:
        raise HTTPException(404, "租户不存在或无权访问")
    rows = db.query(LegacyUserMembership, User).join(
        User, User.id == LegacyUserMembership.user_id).filter(
        LegacyUserMembership.tenant_id == tenant_id).all()
    return [{"user_id": u.id, "username": u.username,
             "tenant_user_id": m.tenant_user_id,
             "governor": db.query(TenantGovernanceGrant.id).filter_by(
                 tenant_id=tenant_id, user_id=u.id).first() is not None}
            for m, u in rows]


@router.get("/tenants/{tenant_id}/eligible-users")
def eligible_users(tenant_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_password_current)):
    if not db.query(TenantGovernanceGrant.id).filter_by(tenant_id=tenant_id,
                                                       user_id=user.id).first():
        raise HTTPException(404, "租户不存在或无权访问")
    return [{"id": u.id, "username": u.username, "name": u.name}
            for u in db.query(User).order_by(User.id).all()]


@router.post("/tenants/{tenant_id}/members")
def add_member(tenant_id: int, payload: dict = Body(...),
               db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    try:
        return add_existing_user(db, user, tenant_id, payload.get("user_id"),
                                 payload.get("actor_password"))
    except GovernanceDenied as exc:
        _denied(exc)


@router.post("/tenants/{tenant_id}/members/{target_user_id}/remove")
def remove_member(tenant_id: int, target_user_id: int, payload: dict = Body(...),
                  db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    try:
        return remove_existing_user(db, user, tenant_id, target_user_id,
                                    payload.get("actor_password"), payload.get("reason"))
    except GovernanceDenied as exc:
        _denied(exc)


@router.post("/tenants/{tenant_id}/principals")
def provision_principal(tenant_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    try:
        return provision_tenant_user(db, user, tenant_id, payload.get("user_id"),
                                     payload.get("actor_password"), payload.get("initial_password"))
    except GovernanceDenied as exc:
        _denied(exc)


@router.get("/tenants/{tenant_id}/roles")
def roles(tenant_id: int, db: Session = Depends(get_db),
          user: User = Depends(require_password_current)):
    if not db.query(TenantGovernanceGrant.id).filter_by(tenant_id=tenant_id,
                                                       user_id=user.id).first():
        raise HTTPException(404, "租户不存在或无权访问")
    return [{"id": r.id, "code": r.code, "name": r.name} for r in db.query(Role).filter_by(
        tenant_id=tenant_id, is_system=False).all()]


@router.post("/tenants/{tenant_id}/roles")
def create_role(tenant_id: int, payload: dict = Body(...),
                db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    try:
        return create_tenant_role(db, user, tenant_id, payload.get("actor_password"),
                                  payload.get("code"), payload.get("name"))
    except GovernanceDenied as exc:
        _denied(exc)


@router.post("/tenants/{tenant_id}/roles/{role_id}/permissions")
def assign_permission(tenant_id: int, role_id: int, payload: dict = Body(...),
                      db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    try:
        return grant_role_permission(db, user, tenant_id, role_id,
                                     payload.get("permission_code"), payload.get("actor_password"))
    except GovernanceDenied as exc:
        _denied(exc)


@router.post("/tenants/{tenant_id}/principals/{tenant_user_id}/roles")
def assign_role(tenant_id: int, tenant_user_id: int, payload: dict = Body(...),
                db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    try:
        return grant_tenant_role(db, user, tenant_id, tenant_user_id,
                                 payload.get("role_id"), payload.get("actor_password"))
    except GovernanceDenied as exc:
        _denied(exc)


@router.get("/tenants/{tenant_id}/principals/{tenant_user_id}/permissions")
def effective_permissions(tenant_id: int, tenant_user_id: int,
                          db: Session = Depends(get_db), user: User = Depends(require_password_current)):
    if not db.query(TenantGovernanceGrant.id).filter_by(tenant_id=tenant_id,
                                                       user_id=user.id).first():
        raise HTTPException(404, "租户不存在或无权访问")
    if not db.query(TenantUser.id).filter_by(id=tenant_user_id, tenant_id=tenant_id).first():
        raise HTTPException(404, "租户身份不存在")
    return {"tenant_user_id": tenant_user_id,
            "permissions": sorted(permissions_of_user(db, tenant_id, tenant_user_id))}


@router.get("/tenants/{tenant_id}/audit")
def audit(tenant_id: int, db: Session = Depends(get_db),
          user: User = Depends(require_password_current)):
    if not db.query(TenantGovernanceGrant.id).filter_by(tenant_id=tenant_id, user_id=user.id).first():
        raise HTTPException(404, "租户不存在或无权访问")
    events = db.query(GovernanceEvent).filter_by(tenant_id=tenant_id).order_by(
        GovernanceEvent.id.desc()).limit(100).all()
    return [{"action": e.action, "actor_user_id": e.actor_user_id,
             "target_user_id": e.target_user_id, "created_at": e.created_at,
             "reason": e.reason} for e in events]
