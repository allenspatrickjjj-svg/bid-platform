"""TASK-V1.3.0-Wave-1 — ONE minimal shared canonical project access/resolution authority.

权威收敛红线（§3/§5）：
- canonical 业务路径以 ``BizProject`` / ``biz_projects`` 为唯一项目权威。
- 禁止任何路径 resurrect legacy ``Project`` / ``projects`` 作为 canonical 业务权威；
  禁止双写；禁止创建 shadow Project 行；禁止创建第二项目权威。

概念链（服务端推导，绝不信任客户端 tenant/role/actor）：
    Authenticated User
      → Tenant membership (LegacyUserMembership)
      → tenant_ids_for_user
      → BizProject.tenant_id ∈ user_tenant_ids
      → Resource.

安全语义：
- 仅用服务端可信租户集合（基于 LegacyUserMembership）过滤，
  绝不推断 ``User.id == TenantUser.id``，绝不采信客户端 tenant。
- 不存在或跨租户统一返回 404，绝不泄露项目存在性（跨租户 DENY）。
- 不要求、不创建 legacy ``Project`` 行。
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from legacy_tenant_http import tenant_ids_for_user
from models import BizProject


def resolve_biz_project_for_user(db: Session, user, project_id: int) -> BizProject:
    """以会话用户为入口解析 canonical BizProject（跨租户隔离、fail-closed）。

    返回 ``BizProject`` 实例；不存在或跨租户统一抛 404（不泄露存在性）。
    """
    user_tenant_ids = set(tenant_ids_for_user(db, user.id))
    if not user_tenant_ids:
        raise HTTPException(403, "用户无任何有效租户成员关系")
    project = (
        db.query(BizProject)
        .filter(BizProject.id == project_id, BizProject.tenant_id.in_(user_tenant_ids))
        .first()
    )
    if project is None:
        # 跨租户或不存在 → 404，绝不泄露存在性（跨租户 DENY）。
        raise HTTPException(404, "项目不存在或不属于当前租户")
    return project


def require_biz_project(db: Session, tenant_id: int, project_id: int) -> BizProject:
    """以已解析的租户为入口解析 canonical BizProject（供 v11 等已持有 tenant_id 的路径）。

    跨租户或不存在统一 404（fail-closed），不泄露存在性，不要求 legacy ``Project`` 行。
    """
    project = db.query(BizProject).filter(BizProject.id == project_id).first()
    if project is None:
        raise HTTPException(404, "项目不存在或不属于当前租户")
    if project.tenant_id != tenant_id:
        raise HTTPException(404, "项目不存在或不属于当前租户")
    return project
