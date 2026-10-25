"""V1.0-21 — Ops（Backup / Monitoring / Status）REST 访问面（admin 专属）。

TASK-027 的 backup_snapshot() / monitoring_metrics() 服务层此前无 HTTP 面，
前端/运维无法通过 API 触发备份、读取监控指标。本文件补上。

【红线】备份 / 监控属运维敏感操作，仅 admin 可调用（require_admin）；
非 admin 一律 403，未登录 401。跨租户无关（平台级运维能力，不含业务数据）。
"""
from fastapi import APIRouter, Depends, HTTPException, Query

from auth import require_admin
from database import get_db
from sqlalchemy.orm import Session
from config.backup import backup_snapshot, monitoring_metrics
from healthcheck import health_status

router = APIRouter(prefix="/api/ops", tags=["ops"])


@router.get("/status")
def ops_status(user=Depends(require_admin)):
    """平台级健康状态（admin 视图，含 checks 明细）。"""
    h = health_status()
    return {
        "status": h.status,
        "database": h.database,
        "env": h.env,
        "checks": h.checks,
    }


@router.get("/metrics")
def ops_metrics(user=Depends(require_admin)):
    """平台级监控指标（DB 健康 + 配置 + 时间戳）。"""
    return monitoring_metrics()


@router.post("/backup")
def ops_backup(target_dir: str | None = Query(None), user=Depends(require_admin),
               db: Session = Depends(get_db)):
    """触发数据库备份快照。

    SQLite：拷贝 bid_platform.db 到目标目录（默认 <backend>/backups）。
    PostgreSQL：调用 pg_dump 导出 .sql（镜像已内置 postgresql-client）。

    失败时**不得返回 200 + ok:false**：备份是运维关键路径，若以 2xx 返回
    会掩盖失败（调用方/监控会误判为「备份成功」）。故失败即 500 并带原因。
    """
    r = backup_snapshot(target_dir)
    if not r.ok:
        raise HTTPException(status_code=500, detail=f"备份失败：{r.detail}")
    # Phase 48：备份属运维敏感操作（数据外带风险）→ 平台级治理事件留痕。
    # 不记具体路径（可能泄露服务器布局），只记动作与时间。
    from governance import _event
    _event(db, "ops.backup", user.id, tenant=None,
           reason=f"created_at={r.created_at}")
    db.commit()
    return {"ok": r.ok, "path": r.path, "created_at": r.created_at, "detail": r.detail}
