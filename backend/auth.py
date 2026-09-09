"""认证基础设施：pbkdf2 密码哈希 + token 会话 + FastAPI 依赖（get_current_user / require_role）。

角色说明：
- admin   管理员：全部业务权限 + 用户管理
- manager 项目经理：全部业务读写
- member  成员：只读 + 允许 PATCH 更新（如任务状态流转），不允许新建/删除
"""
import hashlib
import hmac
import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from database import get_db
from models import SessionToken, User

TOKEN_HEADER = HTTPBearer(auto_error=False)

# 角色等级：数值越大权限越高
ROLE_LEVEL = {"member": 1, "manager": 2, "admin": 3}


# ---------------------------------------------------------------- 密码哈希（零额外依赖）

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return hmac.compare_digest(calc, digest)


def create_session(db: Session, user_id: int) -> str:
    token = secrets.token_hex(32)
    db.add(SessionToken(token=token, user_id=user_id))
    db.commit()
    return token


def destroy_session(db: Session, token: str):
    db.query(SessionToken).filter(SessionToken.token == token).delete()
    db.commit()


# ---------------------------------------------------------------- FastAPI 依赖

def get_current_user(
    cred: HTTPAuthorizationCredentials = Depends(TOKEN_HEADER),
    db: Session = Depends(get_db),
) -> User:
    """校验 Authorization: Bearer <token>，返回当前用户。"""
    if not cred or not cred.credentials:
        raise HTTPException(status_code=401, detail="未登录或缺少凭证")
    st = db.query(SessionToken).filter(SessionToken.token == cred.credentials).first()
    if not st:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    user = db.query(User).filter(User.id == st.user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    return user


def require_role(minimum: str):
    """生成要求至少某个角色的依赖（member / manager / admin）。"""
    floor = ROLE_LEVEL.get(minimum, 3)

    def _checker(user: User = Depends(get_current_user)) -> User:
        if ROLE_LEVEL.get(user.role or "member", 1) < floor:
            raise HTTPException(status_code=403, detail=f"权限不足（需要 {minimum} 及以上角色）")
        return user

    return _checker


# 写权限：新建 / 删除 / 项目级写入，需要 manager 及以上
require_write = require_role("manager")
# 用户管理：仅 admin
require_admin = require_role("admin")


def require_password_current(user: User = Depends(get_current_user)) -> User:
    """业务路由门禁：已登录但处于"首登/被重置需改密"状态时，一律拒绝（403）。

    仅挂在 PROTECTED 业务路由上；/api/auth/me、/logout、/change-password 不在
    受限列表，故改密动作本身始终可达。用 403（而非 401）避免前端 401 拦截器
    自动跳登录形成死循环。前端另以全屏强制改密界面做体验层强制，此处为安全兜底。
    """
    if getattr(user, "must_change_password", False):
        raise HTTPException(status_code=403, detail="首次登录或密码已被重置，请先修改密码")
    return user


def user_public(user: User) -> dict:
    """对外安全的用户信息（不含密码哈希）。"""
    return {
        "id": user.id,
        "username": user.username,
        "name": user.name,
        "role": user.role,
        "title": user.title,
        "must_change_password": bool(getattr(user, "must_change_password", False)),
        "created_at": user.created_at,
    }
