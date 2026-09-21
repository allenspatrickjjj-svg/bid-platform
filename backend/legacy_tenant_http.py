"""Authenticated legacy HTTP tenant selection."""
import sqlalchemy as sa
from sqlalchemy.orm import Session
from fastapi import Depends, Header, HTTPException
from database import get_db
from auth import require_password_current
from legacy_tenant_access import bind_tenant


def tenant_ids_for_user(db: Session, user_id: int) -> list:
    """已认证用户在「已激活租户」下的成员关系。

    【服务端唯一可信来源】返回列表只由服务端会话 ``user_id`` 推导，
    与请求体 / 查询参数无关，杜绝客户端声明租户身份。
    """
    from models import LegacyUserMembership, Tenant
    return list(db.execute(sa.select(LegacyUserMembership.tenant_id)
        .join(Tenant, Tenant.id == LegacyUserMembership.tenant_id)
        .where(LegacyUserMembership.user_id == user_id, Tenant.status == "active")).scalars())


def resolve_tenant_for_user(db: Session, user_id: int, requested):
    """把「用户请求的租户」校验为「该用户确实所属的租户」（fail closed）。

    - 未指定且仅有一个可选租户 → 取之；无成员关系或不唯一 → 403；
    - 指定但不属于该用户 → 404（不泄露租户存在性，与 require_legacy_tenant 一致）。

    用于请求体携带 tenant_id 的历史端点：请求体只能作为「选择项」，
    绝不能作为「身份证明」。
    """
    allowed = tenant_ids_for_user(db, user_id)
    try:
        requested_int = int(requested) if requested is not None else None
    except (TypeError, ValueError):
        requested_int = None
    if requested_int is None:
        if len(allowed) != 1:
            raise HTTPException(403, "缺少唯一有效的租户成员关系，请指定已授权租户")
        return allowed[0]
    if requested_int not in allowed:
        raise HTTPException(404, "租户或资源不存在")
    return requested_int


def require_legacy_tenant(
    user=Depends(require_password_current), db: Session=Depends(get_db),
    requested: int | None=Header(default=None, alias="X-Tenant-ID"),
):
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    bind_tenant(db, tenant_id)
    try:
        yield tenant_id
    finally:
        db.info.pop("legacy_tenant_id", None)
