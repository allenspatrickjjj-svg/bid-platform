"""TASK-007 — 租户域服务层（Tenant / Organization / TenantUser / Membership / Resource Ownership）。

职责：
- 租户 / 组织 / 多租户用户 / 成员身份的 CRUD。
- 资源归属（ResourceOwnership）：把任意业务资源挂到某个租户下。
- Tenant Data Isolation：所有租户资源访问必须显式携带 tenant_id，
  跨租户访问默认拒绝（TenantIsolationError）。

设计约束（与 docs/task-roadmap.md TASK-007 对齐）：
- 不修改历史 users / projects 等表结构，仅通过 ResourceOwnership 关联表达归属。
- TenantUser 与历史 User 独立并行，供后续 TASK（RBAC / 业务域）演进使用。
- 本 TASK 不实现 RBAC 权限判断（TASK-008 范围），只实现租户归属与隔离边界。
- 任何跨租户读取 / 写入 / 删除必须经 assert_tenant_access()，否则抛 TenantIsolationError。

注意：本模块是服务层，不含 HTTP 依赖；FastAPI 依赖（TenantScope）在
routers/tenant.py 或 auth 扩展中提供。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database import serialize
from models import (
    Membership,
    Organization,
    ResourceOwnership,
    Tenant,
    TenantUser,
)
from auth import hash_password, verify_password


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class TenantError(Exception):
    """租户域基础错误。"""


class TenantNotFoundError(TenantError):
    """租户不存在。"""


class TenantIsolationError(TenantError):
    """跨租户访问被拒绝（Tenant Data Isolation 红线）。"""


class TenantUserNotFoundError(TenantError):
    """多租户用户不存在。"""


class OrganizationNotFoundError(TenantError):
    """组织不存在。"""


class DuplicateCodeError(TenantError):
    """唯一编码冲突（租户 code / 组织 code / 用户名）。"""


class AuthenticationError(TenantError):
    """租户用户认证失败。"""


# ----------------------------------------------------------------------
# 资源类型常量（ResourceOwnership.resource_type 取值）
# ----------------------------------------------------------------------

RESOURCE_TYPES = {"project", "document"}


def register_resource_type(resource_type: str) -> None:
    """允许新增的资源类型。默认支持 project / document，可按业务域扩展。"""
    RESOURCE_TYPES.add(resource_type)


# ----------------------------------------------------------------------
# 序列化助手
# ----------------------------------------------------------------------

def _tenant_dict(t: Tenant) -> dict:
    return serialize(t)


def _org_dict(o: Organization) -> dict:
    return serialize(o)


def _tu_dict(u: TenantUser) -> dict:
    d = serialize(u)
    d.pop("password_hash", None)          # 绝不外泄口令哈希
    return d


def _membership_dict(m: Membership) -> dict:
    return serialize(m)


# ----------------------------------------------------------------------
# 租户
# ----------------------------------------------------------------------

def create_tenant(db: Session, code: str, name: str, description: str = "",
                  status: str = "active") -> Tenant:
    code = (code or "").strip()
    name = (name or "").strip()
    if not code or not name:
        raise TenantError("租户编码与名称不能为空")
    if db.query(Tenant).filter(Tenant.code == code).first():
        raise DuplicateCodeError(f"租户编码已存在: {code}")
    t = Tenant(code=code, name=name, description=description, status=status or "active")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def get_tenant(db: Session, tenant_id: int) -> Tenant:
    t = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not t:
        raise TenantNotFoundError(f"租户不存在: {tenant_id}")
    return t


def get_tenant_by_code(db: Session, code: str) -> Tenant | None:
    return db.query(Tenant).filter(Tenant.code == code).first()


def list_tenants(db: Session) -> list[Tenant]:
    return db.query(Tenant).order_by(Tenant.id).all()


def update_tenant(db: Session, tenant_id: int, name: str | None = None,
                  description: str | None = None, status: str | None = None) -> Tenant:
    t = get_tenant(db, tenant_id)
    if name is not None:
        if not (name or "").strip():
            raise TenantError("租户名称不能为空")
        t.name = name.strip()
    if description is not None:
        t.description = description
    if status is not None:
        t.status = status
    db.commit()
    db.refresh(t)
    return t


def delete_tenant(db: Session, tenant_id: int) -> None:
    t = get_tenant(db, tenant_id)
    db.delete(t)          # cascade 删除其组织 / 成员 / 归属
    db.commit()


# ----------------------------------------------------------------------
# 组织
# ----------------------------------------------------------------------

def create_organization(db: Session, tenant_id: int, code: str, name: str,
                        description: str = "", status: str = "active") -> Organization:
    code = (code or "").strip()
    name = (name or "").strip()
    if not code or not name:
        raise TenantError("组织编码与名称不能为空")
    get_tenant(db, tenant_id)   # 校验租户存在
    if db.query(Organization).filter(Organization.code == code).first():
        raise DuplicateCodeError(f"组织编码已存在: {code}")
    o = Organization(tenant_id=tenant_id, code=code, name=name,
                     description=description, status=status or "active")
    db.add(o)
    db.commit()
    db.refresh(o)
    return o


def get_organization(db: Session, org_id: int) -> Organization:
    o = db.query(Organization).filter(Organization.id == org_id).first()
    if not o:
        raise OrganizationNotFoundError(f"组织不存在: {org_id}")
    return o


def list_organizations(db: Session, tenant_id: int) -> list[Organization]:
    """列出某租户下的全部组织（租户隔离）。"""
    return (db.query(Organization)
            .filter(Organization.tenant_id == tenant_id)
            .order_by(Organization.id).all())


def delete_organization(db: Session, org_id: int) -> None:
    o = get_organization(db, org_id)
    db.delete(o)
    db.commit()


# ----------------------------------------------------------------------
# 多租户用户 & 成员身份
# ----------------------------------------------------------------------

def create_tenant_user(db: Session, tenant_id: int, username: str, password: str,
                       name: str = "", title: str = "", email: str = "") -> TenantUser:
    username = (username or "").strip()
    if not username:
        raise TenantError("用户名不能为空")
    if not password:
        raise TenantError("密码不能为空")
    get_tenant(db, tenant_id)
    if db.query(TenantUser).filter(TenantUser.username == username).first():
        raise DuplicateCodeError(f"用户名已存在: {username}")
    u = TenantUser(
        tenant_id=tenant_id,
        username=username,
        name=name or username,
        title=title,
        email=email,
        password_hash=hash_password(password),
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def get_tenant_user(db: Session, user_id: int) -> TenantUser:
    u = db.query(TenantUser).filter(TenantUser.id == user_id).first()
    if not u:
        raise TenantUserNotFoundError(f"用户不存在: {user_id}")
    return u


def list_tenant_users(db: Session, tenant_id: int) -> list[TenantUser]:
    """列出某租户下的全部多租户用户（TenantUser），按 id 升序。"""
    get_tenant(db, tenant_id)
    return (
        db.query(TenantUser)
        .filter(TenantUser.tenant_id == tenant_id)
        .order_by(TenantUser.id)
        .all()
    )


def authenticate_tenant_user(db: Session, username: str, password: str) -> TenantUser:
    u = db.query(TenantUser).filter(TenantUser.username == username).first()
    if not u or not verify_password(password, u.password_hash):
        raise AuthenticationError("用户名或密码错误")
    if u.status != "active":
        raise AuthenticationError("账号已停用")
    return u


def add_membership(db: Session, tenant_id: int, org_id: int, user_id: int,
                   role_code: str = "member") -> Membership:
    """把用户加入某组织（成员归属其所属租户）。"""
    get_tenant(db, tenant_id)
    o = get_organization(db, org_id)
    if o.tenant_id != tenant_id:
        raise TenantIsolationError("组织不属于指定租户，拒绝跨租户绑定")
    u = get_tenant_user(db, user_id)
    if u.tenant_id != tenant_id:
        raise TenantIsolationError("用户不属于指定租户，拒绝跨租户绑定")
    dup = (db.query(Membership)
           .filter(Membership.tenant_id == tenant_id,
                   Membership.organization_id == org_id,
                   Membership.user_id == user_id)
           .first())
    if dup:
        raise TenantError("该用户已在此组织中")
    m = Membership(tenant_id=tenant_id, organization_id=org_id,
                   user_id=user_id, role_code=role_code or "member")
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def remove_membership(db: Session, membership_id: int) -> None:
    m = db.query(Membership).filter(Membership.id == membership_id).first()
    if not m:
        raise TenantError("成员身份不存在")
    db.delete(m)
    db.commit()


def list_memberships(db: Session, tenant_id: int, org_id: int | None = None) -> list[Membership]:
    """列出某租户下的成员（可限定组织）。"""
    q = db.query(Membership).filter(Membership.tenant_id == tenant_id)
    if org_id is not None:
        o = get_organization(db, org_id)
        if o.tenant_id != tenant_id:
            raise TenantIsolationError("组织不属于指定租户，拒绝跨租户访问")
        q = q.filter(Membership.organization_id == org_id)
    return q.order_by(Membership.id).all()


# ----------------------------------------------------------------------
# 资源归属 & Tenant Data Isolation
# ----------------------------------------------------------------------

def attach_resource(db: Session, tenant_id: int, resource_type: str,
                    resource_id: int, owner_user_id: int | None = None) -> ResourceOwnership:
    """把某业务资源挂到指定租户下（资源归属）。"""
    if resource_type not in RESOURCE_TYPES:
        raise TenantError(f"未知资源类型: {resource_type}")
    get_tenant(db, tenant_id)
    dup = (db.query(ResourceOwnership)
           .filter(ResourceOwnership.resource_type == resource_type,
                   ResourceOwnership.resource_id == resource_id)
           .first())
    if dup:
        raise TenantError("该资源已被归属到某租户")
    ro = ResourceOwnership(tenant_id=tenant_id, resource_type=resource_type,
                           resource_id=resource_id, owner_user_id=owner_user_id)
    db.add(ro)
    db.commit()
    db.refresh(ro)
    return ro


def tenant_of_resource(db: Session, resource_type: str, resource_id: int) -> int | None:
    """返回某资源所属的租户 id；未归属返回 None。"""
    ro = (db.query(ResourceOwnership)
          .filter(ResourceOwnership.resource_type == resource_type,
                  ResourceOwnership.resource_id == resource_id)
          .first())
    return ro.tenant_id if ro else None


def assert_tenant_access(db: Session, tenant_id: int, resource_type: str,
                         resource_id: int) -> None:
    """【隔离红线】校验当前租户是否有权访问某资源。

    规则：
    1. 资源未归属 → 拒绝（资源必须显式归属到租户才可访问）。
    2. 资源归属的租户 != 当前 tenant_id → 拒绝。
    """
    actual = tenant_of_resource(db, resource_type, resource_id)
    if actual is None:
        raise TenantIsolationError(
            f"资源未归属租户，拒绝访问: {resource_type}:{resource_id}")
    if actual != tenant_id:
        raise TenantIsolationError(
            f"跨租户访问被拒绝: 资源属于租户 {actual}，当前租户 {tenant_id}")


def list_resources(db: Session, tenant_id: int,
                   resource_type: str | None = None) -> list[ResourceOwnership]:
    q = db.query(ResourceOwnership).filter(ResourceOwnership.tenant_id == tenant_id)
    if resource_type:
        q = q.filter(ResourceOwnership.resource_type == resource_type)
    return q.order_by(ResourceOwnership.id).all()
