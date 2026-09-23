"""认证基础设施：pbkdf2 密码哈希 + token 会话 + FastAPI 依赖（get_current_user / require_role）。

角色说明：
- admin   管理员：全部业务权限 + 用户管理
- manager 项目经理：全部业务读写
- member  成员：只读 + 允许 PATCH 更新（如任务状态流转），不允许新建/删除
"""
import datetime
import hashlib
import hmac
import os

from config import get_settings
import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from database import get_db
from models import SessionToken, User

TOKEN_HEADER = HTTPBearer(auto_error=False)

# 角色等级：数值越大权限越高
ROLE_LEVEL = {"member": 1, "manager": 2, "admin": 3}

# ---------------------------------------------------------------- 会话生命周期（V1.0-36）
# 会话有效期（小时）。SESSION_TTL_HOURS<=0 表示不限制（长时演示 / 自动化脚本可用）。
DEFAULT_SESSION_TTL_HOURS = 12.0
_EXPIRY_FMT = "%Y-%m-%d %H:%M"          # 历史 created_at 的格式（分钟精度）


def session_ttl_hours() -> float:
    """当前生效的会话有效期（小时）；<=0 表示不限制。"""
    # V1.0-37 — 集中配置（roadmap 4.3）
    raw = get_settings().session_ttl_hours
    try:
        return float(raw)
    except (TypeError, ValueError):
        return DEFAULT_SESSION_TTL_HOURS


def _now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _parse_dt(value) -> "datetime.datetime | None":
    """解析会话时间文本：先 ISO（新写入），失败再按 created_at 的老格式。"""
    if not value:
        return None
    try:
        return datetime.datetime.fromisoformat(str(value))
    except ValueError:
        pass
    try:
        return datetime.datetime.strptime(str(value), _EXPIRY_FMT)
    except ValueError:
        return None


def session_expiry(st: SessionToken, ttl_hours: "float | None" = None) -> "datetime.datetime | None":
    """会话到期时刻；None = 不强制过期。

    历史会话（expires_at 为空）按 created_at + TTL 兜底，保证升级前签发的
    老 token 也会在 TTL 之后失效，而不是永久有效。
    """
    ttl = session_ttl_hours() if ttl_hours is None else ttl_hours
    if ttl <= 0:
        return None
    if st.expires_at:
        parsed = _parse_dt(st.expires_at)
        if parsed is not None:
            return parsed
    base = _parse_dt(st.created_at)
    if base is None:
        return None
    return base + datetime.timedelta(hours=ttl)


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
    """签发会话 token；TTL>0 时写入 expires_at。"""
    ttl = session_ttl_hours()
    now = datetime.datetime.now()
    token = secrets.token_hex(32)
    db.add(SessionToken(
        token=token,
        user_id=user_id,
        expires_at=(now + datetime.timedelta(hours=ttl)).isoformat(timespec="seconds") if ttl > 0 else None,
        last_seen_at=now.isoformat(timespec="seconds"),
    ))
    db.commit()
    return token


def destroy_session(db: Session, token: str):
    db.query(SessionToken).filter(SessionToken.token == token).delete()
    db.commit()


def extend_session(db: Session, token: str):
    """把指定会话顺延一个完整 TTL（显式续期通道）；返回新的 expires_at（None=不限制）。"""
    st = db.query(SessionToken).filter(SessionToken.token == token).first()
    if not st:
        return None
    ttl = session_ttl_hours()
    now = datetime.datetime.now()
    st.last_seen_at = now.isoformat(timespec="seconds")
    st.expires_at = (now + datetime.timedelta(hours=ttl)).isoformat(timespec="seconds") if ttl > 0 else None
    db.commit()
    return st.expires_at


def purge_expired_sessions(db: Session, user_id: "int | None" = None) -> int:
    """物理清理已过期会话（默认全库；指定 user_id 时只清该用户）。"""
    ttl = session_ttl_hours()
    if ttl <= 0:
        return 0
    now = datetime.datetime.now()
    q = db.query(SessionToken)
    if user_id is not None:
        q = q.filter(SessionToken.user_id == user_id)
    removed = 0
    for st in q.all():
        exp = session_expiry(st, ttl)
        if exp is not None and now >= exp:
            db.delete(st)
            removed += 1
    if removed:
        db.commit()
    return removed


def session_expiry_of(db: Session, token: str):
    """查询会话到期时刻文本（供登录响应回传；None=不限制）。"""
    st = db.query(SessionToken).filter(SessionToken.token == token).first()
    return st.expires_at if st else None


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

    # 过期判定（含历史会话 created_at + TTL 兜底）：过期即删除并 401，
    # 前端 401 拦截器会跳登录页，用户重新登录后获得新会话。
    ttl = session_ttl_hours()
    now = datetime.datetime.now()
    exp = session_expiry(st, ttl)
    if exp is not None and now >= exp:
        db.delete(st)
        db.commit()
        raise HTTPException(status_code=401, detail="会话已过期，请重新登录")

    user = db.query(User).filter(User.id == st.user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")

    # 滑动续期（节流）：仅当剩余寿命不足半个 TTL 时顺延，避免每次请求都写库。
    if ttl > 0:
        try:
            st.last_seen_at = now.isoformat(timespec="seconds")
            if exp is None or (exp - now) < datetime.timedelta(hours=ttl) / 2:
                st.expires_at = (now + datetime.timedelta(hours=ttl)).isoformat(timespec="seconds")
            db.commit()
        except Exception:      # 续期失败不影响本次请求（会话仍然有效）
            db.rollback()
    return user


def get_optional_current_user(
    cred: HTTPAuthorizationCredentials = Depends(TOKEN_HEADER),
    db: Session = Depends(get_db),
) -> "User | None":
    """可选认证：无 Bearer token 时返回 None，有 token 时按 get_current_user 校验。

    用于「既被人类 HTTP 调用、又被 MCP 以纯函数内部复用」的 router：
    - MCP 直接以 Python 函数调用（不传该依赖，默认 None）→ 不触发 HTTP 校验；
    - HTTP 请求经 PROTECTED 的 require_password_current 已强制登录，故到达时
      user 必非 None，路由可据此区分「人类 HTTP」与「MCP 内部复用」。
    """
    if not cred or not cred.credentials:
        return None
    return get_current_user(cred, db)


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
