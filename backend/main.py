"""FastAPI 主应用：挂载路由、CORS、认证保护、静态前端（构建产物）。"""
import os
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from auth import get_current_user
from database import Base, SessionLocal, engine, ensure_columns
from safe_json import SafeJSONResponse
from routers import home, projects, biddoc, results, stats, knowledge, crud, ai, search, tenant, rbac, bidops, scorestrategy, workspace, jobs, traces, ops, flywheel
from routers import auth as auth_router
from seed import ensure_default_users
from rbac import ensure_system_rbac

# 初始化数据库表（幂等）
Base.metadata.create_all(bind=engine)
# 补齐历史库缺失的新增列
ensure_columns(engine, "bid_documents", {
    "engine": "VARCHAR",
    "content": "TEXT",
    "parsed_json": "TEXT",
})
# 创建默认演示账号（已有则跳过）
ensure_default_users()
# 初始化系统级 RBAC（platform_admin 角色 + 权限点，幂等）
_rbac_db = SessionLocal()
try:
    ensure_system_rbac(_rbac_db)
finally:
    _rbac_db.close()
# 飞轮评审/仿真示范数据（幂等；设置环境变量 BID_SKIP_DEMO=1 可关闭，便于生产）
if os.environ.get("BID_SKIP_DEMO") not in ("1", "true", "True"):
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 认证路由（login 无需登录；其余端点在路由内部自行声明依赖）
app.include_router(auth_router.router)

# 业务路由：全部要求登录
PROTECTED = [home, projects, biddoc, results, stats, knowledge, crud, ai, search, tenant, rbac, bidops, scorestrategy, workspace, jobs, traces, ops, flywheel]
for r in PROTECTED:
    app.include_router(r.router, dependencies=[Depends(get_current_user)])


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
