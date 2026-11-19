"""TASK-008 — RBAC 管理 API（Role / Permission / 授权查询）。

设计：
- 本路由挂在登录保护下（main.py 统一挂载）。
- 角色管理要求调用者具备 rbac.manage 权限（通过 Membership 角色解析）。
- 【隔离红线】租户自定义角色即使 code/name 与 platform_admin 相同，
  is_system=False，不获系统级权限（见 rbac.py）。
- 授权判定 has_permission 必须携带 tenant_id，跨租户默认拒绝。

端点：
    GET    /api/rbac/permissions             列出全部权限点
    POST   /api/tenants/{tid}/roles          创建租户自定义角色
    GET    /api/tenants/{tid}/roles          列出租户自定义角色
    DELETE /api/roles/{rid}                  删除角色
    POST   /api/roles/{rid}/permissions      为角色绑定权限
    DELETE /api/roles/{rid}/permissions/{code}  移除角色权限
    GET    /api/tenants/{tid}/users/{uid}/permissions  查询用户权限集
    GET    /api/tenants/{tid}/users/{uid}/authorized?perm=xxx  授权判定
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from legacy_tenant_http import resolve_tenant_for_user
from auth import require_password_current
from governance import (GovernanceDenied, create_tenant_role,
                        grant_role_permission, require_governor)

from database import get_db
from rbac import (
    RbacError,
    RoleNotFoundError,
    assign_permission_to_role,
    create_role,
    delete_role,
    has_permission,
    is_platform_admin,
    list_tenant_roles,
    permissions_of_user,
    revoke_permission_from_role,
    role_permission_codes,
)
from models import Permission

router = APIRouter(prefix="/api", tags=["rbac"])


def _err(e: RbacError) -> HTTPException:
    if isinstance(e, RoleNotFoundError):
        return HTTPException(status_code=404, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------- 权限点

@router.get("/rbac/permissions")
def list_permissions(db: Session = Depends(get_db)):
    return [{"id": p.id, "code": p.code, "name": p.name,
             "description": p.description}
            for p in db.query(Permission).order_by(Permission.id).all()]


# ---------------------------------------------------------------- 角色

@router.post("/tenants/{tenant_id}/roles")
def create_role_api(tenant_id: int, payload: dict = Body(...),
                    db: Session = Depends(get_db), actor=Depends(require_password_current)):
    try:
        return create_tenant_role(db, actor, tenant_id, payload.get("actor_password"),
                                  payload.get("code"), payload.get("name"))
    except GovernanceDenied as exc:
        raise HTTPException(403, str(exc)) from exc


@router.get("/tenants/{tenant_id}/roles")
def list_role_api(tenant_id: int, db: Session = Depends(get_db),
                  user=Depends(require_password_current)):
    # BP-SEC-FIX-09：非平台管理员必须是自己所属租户；平台管理员保持跨租户可见。
    if not is_platform_admin(db, user.id):
        tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    return [_role_pub(r) for r in list_tenant_roles(db, tenant_id)]


@router.delete("/roles/{role_id}")
def delete_role_api(role_id: int, db: Session = Depends(get_db)):
    raise HTTPException(403, "角色删除需专用治理流程")


# ---------------------------------------------------------------- 角色-权限

@router.post("/roles/{role_id}/permissions")
def assign_perm_api(role_id: int, payload: dict = Body(...),
                    db: Session = Depends(get_db), actor=Depends(require_password_current)):
    from models import Role
    role = db.query(Role).filter_by(id=role_id, is_system=False).first()
    if not role:
        raise HTTPException(404, "角色不存在")
    try:
        return grant_role_permission(db, actor, role.tenant_id, role_id,
                                     payload.get("permission_code"), payload.get("actor_password"))
    except GovernanceDenied as exc:
        raise HTTPException(403, str(exc)) from exc


@router.delete("/roles/{role_id}/permissions/{permission_code}")
def revoke_perm_api(role_id: int, permission_code: str, db: Session = Depends(get_db)):
    raise HTTPException(403, "权限撤销需专用治理流程")


# ---------------------------------------------------------------- 授权查询

@router.get("/tenants/{tenant_id}/users/{user_id}/permissions")
def user_permissions_api(tenant_id: int, user_id: int, db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    # BP-SEC-FIX-09：只能查自己，或平台管理员；且目标租户须为本租户（fail closed）。
    if not is_platform_admin(db, user.id):
        tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
        if user.id != user_id:
            raise HTTPException(403, "只能查询自己的权限")
    perms = permissions_of_user(db, tenant_id, user_id)
    return {
        "tenant_id": tenant_id,
        "user_id": user_id,
        "permissions": sorted(perms),
        "is_platform_admin": is_platform_admin(db, user_id),
    }


@router.get("/tenants/{tenant_id}/users/{user_id}/authorized")
def authorized_api(tenant_id: int, user_id: int,
                   perm: str = Query(...), db: Session = Depends(get_db),
                   user=Depends(require_password_current)):
    # BP-SEC-FIX-09：只能校验自己，或平台管理员。
    if not is_platform_admin(db, user.id):
        tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
        if user.id != user_id:
            raise HTTPException(403, "只能校验自己的权限")
    ok = has_permission(db, tenant_id, user_id, perm)
    return {"tenant_id": tenant_id, "user_id": user_id,
            "permission": perm, "allowed": ok}


def _role_pub(r) -> dict:
    return {"id": r.id, "code": r.code, "name": r.name,
            "tenant_id": r.tenant_id, "is_system": r.is_system,
            "description": r.description, "created_at": r.created_at}
