"""认证与用户管理路由。

- POST /api/auth/login    登录（返回 token + 用户信息）
- POST /api/auth/logout   登出（销毁 token）
- POST /api/auth/refresh  显式续期当前会话（滑动续期之外的人工保活通道）
- GET  /api/auth/me       当前用户信息
- POST /api/auth/change-password  自助修改密码（首登/被重置强制时唯一可达的写通道）
- GET  /api/auth/users    用户列表（admin）
- POST /api/auth/users    新建用户（admin）
- PATCH /api/auth/users/{id}   更新用户（admin，可重置密码）
- DELETE /api/auth/users/{id}  删除用户（admin，不能删自己）
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from auth import (
    create_session, destroy_session, extend_session, get_current_user,
    hash_password, purge_expired_sessions, require_admin, session_expiry_of,
    user_public, verify_password,
    TOKEN_HEADER,
)
from database import get_db
from login_rate_limit import (
    check_login_allowed, clear_login_failures, record_login_failure,
)
from models import SessionToken, User

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _security_event(db: Session, action: str, *, actor_id: int,
                    target_user_id: int | None = None, detail: str = "") -> None:
    """Phase 45：账号/会话安全事件（写 GovernanceEvent，tenant_id 留空）。

    为什么不用 AuditLog：AuditLog.tenant_id 非空，而登录/改密/建号发生在**租户上下文
    之前**（同一账号可属多租户，或尚未入租户）。GovernanceEvent 定义为
    "append-only security event"，且 actor_user_id 非空，正是该场景的权威表，
    可通过 GET /api/governance/system/audit 查询。

    **脱敏铁律**：detail 只允许写入动作与字段名，绝不写口令、哈希、令牌或其片段。
    """
    from governance import _event
    # governance._event 签名为 (db, action, actor, tenant, target, target_id, reason)
    _event(db, action, actor_id, tenant=None, target=target_user_id,
           reason=(detail or "")[:500])


def _audit_account(db: Session, actor_id: int, *, action: str,
                   target_user_id: int | None = None, detail: str = "") -> None:
    """记录并提交（调用点已提交业务改动，事件单独提交保证不丢）。"""
    _security_event(db, action, actor_id=actor_id, target_user_id=target_user_id,
                    detail=detail)
    db.commit()


@router.post("/login")
def login(payload: dict = Body(...), request: Request = None,
          db: Session = Depends(get_db)):
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    if not username or not password:
        raise HTTPException(status_code=400, detail="请输入用户名和密码")

    # 防爆破限流（V1.0 / Phase 16.2）：同（IP+用户名）窗口内失败超限 → 429。
    client_ip = request.client.host if (request and request.client) else "unknown"
    allowed, retry_after = check_login_allowed(client_ip, username)
    if not allowed:
        raise HTTPException(
            status_code=429, detail="尝试次数过多，请稍后再试",
            headers={"Retry-After": str(int(retry_after) + 1)},
        )

    user = db.query(User).filter(User.username == username).first()
    if not user or not verify_password(password, user.password_hash):
        record_login_failure(client_ip, username)
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    clear_login_failures(client_ip, username)
    purge_expired_sessions(db, user_id=user.id)      # 顺带清理该用户的历史过期会话
    token = create_session(db, user.id)
    # 只记来源 IP 与账号 id；不记口令、不记 token 值
    _audit_account(db, user.id, action="auth.login", target_user_id=user.id,
                   detail=f"ip={client_ip}")
    return {"token": token, "user": user_public(user), "expires_at": session_expiry_of(db, token)}


@router.post("/refresh")
def refresh(
    cred=Depends(TOKEN_HEADER),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """显式续期：把当前会话有效期顺延一个完整 TTL。

    除「活跃请求自动滑动续期」外提供的人工通道，供前端长时间停留的页面
    （如投标作战大屏）主动保活；已过期的会话会在 get_current_user 处被 401 拒绝。
    """
    expires_at = extend_session(db, cred.credentials) if cred and cred.credentials else None
    _audit_account(db, user.id, action="auth.refresh", target_user_id=user.id)
    return {"ok": True, "user": user_public(user), "expires_at": expires_at}


@router.post("/logout")
def logout(cred=Depends(TOKEN_HEADER), db: Session = Depends(get_db)):
    token = cred.credentials if cred and cred.credentials else None
    uid = None
    if token:
        row = db.query(SessionToken).filter(SessionToken.token == token).first()
        uid = row.user_id if row else None
        destroy_session(db, token)
    if uid is not None:
        _audit_account(db, uid, action="auth.logout", target_user_id=uid)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return user_public(user)


# 自助改密：处于"首登/被重置需改密"状态时，前端只能到达此通道（业务路由已被 403 拦截）。
NEW_PASSWORD_MIN_LEN = 8


@router.post("/change-password")
def change_password(
    payload: dict = Body(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    current_password = payload.get("current_password") or ""
    new_password = payload.get("new_password") or ""

    if not verify_password(current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="原密码不正确")
    if len(new_password) < NEW_PASSWORD_MIN_LEN:
        raise HTTPException(status_code=400, detail=f"新密码至少 {NEW_PASSWORD_MIN_LEN} 位")
    if verify_password(new_password, user.password_hash):
        raise HTTPException(status_code=400, detail="新密码不能与原密码相同")

    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    # 踢掉该用户全部旧会话（含当前 token），随后签发新 token，改密后以新会话继续。
    db.query(SessionToken).filter(SessionToken.user_id == user.id).delete()
    db.commit()
    db.refresh(user)
    token = create_session(db, user.id)
    # 只记「已变更 + 旧会话已全部撤销」，绝不记录口令内容
    _audit_account(db, user.id, action="auth.password_changed",
                   target_user_id=user.id, detail="sessions_revoked=all")
    return {"token": token, "user": user_public(user), "expires_at": session_expiry_of(db, token)}


# ---------------------------------------------------------------- 用户管理（admin）

def _get_user_or_404(db, user_id: int) -> User:
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="用户不存在")
    return u


@router.get("/users")
def list_users(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [user_public(u) for u in db.query(User).order_by(User.id).all()]


@router.post("/users")
def create_user(payload: dict = Body(...), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    role = payload.get("role") or "member"
    if not username or not password:
        raise HTTPException(status_code=400, detail="用户名和密码不能为空")
    if role not in ("admin", "manager", "member"):
        raise HTTPException(status_code=400, detail="角色只能是 admin / manager / member")
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(status_code=400, detail="用户名已存在")

    u = User(
        username=username,
        name=(payload.get("name") or "").strip() or username,
        role=role,
        title=payload.get("title") or "",
        password_hash=hash_password(password),
        must_change_password=True,  # admin 设定的是初始口令，强制本人首登改密
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    # 不记初始口令；只记账号与角色
    _audit_account(db, admin.id, action="auth.user_created",
                   target_user_id=u.id, detail=f"username={username} role={role}")
    return user_public(u)


@router.patch("/users/{user_id}")
def update_user(user_id: int, payload: dict = Body(...), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = _get_user_or_404(db, user_id)

    if "name" in payload:
        u.name = (payload.get("name") or "").strip() or u.username
    if "title" in payload:
        u.title = payload.get("title") or ""
    if "role" in payload:
        role = payload.get("role")
        if role not in ("admin", "manager", "member"):
            raise HTTPException(status_code=400, detail="角色只能是 admin / manager / member")
        if u.id == admin.id and role != "admin":
            raise HTTPException(status_code=400, detail="不能降低自己的管理员角色")
        u.role = role
    if "password" in payload:
        new_pwd = payload.get("password") or ""
        if len(new_pwd) < 4:
            raise HTTPException(status_code=400, detail="新密码至少 4 位")
        u.password_hash = hash_password(new_pwd)
        # 管理员重置他人密码 → 置强制改密标记，本人下次登录必须自设新密码。
        # 若 admin 连自己的口令一并重置（罕见），也同样要求其重登改密，语义一致。
        u.must_change_password = True
        # 重置密码后踢掉该用户全部会话，强制重新登录
        db.query(SessionToken).filter(SessionToken.user_id == u.id).delete()

    db.commit()
    db.refresh(u)
    # 变更字段名白名单；password 只记 "password:reset"，绝不记值
    changed = [k for k in ("name", "title", "role") if k in payload]
    if "password" in payload:
        changed.append("password:reset")
    _audit_account(db, admin.id, action="auth.user_updated",
                   target_user_id=u.id, detail=",".join(changed))
    return user_public(u)


@router.delete("/users/{user_id}")
def delete_user(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = _get_user_or_404(db, user_id)
    if u.id == admin.id:
        raise HTTPException(status_code=400, detail="不能删除自己")
    # 确保系统至少保留一个管理员
    if u.role == "admin" and db.query(User).filter(User.role == "admin").count() <= 1:
        raise HTTPException(status_code=400, detail="系统至少需要保留一个管理员")
    db.query(SessionToken).filter(SessionToken.user_id == u.id).delete()
    deleted_username = u.username
    db.delete(u)
    db.commit()
    _audit_account(db, admin.id, action="auth.user_deleted",
                   target_user_id=user_id, detail=f"username={deleted_username}")
    return {"ok": True}
