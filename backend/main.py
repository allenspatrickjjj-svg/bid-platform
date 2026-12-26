"""FastAPI 主应用：挂载路由、CORS、认证保护、静态前端（构建产物）。"""
import asyncio
import os
import logging
import time
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from auth import get_current_user, purge_expired_sessions, require_password_current
from config import get_settings
from database import SessionLocal, init_db
from safe_json import SafeJSONResponse
from routers import project_mapping, bid_intel, proposal, clarification, sourcing, home, projects, biddoc, results, stats, knowledge, crud, ai, search, tenant, rbac, bidops, scorestrategy, workspace, jobs, traces, ops, flywheel, workflow, platform, agents, capability, bid_knowledge_center
from routers import identity_binding, v11, external_dispatch
from routers import solution_templates as solution_templates_router
from routers import pricing as pricing_router
from routers import delivery as delivery_router
from routers import import_intel as import_intel_router
from routers import scoring_workbench as workbench_router
from routers import platform_info as platform_info_router
from routers import project_context as project_context_router
from routers import price_eval as price_eval_router
from routers import template_library_api as template_library_router
from routers import ai_authoring_api as ai_authoring_router
from routers import multiformat_api as multiformat_router
from routers import quality_api as quality_router
from routers import quality_governance_api as quality_gov_router
from routers import claim_api as claim_router
from routers import auth as auth_router
from routers import agent_execution as agent_execution_router
from routers import canonical as canonical_router
from routers import analysis as analysis_router
from routers import selection as selection_router
from routers import bid_assembly as bid_assembly_router
from routers import commercial as commercial_router
from routers import business_ai as business_ai_router
from routers import ai_infra as ai_infra_router
from routers import external_agent_collaboration
# TASK-AI-BID-006 — 显式注册 Proposal Generation 编排元数据模型到 Base.metadata
# （同 external_agent_collaboration 经路由间接注册的既有惯例；本域尚无路由，
# 裸 create_all 与 Alembic 零漂移校验需要 metadata 完整 → 显式登记）。
import models_proposal_generation  # noqa: E402,F401
from seed import ensure_default_users
from rbac import ensure_system_rbac
from structured_logging import (
    bind_request_context,
    configure_structured_logging,
    normalize_id,
    reset_request_context,
)

# Configure during module loading so Uvicorn's own startup records use the same
# JSON sink. The lifespan call remains as an idempotent guard for embedded apps.
configure_structured_logging(get_settings().log_level)
logger = logging.getLogger("app")


async def _reminder_scan_loop(interval_seconds: int) -> None:
    """Phase 38.4 — 提醒到期扫描后台循环（幂等、失败不致命）。

    每 ``interval_seconds`` 秒对全租户执行一次 ``scan_all_tenants``：
    到期 pending 提醒推进为 sent，计划时间已过的 pending 节点标记 missed。
    首次 tick 在 interval 之后 —— 避免与启动期迁移/种子写入竞争。
    单次失败只记 warning 并回滚，不会终止循环（提醒不是强一致事务）。
    """
    import reminder_service as _reminder_svc
    while True:
        await asyncio.sleep(interval_seconds)
        scan_db = SessionLocal()
        try:
            out = _reminder_svc.scan_all_tenants(scan_db)
            if out["sent"] or out["missed"]:
                logger.info("reminder scan completed", extra={
                    "event": "reminder.scan", **out})
        except Exception as scan_err:  # noqa: BLE001
            scan_db.rollback()
            logger.warning("reminder scan failed", extra={
                "event": "reminder.scan_failed",
                "error_code": type(scan_err).__name__,
            })
        finally:
            scan_db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Run database mutations only when the ASGI application really starts.

    Importing ``main`` is intentionally side-effect free.  This preserves test
    isolation and prevents collection-time imports from migrating the real DB.
    """
    # Alembic migration state machine: fresh upgrade / legacy stamp / managed
    # upgrade. BID_AUTO_MIGRATE=0 keeps the existing manual-operation option.
    configure_structured_logging(get_settings().log_level)
    db_action = init_db()
    # Alembic applies its own CLI logging config during migration. Restore the
    # application JSON sink before any application/startup record is emitted.
    configure_structured_logging(get_settings().log_level)
    logger.info("database initialized", extra={
        "event": "startup.database", "outcome": db_action})
    ensure_default_users()
    # DASHBOARD-PRINCIPAL-01：为默认账号建立 principal 绑定（幂等）。
    # 仅当 BID_BOOTSTRAP_PRINCIPALS=1 时执行：测试环境默认不创建 TenantUser，
    # 以免影响依赖"未绑定 principal"语义的既有用例（fail closed 仍是默认）。
    import os as _os

    if _os.environ.get("BID_BOOTSTRAP_PRINCIPALS", "0") == "1":
        try:
            from database import SessionLocal as _SL
            from seed import _bootstrap_principals
            from models import Tenant as _Tenant, User as _User

            _db = _SL()
            try:
                _t = _db.query(_Tenant).filter(_Tenant.code == "legacy-default-v1").first()
                if _t is not None:
                    _bootstrap_principals(_db, _t.id, _db.query(_User).all())
            finally:
                _db.close()
        except Exception:
            pass  # 绑定失败不阻断启动；resolve_principal 之后仍 fail closed

    purge_db = SessionLocal()
    try:
        purged = purge_expired_sessions(purge_db)
        if purged:
            logger.info("expired sessions purged", extra={
                "event": "startup.sessions_purged", "count": purged})
    finally:
        purge_db.close()

    rbac_db = SessionLocal()
    try:
        ensure_system_rbac(rbac_db)
    finally:
        rbac_db.close()

    # Wave-1 本地交付：幂等、可复现为租户业务管理员（biz_admin）最小授权。
    # 仅当显式设置 tenant/role 时执行（双 env 门控，生产默认不启用，零迁移）。
    _ba_tenant = os.environ.get("BID_LOCAL_PROVISION_BIZ_ADMIN_TENANT")
    _ba_role = os.environ.get("BID_LOCAL_PROVISION_BIZ_ADMIN_ROLE")
    # 租户级持久补授（2026-11-02 裁决）：为【该租户】的 biz_admin 额外补授指定
    # 权限点（逗号分隔），用于满足个别租户需要某项治理写权限、但不宜全局放开
    # （进 BIZ_ADMIN_PERMISSIONS 会影响所有租户）的诉求。
    # 例：BID_LOCAL_PROVISION_BIZ_ADMIN_EXTRA_PERMISSIONS=mcp.manage
    # 补授在启动期随 provision 重放 → 能扛卷重建（手工授权则不随重建存活）。
    _ba_extra = [c.strip() for c in os.environ.get(
        "BID_LOCAL_PROVISION_BIZ_ADMIN_EXTRA_PERMISSIONS", "").split(",") if c.strip()]
    if _ba_tenant and _ba_role:
        try:
            from rbac import provision_tenant_business_admin
            ba_db = SessionLocal()
            try:
                result = provision_tenant_business_admin(
                    ba_db, int(_ba_tenant), int(_ba_role),
                    extra_permissions=_ba_extra)
                logger.info("biz_admin provisioned", extra={
                    "event": "startup.biz_admin_provisioned",
                    # 仅白名单字段会落盘（structured_logging.SAFE_EXTRA_FIELDS）：
                    # role_id / tenant_id / count / outcome / rejected。
                    # granted 明细不入日志（可被截断且冗长），以 count 表达规模。
                    "role_id": result["role_id"],
                    "tenant_id": result["tenant_id"],
                    "count": len(result.get("granted") or []),
                    "outcome": "provisioned",
                    # 被拒编码（未知权限点 / 系统独占）如实告警，不静默吞掉。
                    # 注：非标量会被格式化器字符串化，故这里直接给拼接字符串。
                    "rejected": ",".join(result.get("rejected") or []) or None,
                })
            finally:
                ba_db.close()
        except Exception as ba_err:  # noqa: BLE001
            logger.warning("biz_admin provisioning skipped", extra={
                "event": "startup.biz_admin_skipped",
                "error_code": type(ba_err).__name__,
            })

    # E2E 隔离种子：仅在显式开启且 dev 环境时，为默认租户种一个测试治理主体。
    # 目的：治理门禁（V1.0）下，正常租户治理端点须先有治理主体；E2E 不执行真实
    # 一次性系统引导（不提升任何用户为 platform_admin），改以【测试种子治理主体】
    # 打通正常治理链路（provision/角色/授权/绑定）。生产绝不注入（双 env 门控）。
    if os.environ.get("BID_E2E_SEED_GOVERNOR") == "1" and not get_settings().is_production:
        from e2e_seed import (ensure_e2e_delivery_tenant, ensure_e2e_governor,
                              ensure_e2e_legacy_project)
        gov_db = SessionLocal()
        try:
            ensure_e2e_governor(gov_db)
            # 交付租户口径（f168d9f）：前端默认租户=3 且全局注入 X-Tenant-ID，
            # 隔离库必须种入同一租户拓扑，否则全部租户作用域请求 404。
            ensure_e2e_delivery_tenant(gov_db)
            # 仅寻源类 spec 需要「已映射的项目对」；默认不注入，避免污染
            # 其它 spec 的项目列表断言（列表是 canonical 投影，多一行即变）。
            if os.environ.get("BID_E2E_SOURCING_SEED") == "1":
                ensure_e2e_legacy_project(gov_db)
        finally:
            gov_db.close()

    # E2E 隔离后端：仅在显式开启且 dev 环境时，注入离线 echo AI service，
    # 使 PLATFORM_AI 执行闭环可在无真实密钥 / 无网络下离线验证（BID_AI_E2E_ECHO=1）。
    # 生产绝不启用；仅替换 AIService 单例的 transport（不改变 execution authority）。
    if os.environ.get("BID_AI_E2E_ECHO") == "1" and not get_settings().is_production:
        try:
            import ai.service as _ai_svc
            from ai_e2e_echo import build_e2e_echo_service
            _ai_svc._service = build_e2e_echo_service()
            logger.info("e2e echo AI service injected", extra={
                "event": "startup.e2e_echo_ai"})
        except Exception as _e2e_err:  # noqa: BLE001
            logger.warning("e2e echo AI injection skipped", extra={
                "event": "startup.e2e_echo_skipped",
                "error_code": type(_e2e_err).__name__})

    if get_settings().bid_skip_demo not in ("1", "true", "True"):
        try:
            from demo_flywheel import ensure_flywheel_demo
            ensure_flywheel_demo()
        except Exception as demo_err:  # noqa: BLE001
            # Demo data failure must not prevent the service from starting.
            logger.warning("flywheel demo initialization skipped", extra={
                "event": "startup.demo_skipped",
                "error_code": type(demo_err).__name__,
            })

    # Phase 38.4 — 提醒到期扫描后台循环（默认 60s；BID_REMINDER_SCAN_DISABLED=1
    # 关闭，BID_REMINDER_SCAN_INTERVAL_SECONDS<=0 亦关闭）。测试环境由 conftest 显式
    # 关闭以保证确定性；扫描本身由服务层单测与 POST /api/reminders/scan 覆盖。
    _scan_task = None
    try:
        _scan_interval = int(
            os.environ.get("BID_REMINDER_SCAN_INTERVAL_SECONDS", "60"))
    except ValueError:
        _scan_interval = 60
    if _scan_interval > 0 and os.environ.get("BID_REMINDER_SCAN_DISABLED") != "1":
        _scan_task = asyncio.create_task(_reminder_scan_loop(_scan_interval))
        logger.info("reminder scan loop started", extra={
            "event": "startup.reminder_scan", "interval_seconds": _scan_interval})
    yield
    if _scan_task is not None:
        _scan_task.cancel()
        try:
            await _scan_task
        except asyncio.CancelledError:
            pass

app = FastAPI(
    title="投标作战管控大数据一张图平台",
    version="1.4.0",
    description="企业级投标全过程智能作战与数据资产平台 · AI 定位：企业投标智能中枢",
    default_response_class=SafeJSONResponse,
    lifespan=lifespan,
)

# REPAIR-42 —— 统一错误契约（400/401/403/404/409/422/500/503）。
# 成功响应结构不变；错误在保留 detail 的前提下补 message/error_code。
import api_errors as _api_errors  # noqa: E402
_api_errors.install(app)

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
    allow_headers=[
        "Authorization", "Content-Type", "X-Tenant-ID",
        "X-Request-ID", "X-Trace-ID",
    ],
    expose_headers=["X-Request-ID", "X-Trace-ID"],
)


@app.middleware("http")
async def request_trace_context(request, call_next):
    """服务端权威 RequestID/TraceID；只记录安全 HTTP 元数据。"""
    request_id = normalize_id(request.headers.get("X-Request-ID"), "req")
    trace_id = normalize_id(request.headers.get("X-Trace-ID"), "trace")
    request.state.request_id = request_id
    request.state.trace_id = trace_id
    tokens = bind_request_context(request_id, trace_id)
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Trace-ID"] = trace_id
        return response
    finally:
        log_method = logger.error if status_code >= 500 else logger.info
        log_method("http request completed", extra={
            "event": "http.request",
            "method": request.method,
            "path": request.url.path,
            "status_code": status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        })
        reset_request_context(tokens)

# 认证路由（login 无需登录；其余端点在路由内部自行声明依赖）
app.include_router(auth_router.router)

from routers import agent_execution as agent_execution_router
# Phase C-4/C-5 Agent Execution API: task execution, approval, Human Gate
app.include_router(agent_execution_router.router)
# AI Gateway 基础设施只读端点（WAVE2-A）：无需登录、无 DB/网络依赖，
# 与 /api/health 同级；业务 AI 端点仍由 routers/ai.py（PROTECTED）承载。
app.include_router(ai_infra_router.router)

# Phase C5-3 Agent Optimization API
# W2-B03 P0 修复：`from agent_optimization.api import router as ...` 导入的
# 已是 APIRouter 对象，原代码又取一次 `.router` → AttributeError，
# main 模块导入即崩溃。直接 include 该对象。
from agent_optimization.api import router as agent_optimization_router
# W2-B03 P0 修复：agent_optimization.api 的 router 自身已带 prefix="/api/agent/optimization"，
# 此处再加 prefix="/api" 会造成 /api/api/agent/optimization 双重前缀 → 路由 404 不可达。
# 直接 include（不再叠加前缀）。
app.include_router(agent_optimization_router)

# 业务路由：全部要求登录；处于"首登/被重置需改密"状态的会话仅放行改密通道（403 兜底）
PROTECTED = [project_mapping, bid_intel, proposal, clarification, sourcing, home, projects, biddoc, results, stats, knowledge, crud, ai, search, tenant, rbac, bidops, scorestrategy, workspace, jobs, traces, ops, flywheel, workflow, platform, agents, capability, identity_binding, v11, external_dispatch, canonical_router, analysis_router, pricing_router, delivery_router, import_intel_router, workbench_router, platform_info_router, project_context_router, price_eval_router, template_library_router, ai_authoring_router, multiformat_router, quality_router, quality_gov_router, claim_router, selection_router, bid_assembly_router, commercial_router, business_ai_router, bid_knowledge_center, solution_templates_router]
from routers import governance as governance_router
PROTECTED.append(governance_router)
from routers import bid_commander as bid_commander_router
PROTECTED.append(bid_commander_router)
# Phase 38 — 项目时间控制 + 提醒（里程碑 CRUD/倒排/扫描）
from routers import milestones as milestones_router
PROTECTED.append(milestones_router)
# Phase 39.1 — 递交/封装/开标物流留痕
from routers import logistics as logistics_router
PROTECTED.append(logistics_router)
# Phase 39.2 — 问询函（澄清函）canonical 域
from routers import inquiries as inquiries_router
PROTECTED.append(inquiries_router)
# Phase 39.3 — 指标自动比对（product_match 接线，advisory 只读）
from routers import matches as matches_router
PROTECTED.append(matches_router)
# Wave2 C-5.1（D-09 repair-and-mount）— MCP Runtime API：原孤儿 router
# （从未挂载 + get_auth_context 租户推导歧义）已按 canonical 契约修复
# （require_legacy_tenant + 身份桥 principal + mcp.read/manage RBAC），
# 挂载受 PROTECTED 保护；端点内 Depends(require_legacy_tenant) 与路由级
# 依赖缓存复用同一解析（单次解析/绑定）。
from routers import mcp as mcp_router
PROTECTED.append(mcp_router)
# Wave2 C-5.6（D-14 repair-and-mount）— Context Intelligence API：原孤儿
# router（Phase C-3 实现起从未挂载 + 四端点 LegacyUserMembership.first()
# 无排序租户推导歧义，D-06 同型）已按 canonical 契约修复
# （require_legacy_tenant + C-5.6 cache/versioning 三端点 +
# context.cache.manage RBAC），挂载受 PROTECTED 保护。
from context_intelligence import api as context_intelligence_router
PROTECTED.append(context_intelligence_router)
from legacy_tenant_access import LegacyTenantDenied
from legacy_tenant_http import require_legacy_tenant

# REPAIR-33A —— 连接池耗尽是可恢复的容量问题，不是服务端错误。
# 统一映射为 503 + Retry-After，且响应体绝不回显 SQL/驱动/连接串。
# REPAIR-47A-16：改用 error_body 生成信封，补上 message 与**显式** retryable:true。
# 手写 dict 会绕过统一契约——同一个 503 在别处带 message/retryable，在这里却没有，
# 客户端只能靠 status>=500 猜，正是本轮要消除的不确定性。
from sqlalchemy.exc import TimeoutError as SQLPoolTimeout  # noqa: E402

@app.exception_handler(SQLPoolTimeout)
async def database_pool_timeout(request, exc):
    return SafeJSONResponse(status_code=503,
                            content=_api_errors.error_body(
                                503, "服务繁忙，请稍后重试",
                                error_code="DB_POOL_TIMEOUT"),
                            headers={"Retry-After": "1"})


@app.exception_handler(LegacyTenantDenied)
async def legacy_tenant_denied(request, exc):
    # 租户越权一律 404（不泄露资源是否存在）。REPAIR-47A-16：补齐信封
    # （原手写 dict 只有 detail，缺 error_code/message）。
    return SafeJSONResponse(status_code=404,
                            content=_api_errors.error_body(
                                404, "资源不存在或不属于当前租户",
                                error_code="NOT_FOUND"))

# Phase 32 — legacy 写切换拦截：409 + LEGACY_WRITE_DISABLED（可逆，端点不删）。
from canonical_cutover import (LegacyProjectCanonical, LegacyWriteDisabled,
                               LEGACY_PROJECT_CANONICAL, LEGACY_WRITE_DISABLED)

@app.exception_handler(LegacyWriteDisabled)
async def legacy_write_disabled(request, exc):
    body = _api_errors.error_body(409, str(exc), error_code=LEGACY_WRITE_DISABLED)
    body["domain"] = exc.domain
    body["canonical_write_endpoint"] = "/api/canonical/..."
    return SafeJSONResponse(status_code=409, content=body)

# Phase 32 交付态收敛 — legacy 集合写靶项目是 canonical BizProject → 409 指引
# （替代 SQLite FK IntegrityError 静默 500；端点不删、数据不删，可恢复）。
@app.exception_handler(LegacyProjectCanonical)
async def legacy_project_canonical(request, exc):
    body = _api_errors.error_body(409, str(exc), error_code=LEGACY_PROJECT_CANONICAL)
    body["project_id"] = exc.project_id
    body["canonical_write_endpoint"] = "/api/tenants/{tenant_id}/projects"
    return SafeJSONResponse(status_code=409, content=body)

LEGACY_ROUTERS = [home, projects, biddoc, results, stats, knowledge, crud, ai, search]
for r in PROTECTED:
    dependency = require_legacy_tenant if r in LEGACY_ROUTERS else require_password_current
    app.include_router(r.router, dependencies=[Depends(dependency)])

# Phase3 External Agent Collaboration API
# Bypass tenant isolation for agent APIs? No - enforce strict tenant isolation
# Add bid agent router with authentication dependency
# The router already has prefix="/api/bid-agents", so we don't add another prefix
app.include_router(
    external_agent_collaboration.router,
    dependencies=[Depends(require_password_current)]
)

# REPAIR-24 — 飞轮复盘 API（租户由会话成员关系解析，fail closed）
from routers import retrospective as retrospective_router
app.include_router(
    retrospective_router.router,
    dependencies=[Depends(require_password_current)]
)

# TASK-AI-BID-006 — Proposal Generation API
# 路由级依赖 require_legacy_tenant（服务端会话推导租户，fail closed）；
# 端点内 Depends(require_legacy_tenant) 依赖缓存复用同一解析（单次解析/绑定）。
from routers import proposal_generation as proposal_generation_router
app.include_router(
    proposal_generation_router.router,
    dependencies=[Depends(require_password_current)]
)


@app.get("/api/health")
def health():
    """平台健康检查（TASK-027）：DB 连通性 + 配置状态。"""
    from healthcheck import health_status
    h = health_status()
    return {"status": h.status, "database": h.database,
            "env": h.env, "checks": h.checks}


@app.get("/api/live")
def liveness():
    """Process liveness probe; intentionally does not call dependencies."""
    return {"status": "ok"}


@app.get("/api/ready")
def readiness():
    """Traffic readiness probe; returns 503 while a required dependency fails."""
    from healthcheck import health_status
    h = health_status()
    payload = {"status": h.status, "database": h.database,
               "env": h.env, "checks": h.checks}
    return SafeJSONResponse(
        status_code=200 if h.status == "ok" else 503,
        content=payload,
    )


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
