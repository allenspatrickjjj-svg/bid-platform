"""Phase 28 Human Gate — 测试装置：构造【已认证 + 已绑定 Identity Bridge + 已授权】的人类主体。

仅用于测试装置，不参与生产代码路径。严格遵循冻结原则：

- ``User.id != TenantUser.id``：两个主键空间独立，禁止按数字相等互相猜测；
- 绑定必须**显式**写入 ``LegacyUserMembership.tenant_user_id``，
  禁止按用户名 / email / 名称推断；
- 权限只能通过「租户自定义角色 + Membership(role_code)」授予，
  绝不使用系统级角色（``is_system=True``）绕过授权。

提供两个可控开关用于负向测试：
- ``bind=False``  → 只建成员关系但**不绑定**身份桥（模拟未绑定主体）；
- ``grant=False`` → 已绑定但不授予 ``review.accept``（模拟权限不足）。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from models import (
    User,
    TenantUser,
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
)
from auth import hash_password
import rbac as rbac_service


HUMAN_ACCEPT_PERMISSION = "review.accept"
KNOWLEDGE_DEPOSIT_PERMISSION = "knowledge.deposit"
REVIEWER_ROLE = "reviewer"


def _get_or_create_org(db: Session, tenant_id: int):
    org = (db.query(Organization)
           .filter(Organization.tenant_id == tenant_id)
           .first())
    if org is None:
        org = Organization(tenant_id=tenant_id,
                           code=f"org-{tenant_id}",
                           name=f"组织{tenant_id}")
        db.add(org)
        db.flush()
    return org


def grant_review_permission(db: Session, tenant_id: int, tenant_user,
                            permission: str = HUMAN_ACCEPT_PERMISSION):
    """给 TenantUser 授予权限：组织 + 租户自定义角色 + Membership(role_code)。"""
    rbac_service.ensure_system_rbac(db)          # 确保 Permission 行存在
    org = _get_or_create_org(db, tenant_id)

    role = (db.query(Role)
            .filter(Role.is_system.is_(False),
                    Role.tenant_id == tenant_id,
                    Role.code == REVIEWER_ROLE)
            .first())
    if role is None:
        role = rbac_service.create_role(db, tenant_id, REVIEWER_ROLE, "评审员")
    try:
        rbac_service.assign_permission_to_role(db, role.id, permission)
    except rbac_service.RbacError:
        pass                                     # 权限已存在，幂等跳过

    mem = (db.query(Membership)
           .filter(Membership.tenant_id == tenant_id,
                   Membership.user_id == tenant_user.id)
           .first())
    if mem is None:
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=tenant_user.id, role_code=REVIEWER_ROLE))
    else:
        mem.role_code = REVIEWER_ROLE
    db.flush()
    return role


def grant_knowledge_deposit_permission(db: Session, tenant_id: int, tenant_user,
                                       permission: str = KNOWLEDGE_DEPOSIT_PERMISSION):
    """给 TenantUser 授予 knowledge.deposit 权限（Knowledge Deposit Gate）。"""
    return grant_review_permission(db, tenant_id, tenant_user, permission=permission)


def make_human_principal(db: Session, tenant, username: str = "reviewer1",
                         bind: bool = True, grant: bool = True):
    """构造已认证 User（+可选绑定 TenantUser +可选授权）。

    返回 ``(user_id, tenant_user)``；``user_id`` 即服务端 principal_user_id。
    """
    user = db.query(User).filter(User.username == username).first()
    if user is None:
        user = User(username=username, name=username, role="member",
                    password_hash=hash_password("123456"), title="评审员")
        db.add(user)
        db.flush()

    tu_username = f"{username}#t{tenant.id}"
    tu = (db.query(TenantUser)
          .filter(TenantUser.username == tu_username)
          .first())
    if tu is None:
        tu = TenantUser(tenant_id=tenant.id, username=tu_username,
                        name=username, password_hash=hash_password("123456"),
                        status="active", title="评审员")
        db.add(tu)
        db.flush()

    m = (db.query(LegacyUserMembership)
         .filter(LegacyUserMembership.user_id == user.id,
                 LegacyUserMembership.tenant_id == tenant.id)
         .first())
    if m is None:
        m = LegacyUserMembership(user_id=user.id, tenant_id=tenant.id,
                                 role_code="member")
        db.add(m)
        db.flush()

    if bind:
        # 显式绑定（服务端权威），绝不按用户名/数字相等猜测
        m.tenant_user_id = tu.id
        m.bridge_bound_at = "2026-01-01 00:00"
        m.bridge_bound_by = user.id
        db.flush()
        if grant:
            grant_review_permission(db, tenant.id, tu)

    db.commit()
    return user.id, tu
