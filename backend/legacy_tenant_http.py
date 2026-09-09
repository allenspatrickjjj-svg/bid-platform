"""Authenticated legacy HTTP tenant selection."""
import sqlalchemy as sa
from sqlalchemy.orm import Session
from fastapi import Depends, Header, HTTPException
from database import get_db
from auth import require_password_current
from legacy_tenant_access import bind_tenant

def require_legacy_tenant(
    user=Depends(require_password_current), db: Session=Depends(get_db),
    requested: int | None=Header(default=None, alias="X-Tenant-ID"),
):
    from models import LegacyUserMembership, Tenant
    allowed = list(db.execute(sa.select(LegacyUserMembership.tenant_id)
        .join(Tenant, Tenant.id == LegacyUserMembership.tenant_id)
        .where(LegacyUserMembership.user_id == user.id, Tenant.status == "active")).scalars())
    if requested is None:
        if len(allowed) != 1:
            raise HTTPException(403, "缺少唯一有效的租户成员关系，请指定已授权租户")
        requested = allowed[0]
    if requested not in allowed:
        raise HTTPException(404, "租户或资源不存在")
    bind_tenant(db, requested)
    try:
        yield requested
    finally:
        db.info.pop("legacy_tenant_id", None)
