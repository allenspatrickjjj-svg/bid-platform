"""FastAPI 主应用：挂载路由、CORS、认证保护、静态前端（构建产物）。"""
import os
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from auth import get_current_user, purge_expired_sessions, require_password_current
from config import get_settings
from database import SessionLocal, init_db
from safe_json import SafeJSONResponse
from routers import home, projects, biddoc, results, stats, knowledge, crud, ai, search, tenant, rbac, bidops, scorestrategy, workspace, jobs, traces, ops, flywheel
from routers import auth as auth_router
from seed import ensure_default_users
from rbac import ensure_system_rbac

# 初始化数据库（Alembic 迁移状态机：全新库 upgrade / 旧库 stamp / 受管库 upgrade；
# 幂等、不删数据。BID_AUTO_MIGRATE=0 可关闭并退回手动迁移。）
_db_action = init_db()
print(f"[startup] 数据库初始化：{_db_action}")
# 创建默认演示账号（已有则跳过）
ensure_default_users()
# 清理已过期会话（V1.0-36：会话 TTL；清理失败不阻断启动）
_purge_db = SessionLocal()
try:
    _purged = purge_expired_sessions(_purge_db)
    if _purged:
        print(f"[startup] 清理过期会话：{_purged} 条")
finally:
    _purge_db.close()
# 初始化系统级 RBAC（platform_admin 角色 + 权限点，幂等）
_rbac_db = SessionLocal()
try:
    ensure_system_rbac(_rbac_db)
finally:
    _rbac_db.close()
# 飞轮评审/仿真示范数据（幂等；设置 BID_SKIP_DEMO=1 可关闭，便于生产）
if get_settings().bid_skip_demo not in ("1", "true", "True"):
    try:
        from demo_flywheel import ensure_flywheel_demo
        ensure_flywheel_demo()
    except Exception as _demo_err:  # noqa: BLE001
        # 示范数据失败不应阻断服务启动
        print(f"[startup] 飞轮示范数据初始化跳过：{_demo_err}")

app = FastAPI(
    title="投标作战管控大数据一张图平台",
    version="1.0.0",
    description="企业级投标全过程智能作战与数据资产平台 · AI 定位：企业投标智能中枢",
    default_response_class=SafeJSONResponse,
)

# CORS（TD-02 安全加固）：前端由本服务单端口同源托管（frontend/dist），生产
# 不需要跨域通配。来源完全由环境驱动：
#   - CORS_ORIGINS 显式设置（逗号分隔）时，使用该白名单（可安全携带凭证）；
#   - 未设置且生产环境（APP_ENV=prod）：不放行任何跨域来源（同源前端不受影响）；
#   - 未设置且开发环境：仅放行本机 Vite/HMR 常用端口，便于前后端分离调试。
def _cors_origins() -> list[str]:
    # V1.0-37 — 集中配置：APP_ENV / CORS_ORIGINS 由 Settings 读取
    settings = get_settings()
    explicit = settings.cors_origins.strip()
    if explicit:
        return [o.strip() for o in explicit.split(",") if o.strip()]
    if settings.is_production:
        return []
    return [
        "http://localhost:18080", "http://127.0.0.1:18080",
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:3000", "http://127.0.0.1:3000",
    ]


_cors_allowed = _cors_origins()
app.add_middleware(
    CORSMiddleware,
    # 白名单为空时同源访问照常工作，只是不发任何跨域许可（生产默认）。
    allow_origins=_cors_allowed,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# 认证路由（login 无需登录；其余端点在路由内部自行声明依赖）
app.include_router(auth_router.router)

# 业务路由：全部要求登录；处于"首登/被重置需改密"状态的会话仅放行改密通道（403 兜底）
PROTECTED = [home, projects, biddoc, results, stats, knowledge, crud, ai, search, tenant, rbac, bidops, scorestrategy, workspace, jobs, traces, ops, flywheel]
for r in PROTECTED:
    app.include_router(r.router, dependencies=[Depends(require_password_current)])


@app.get("/api/health")
def health():
    """平台健康检查（TASK-027）：DB 连通性 + 配置状态。"""
    from healthcheck import health_status
    h = health_status()
    return {"status": h.status, "database": h.database,
            "env": h.env, "checks": h.checks}


# 挂载前端构建产物（若存在），供单端口访问；支持 SPA 前端路由回退
FRONTEND_DIST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "dist")
if os.path.isdir(FRONTEND_DIST):
    assets_dir = os.path.join(FRONTEND_DIST, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        index = os.path.join(FRONTEND_DIST, "index.html")
        if os.path.isfile(index):
            return FileResponse(index)
        raise HTTPException(status_code=404, detail="Not Found")
