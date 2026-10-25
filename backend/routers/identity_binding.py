"""身份桥绑定签发 / 撤销与审计的 HTTP 面（收口 V1.0-51/52 服务层）。

POST /api/tenants/{tenant_id}/identity-bindings            签发绑定
POST /api/tenants/{tenant_id}/identity-bindings/revoke     撤销绑定
GET  /api/tenants/{tenant_id}/identity-bindings/events     绑定审计事件（只读）

为什么需要本模块
----------------
``identity_binding.py`` 是唯一允许写 ``LegacyUserMembership.tenant_user_id`` 的通道，
但此前**没有任何 HTTP 暴露面**：真实部署中该列恒为 NULL → ``resolve_principal`` 恒 None
→ ``/api/agents/*`` 恒 403，Agent 对话 / 人工确认 / 工作流工具链在生产上无法启用。
本模块把既有服务层（授权 + 重新认证 + 审计）接到 HTTP 边界，**不新增任何授权规则**。

安全约束（与服务端一致，HTTP 侧不再放宽）
------------------------------------------
- 操作者身份一律取自**服务端会话**（``require_password_current``），
  忽略请求体中的任何操作者字段（actor_user_id 等），杜绝伪造签发者；
- 请求体中的 ``actor_password`` 是**重新认证凭证**（服务层校验），不是身份字段；
- 路径 ``tenant_id`` 必须等于会话租户，跨租户一律 404（fail closed，不泄露存在性）；
- 服务层已强制：管理员角色 + 目标租户成员 + 口令正确 + **禁止自我签发** + 冲突检测，
  每次签发/撤销向 ``identity_binding_events`` 追加一行（append-only）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from auth import require_password_current
from database import get_db
from models import LegacyUserMembership, TenantUser, User
from identity_binding import (
    IdentityBindingConflictError,
    IdentityBindingError,
    IdentityBindingNotAllowedError,
    IdentityBindingNotFoundError,
    bind_principal,
    binding_events,
    revoke_binding,
)
from legacy_tenant_http import require_legacy_tenant

router = APIRouter(prefix="/api", tags=["identity-binding"])

MAX_EVENT_LIMIT = 200


def _map_error(exc: Exception) -> HTTPException:
    """服务层错误 → HTTP 语义（fail closed，不泄露内部细节）。"""
    if isinstance(exc, IdentityBindingNotAllowedError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, IdentityBindingNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, IdentityBindingConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, IdentityBindingError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="身份绑定请求未通过服务端校验")


def _body(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return payload


@router.post("/tenants/{tenant_id}/identity-bindings")
def bind_identity_api(
    tenant_id: int,
    payload: Any = Body(default=None),
    session_tenant: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """把目标用户在本租户的成员关系绑定到指定 TenantUser（绑定本身不授予权限）。"""
    if session_tenant != tenant_id:
        # 跨租户一律 404（与 require_legacy_tenant 一致，不泄露租户存在性）
        raise HTTPException(status_code=404, detail="租户或资源不存在")
    body = _body(payload)
    try:
        out = bind_principal(
            db,
            user_id=body.get("user_id"),
            tenant_id=tenant_id,
            tenant_user_id=body.get("tenant_user_id"),
            actor_user_id=user.id,
            actor_password=body.get("actor_password"),
            reason=body.get("reason"),
        )
        # Phase 48：身份绑定（安全相关）→ 治理事件留痕；不记凭据/口令
        from governance import _event
        _event(db, "identity.bound", user.id, tenant=tenant_id,
               target=payload.get("user_id"), reason=f"binding={getattr(out, 'binding_id', '-')}")
        db.commit()
        return out
    except (IdentityBindingError,) as exc:
        raise _map_error(exc) from exc


@router.post("/tenants/{tenant_id}/identity-bindings/revoke")
def revoke_identity_api(
    tenant_id: int,
    payload: Any = Body(default=None),
    session_tenant: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """撤销绑定：清空当前绑定与溯源，历史事件保留（撤销只会降低权限）。"""
    if session_tenant != tenant_id:
        raise HTTPException(status_code=404, detail="租户或资源不存在")
    body = _body(payload)
    try:
        out = revoke_binding(
            db,
            user_id=body.get("user_id"),
            tenant_id=tenant_id,
            actor_user_id=user.id,
            actor_password=body.get("actor_password"),
            reason=body.get("reason"),
        )
        # Phase 48：身份解绑（安全相关）→ 治理事件留痕
        from governance import _event
        _event(db, "identity.revoked", user.id, tenant=tenant_id,
               target=payload.get("user_id"), reason="revoked")
        db.commit()
        return out
    except IdentityBindingError as exc:
        raise _map_error(exc) from exc


@router.get("/tenants/{tenant_id}/identity-bindings/events")
def binding_events_api(
    tenant_id: int,
    user_id: int | None = Query(default=None),
    limit: int = Query(default=50),
    session_tenant: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """读取本租户的身份绑定审计事件（只读，按时间正序）。"""
    if session_tenant != tenant_id:
        raise HTTPException(status_code=404, detail="租户或资源不存在")
    size = limit if isinstance(limit, int) and 0 < limit <= MAX_EVENT_LIMIT else 50
    return {
        "tenant_id": tenant_id,
        "count": 0,
        "events": binding_events(db, user_id=user_id, tenant_id=tenant_id, limit=size),
    }


@router.get("/tenants/{tenant_id}/identity-bindings")
def list_bindings_api(
    tenant_id: int,
    session_tenant: int = Depends(require_legacy_tenant),
    user=Depends(require_password_current),
    db: Session = Depends(get_db),
):
    """读取本租户每个 LegacyUser 成员关系的当前绑定状态（只读）。

    返回每个成员关系：user_id / username / name / role / 当前 tenant_user_id
    （None 表示未绑定）/ 绑定溯源（bound_at / bound_by）。不暴露任何可写路径。
    """
    if session_tenant != tenant_id:
        raise HTTPException(status_code=404, detail="租户或资源不存在")
    rows = (
        db.query(LegacyUserMembership, User)
        .join(User, User.id == LegacyUserMembership.user_id)
        .filter(LegacyUserMembership.tenant_id == tenant_id)
        .order_by(User.id)
        .all()
    )
    bindings = []
    for m, u in rows:
        principal = None
        if m.tenant_user_id is not None:
            principal = (
                db.query(TenantUser).filter(TenantUser.id == m.tenant_user_id).first()
            )
        bindings.append(
            {
                "user_id": u.id,
                "username": u.username,
                "name": u.name,
                "role": u.role,
                "tenant_user_id": m.tenant_user_id,
                "tenant_user_username": principal.username if principal else None,
                "bound_at": m.bridge_bound_at,
                "bound_by": m.bridge_bound_by,
            }
        )
    return {"tenant_id": tenant_id, "count": len(bindings), "bindings": bindings}
