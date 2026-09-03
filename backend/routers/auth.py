"""认证与用户管理路由。

- POST /api/auth/login    登录（返回 token + 用户信息）
- POST /api/auth/logout   登出（销毁 token）
- GET  /api/auth/me       当前用户信息
- GET  /api/auth/users    用户列表（admin）
- POST /api/auth/users    新建用户（admin）
- PATCH /api/auth/users/{id}   更新用户（admin，可重置密码）
- DELETE /api/auth/users/{id}  删除用户（admin，不能删自己）
"""
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import (
    create_session, destroy_session, get_current_user,
    hash_password, require_admin, user_public, verify_password,
    TOKEN_HEADER,
)
from database import get_db
from models import SessionToken, User

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login(payload: dict = Body(...), db: Session = Depends(get_db)):
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    if not username or not password:
        raise HTTPException(status_code=400, detail="请输入用户名和密码")

    user = db.query(User).filter(User.username == username).first()
    if not user or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    token = create_session(db, user.id)
    return {"token": token, "user": user_public(user)}


@router.post("/logout")
def logout(cred=Depends(TOKEN_HEADER), db: Session = Depends(get_db)):
    if cred and cred.credentials:
        destroy_session(db, cred.credentials)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return user_public(user)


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
    )
    db.add(u)
    db.commit()
    db.refresh(u)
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
        # 重置密码后踢掉该用户全部会话，强制重新登录
        db.query(SessionToken).filter(SessionToken.user_id == u.id).delete()

    db.commit()
    db.refresh(u)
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
    db.delete(u)
    db.commit()
    return {"ok": True}
