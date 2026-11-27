"""TASK-007 — 租户管理 API（Tenant / Organization / TenantUser / Membership / Resource）。

设计：
- 本路由挂在认证保护之下（main.py 统一挂载），所有端点要求登录。
- 本 TASK 范围：租户域数据与归属管理；RBAC 权限判定属 TASK-008，暂不实现。
- 跨租户访问一律经 tenant.py 的 assert_tenant_access / 租户过滤，默认拒绝。

端点：
    GET    /api/tenants                       列出租户
    POST   /api/tenants                       创建租户
    GET    /api/tenants/{tid}                 租户详情
    PATCH  /api/tenants/{tid}                 更新租户
    DELETE /api/tenants/{tid}                 删除租户
    GET    /api/tenants/{tid}/organizations   列出组织
    POST   /api/tenants/{tid}/organizations   创建组织
    POST   /api/tenants/{tid}/users           创建多租户用户
    POST   /api/tenants/{tid}/memberships     加入组织
    DELETE /api/memberships/{mid}             移除成员
    GET    /api/tenants/{tid}/memberships     列出成员（可 ?org_id=）
    POST   /api/tenants/{tid}/resources       资源归属绑定
    GET    /api/tenants/{tid}/resources       列出归属资源（可 ?type=）
    GET    /api/resources/{type}/{rid}/tenant 查询资源所属租户（隔离断言）
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from auth import require_password_current
from legacy_tenant_http import resolve_tenant_for_user
from governance import GovernanceDenied, provision_tenant_user, grant_tenant_role, require_governor
from rbac import is_platform_admin

from database import get_db
from models import Tenant
from tenant import (
    TenantError,
    TenantNotFoundError,
    TenantIsolationError,
    add_membership,
    assert_tenant_access,
    attach_resource,
    create_organization,
    create_tenant,
    create_tenant_user,
    delete_organization,
    delete_tenant,
    get_tenant,
    list_memberships,
    list_tenant_users,
    list_organizations,
    list_resources,
    list_tenants,
    remove_membership,
    update_tenant,
)

router = APIRouter(prefix="/api", tags=["tenant"])


def _audit(db: Session, tenant_id: int, actor, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 44：租户/组织/资源归属写审计（AuditLog 通道）。

    注意：**绝不在 detail 记录密码、令牌等敏感值**；仅记录变更字段名与业务坐标。
    """
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, actor),
                entity_id=entity_id, detail=detail)


def _platform_event(db: Session, action: str, actor, *, target_id: int | None = None,
                    reason: str = "") -> None:
    """平台级治理事件（GovernanceEvent，tenant_id 留空 → 不随租户级联消失）。

    用于「租户删除」这类**事后无法用 tenant_id 定位**的动作：AuditLog.tenant_id
    是非空外键，租户硬删除会连带清掉审计行，等于没记；GovernanceEvent 允许
    tenant_id=NULL，把被删租户 id 记在 target_id，证据得以存活。
    """
    from governance import _event
    _event(db, action, actor.id, tenant=None, target_id=target_id,
           reason=reason or "")


def _err(e: TenantError) -> HTTPException:
    """把租户域错误映射为 HTTP 错误。"""
    if isinstance(e, (TenantNotFoundError,)):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, TenantIsolationError):
        # 跨租户访问 = 资源不可见（返回 404 避免暴露存在性）
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    # 其余（编码冲突、参数错误、认证失败等）
    return HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------- 租户

@router.get("/tenants")
def list_tenant(db: Session = Depends(get_db)):
    return [_tenant_public(t) for t in list_tenants(db)]


@router.post("/tenants")
def create_tenant_api(payload: dict = Body(...), db: Session = Depends(get_db),
                      actor=Depends(require_password_current)):
    if not is_platform_admin(db, actor.id):
        raise HTTPException(403, "需要系统治理主体")
    try:
        t = create_tenant(
            db,
            code=payload.get("code", ""),
            name=payload.get("name", ""),
            description=payload.get("description", ""),
            status=payload.get("status", "active"),
        )
    except TenantError as e:
        raise _err(e)
    _audit(db, t.id, actor, entity_type="tenant", action="create",
           entity_id=t.id, detail=f"code={t.code}")
    return _tenant_public(t)


@router.get("/tenants/{tenant_id}")
def get_tenant_api(tenant_id: int, db: Session = Depends(get_db),
                   user=Depends(require_password_current)):
    # BP-SEC-FIX-09：非平台管理员必须是本租户成员；平台管理员保持跨租户可见。
    if not is_platform_admin(db, user.id):
        tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return _tenant_public(get_tenant(db, tenant_id))
    except TenantError as e:
        raise _err(e)


@router.patch("/tenants/{tenant_id}")
def update_tenant_api(tenant_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                      actor=Depends(require_password_current)):
    if not is_platform_admin(db, actor.id):
        raise HTTPException(403, "需要系统治理主体")
    try:
        t = update_tenant(
            db,
            tenant_id,
            name=payload.get("name"),
            description=payload.get("description"),
            status=payload.get("status"),
        )
    except TenantError as e:
        raise _err(e)
    _audit(db, tenant_id, actor, entity_type="tenant", action="update",
           entity_id=tenant_id,
           detail=",".join(k for k in ("name", "description", "status") if k in payload))
    return _tenant_public(t)


@router.delete("/tenants/{tenant_id}")
def delete_tenant_api(tenant_id: int, db: Session = Depends(get_db),
                      actor=Depends(require_password_current)):
    if not is_platform_admin(db, actor.id):
        raise HTTPException(403, "需要系统治理主体")
    try:
        get_tenant(db, tenant_id)
        # 先写平台级事件（tenant_id=NULL 存活），再硬删除（cascade）
        _platform_event(db, "tenant.deleted", actor, target_id=tenant_id,
                        reason="平台管理员删除租户")
        db.commit()
        delete_tenant(db, tenant_id)
    except TenantError as e:
        raise _err(e)
    return {"ok": True}


# ---------------------------------------------------------------- 组织

@router.get("/tenants/{tenant_id}/organizations")
def list_org_api(tenant_id: int, db: Session = Depends(get_db),
                 user=Depends(require_password_current)):
    # BP-SEC-FIX-09：非平台管理员必须是本租户成员。
    if not is_platform_admin(db, user.id):
        tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        get_tenant(db, tenant_id)
    except TenantError as e:
        raise _err(e)
    return [_org_public(o) for o in list_organizations(db, tenant_id)]


@router.post("/tenants/{tenant_id}/organizations")
def create_org_api(tenant_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                   actor=Depends(require_password_current)):
    try:
        require_governor(db, actor, tenant_id, payload.get("actor_password"))
    except GovernanceDenied as exc:
        raise HTTPException(403, str(exc)) from exc
    try:
        o = create_organization(
            db,
            tenant_id,
            code=payload.get("code", ""),
            name=payload.get("name", ""),
            description=payload.get("description", ""),
            status=payload.get("status", "active"),
        )
    except TenantError as e:
        raise _err(e)
    _audit(db, tenant_id, actor, entity_type="organization", action="create",
           entity_id=o.id, detail=f"code={o.code}")
    return _org_public(o)


@router.delete("/organizations/{org_id}")
def delete_org_api(org_id: int, db: Session = Depends(get_db)):
    raise HTTPException(403, "组织删除需专用治理流程")
    try:
        delete_organization(db, org_id)
    except TenantError as e:
        raise _err(e)
    return {"ok": True}


# ---------------------------------------------------------------- 用户 & 成员

@router.post("/tenants/{tenant_id}/users")
def create_tu_api(tenant_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                  actor=Depends(require_password_current)):
    try:
        return provision_tenant_user(db, actor, tenant_id, payload.get("user_id"),
                                     payload.get("actor_password"), payload.get("password"))
    except GovernanceDenied as exc:
        raise HTTPException(403, str(exc)) from exc


@router.get("/tenants/{tenant_id}/users")
def list_tu_api(tenant_id: int, db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    # BP-SEC-FIX-09：非平台管理员必须是本租户成员。
    if not is_platform_admin(db, user.id):
        tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        users = list_tenant_users(db, tenant_id)
    except TenantError as e:
        raise _err(e)
    return [_tu_public(u) for u in users]


@router.post("/tenants/{tenant_id}/memberships")
def add_membership_api(tenant_id: int, payload: dict = Body(...), db: Session = Depends(get_db),
                       actor=Depends(require_password_current)):
    from models import Role
    role = db.query(Role).filter_by(tenant_id=tenant_id, is_system=False,
                                    code=payload.get("role_code")).first()
    if role is None:
        raise HTTPException(403, "仅可分配目标租户已批准的角色")
    try:
        return grant_tenant_role(db, actor, tenant_id, payload.get("user_id"),
                                 role.id, payload.get("actor_password"))
    except GovernanceDenied as exc:
        raise HTTPException(403, str(exc)) from exc


@router.get("/tenants/{tenant_id}/memberships")
def list_membership_api(tenant_id: int, org_id: int | None = Query(default=None),
                        db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    # BP-SEC-F2-03（E8）：成员关系列表按租户隔离，调用方必须是该租户成员。
    # 此前仅依赖路由级登录认证，任意已登录用户可枚举任意 tenant_id 的成员与角色映射。
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        rows = list_memberships(db, tenant_id, org_id)
    except TenantError as e:
        raise _err(e)
    return [_membership_public(m) for m in rows]


@router.delete("/memberships/{membership_id}")
def remove_membership_api(membership_id: int, db: Session = Depends(get_db)):
    raise HTTPException(403, "角色撤销需专用治理流程")


# ---------------------------------------------------------------- 资源归属

@router.post("/tenants/{tenant_id}/resources")
def attach_resource_api(tenant_id: int, payload: dict = Body(...),
                        db: Session = Depends(get_db),
                        actor=Depends(require_password_current)):
    # BP-SEC-F2-05（F-06-01）：资源归属是租户域写操作，必须先证明调用方属于目标租户。
    # 请求路径中的 tenant_id 只是「选择项」，成员关系只信服务端会话推导（非成员 404）。
    tenant_id = resolve_tenant_for_user(db, actor.id, tenant_id)
    try:
        ro = attach_resource(
            db,
            tenant_id,
            resource_type=payload.get("resource_type", ""),
            resource_id=payload.get("resource_id"),
            owner_user_id=payload.get("owner_user_id"),
        )
    except TenantError as e:
        raise _err(e)
    _audit(db, tenant_id, actor, entity_type="tenant_resource", action="attach",
           entity_id=getattr(ro, "id", None),
           detail=f"{payload.get('resource_type')}:{payload.get('resource_id')}")
    return _ro_public(ro)


@router.get("/tenants/{tenant_id}/resources")
def list_resource_api(tenant_id: int, resource_type: str | None = Query(default=None),
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    # BP-SEC-FIX-09：非平台管理员必须是本租户成员。
    if not is_platform_admin(db, user.id):
        tenant_id = resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        get_tenant(db, tenant_id)
    except TenantError as e:
        raise _err(e)
    return [_ro_public(ro) for ro in list_resources(db, tenant_id, resource_type)]


@router.get("/resources/{resource_type}/{resource_id}/tenant")
def resource_tenant_api(resource_type: str, resource_id: int, db: Session = Depends(get_db)):
    """查询某资源所属租户；未归属返回 404（不暴露存在性）。"""
    try:
        from tenant import tenant_of_resource
        tid = tenant_of_resource(db, resource_type, resource_id)
    except TenantError as e:
        raise _err(e)
    if tid is None:
        raise HTTPException(status_code=404, detail="资源不存在或未归属")
    return {"resource_type": resource_type, "resource_id": resource_id, "tenant_id": tid}


# ---------------------------------------------------------------- 序列化

def _tenant_public(t: Tenant) -> dict:
    return {
        "id": t.id, "code": t.code, "name": t.name,
        "description": t.description, "status": t.status, "created_at": t.created_at,
    }


def _org_public(o) -> dict:
    return {"id": o.id, "tenant_id": o.tenant_id, "code": o.code, "name": o.name,
            "description": o.description, "status": o.status, "created_at": o.created_at}


def _tu_public(u) -> dict:
    return {"id": u.id, "tenant_id": u.tenant_id, "username": u.username, "name": u.name,
            "title": u.title, "email": u.email, "status": u.status, "created_at": u.created_at}


def _membership_public(m) -> dict:
    return {"id": m.id, "tenant_id": m.tenant_id, "organization_id": m.organization_id,
            "user_id": m.user_id, "role_code": m.role_code, "joined_at": m.joined_at}


def _ro_public(ro) -> dict:
    return {"id": ro.id, "tenant_id": ro.tenant_id, "resource_type": ro.resource_type,
            "resource_id": ro.resource_id, "owner_user_id": ro.owner_user_id,
            "created_at": ro.created_at}


@router.get("/me/tenants")
def my_tenants(user=Depends(require_password_current), db: Session = Depends(get_db)):
    """当前登录用户可访问的租户（供前端租户切换器使用）。

    只返回本人确有成员关系的租户；**不做任何权限授予** —— 具体操作仍逐请求
    走 ``resolve_tenant_for_user`` + RBAC 校验。
    """
    from legacy_tenant_http import tenant_ids_for_user
    from models import Tenant

    ids = tenant_ids_for_user(db, user.id)
    rows = (db.query(Tenant).filter(Tenant.id.in_(ids)).order_by(Tenant.id).all()
            if ids else [])
    return {"tenants": [{"id": t.id, "code": t.code, "name": t.name} for t in rows]}
